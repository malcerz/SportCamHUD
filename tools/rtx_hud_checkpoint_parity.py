"""Pixel parity of NVIDIA native HUD surfaces between two DLL builds, in separate processes.

    python tools/rtx_hud_checkpoint_parity.py run --dll-a OLD.dll --dll-b NEW.dll [--variants F,K,O] [--out DIR]

`run` starts three processes and requires exit code 0 from each:
  A  `render`  loads ONLY OLD.dll and writes uncompressed BGRA surfaces (.npy) + manifest (loaded module, sha256)
  B  `render`  loads ONLY NEW.dll and does the same
  C  `compare` reads both directories and reports max_diff / MAE / different_pixels per variant+frame

Render processes deliberately do NOT create a QApplication. Root cause of the former exit code 139 (found with gdb): the
crash is in Qt/PySide6 teardown (`destroyQCoreApplication -> ~QGuiApplication -> qwindows`), not in the DLLs - it happens
with one DLL as well, as soon as a QApplication coexists with a native D3D11 pipeline in the process. QImage needs none.
`compare` exits 1 when surfaces differ (a test failure, not a crash); any other non-zero code is a crash.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import argparse
import ctypes
import hashlib
import json
import os
import pickle
import subprocess

MATRIX = ROOT / "scratch/rtx_hud_p0/matrix"
DEFAULT_FRAMES = ("first", "middle", "last")


def _module_path(handle):
    buf = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
    ctypes.windll.kernel32.GetModuleFileNameW(ctypes.c_void_p(handle), buf, 1024)
    return buf.value


def cmd_render(args):
    dll = Path(args.dll).resolve()
    os.environ["TELEM_NVENC_DLL_OVERRIDE"] = str(dll)
    from src.ffmpeg.nvidia_native_preview import NvidiaNativePreviewRenderer
    from src.prepared_native_hud import native_states
    import numpy as np
    from PySide6.QtGui import QImage
    with (MATRIX / "provider.pickle").open("rb") as source:
        provider = pickle.load(source)
    layouts = json.loads(Path(args.variants_file or MATRIX / "variants.json").read_text(encoding="utf-8"))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    indices = {"first": 0, "middle": provider.frames // 2, "last": provider.frames - 1}
    loaded = None
    from src.ffmpeg.nvidia_config import telemetry_array_for_dll
    seq_files = []
    for variant in args.variants.split(","):
        renderer = NvidiaNativePreviewRenderer(layouts[variant], prepared_hud_provider=provider)
        try:
            if args.seq:
                # Production upload pattern: ONE multi-state telemetry array, then frame k of that array.
                for win, start in (("first", 0), ("middle", provider.frames // 2 - args.seq // 2), ("last", provider.frames - args.seq)):
                    states = native_states(provider, start, args.seq)
                    renderer.initialize()
                    buf = telemetry_array_for_dll(renderer.dll, states, args.seq)
                    assert renderer.dll.telem_nvenc_set_telemetry(renderer.handle, buf, args.seq)
                    for k in range(args.seq):
                        image = renderer.render_hud_qimage(k).convertToFormat(QImage.Format_RGBA8888)
                        width, height = image.width(), image.height()
                        pixels = np.frombuffer(bytes(image.constBits()), dtype=np.uint8).reshape(height, image.bytesPerLine() // 4, 4)[:, :width]
                        name = f"seq_{variant}_{win}_{k:03d}.npz"
                        np.savez_compressed(out / name, a=pixels)
                        seq_files.append(name)
                loaded = _module_path(renderer.dll._handle)
                continue
            for name in DEFAULT_FRAMES:
                image = renderer.render_state_qimage(native_states(provider, indices[name], 1)[0])
                assert image is not None and not image.isNull(), (variant, name)
                image = image.convertToFormat(QImage.Format_RGBA8888)
                width, height = image.width(), image.height()
                pixels = np.frombuffer(bytes(image.constBits()), dtype=np.uint8)
                pixels = pixels.reshape(height, image.bytesPerLine() // 4, 4)[:, :width].copy()
                np.save(out / f"{variant}_{name}.npy", pixels)
            loaded = _module_path(renderer.dll._handle)
        finally:
            renderer.close()
    manifest = dict(requested_dll=str(dll), loaded_module=loaded, sha256=hashlib.sha256(dll.read_bytes()).hexdigest(),
                    variants=args.variants.split(","), frames=indices, seq=args.seq, seq_files=seq_files)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("RENDER_OK", json.dumps(manifest), flush=True)
    return 0


def cmd_compare(args):
    import numpy as np
    a, b = Path(args.a), Path(args.b)
    ma = json.loads((a / "manifest.json").read_text(encoding="utf-8"))
    mb = json.loads((b / "manifest.json").read_text(encoding="utf-8"))
    results, same_dll = [], ma["sha256"] == mb["sha256"]
    if ma.get("seq"):
        agg = {}
        for name in ma["seq_files"]:
            x = np.load(a / name)["a"].astype(np.int16)
            y = np.load(b / name)["a"].astype(np.int16)
            assert x.shape == y.shape, (name, x.shape, y.shape)
            delta = np.abs(x - y)
            variant = name.split("_")[1]
            r = agg.setdefault(variant, dict(variant=variant, frame="sequence", frames=0, max_diff=0, MAE=0.0, different_pixels=0, first_bad=None))
            r["frames"] += 1
            r["max_diff"] = max(r["max_diff"], int(delta.max()))
            r["MAE"] += float(delta.mean())
            dp = int(np.any(delta, axis=2).sum())
            r["different_pixels"] += dp
            if dp and r["first_bad"] is None:
                r["first_bad"] = name
        for r in agg.values():
            r["MAE"] = r["MAE"] / max(r["frames"], 1)
            results.append(r)
    for variant in ([] if ma.get("seq") else ma["variants"]):
        for name in DEFAULT_FRAMES:
            x = np.load(a / f"{variant}_{name}.npy").astype(np.int16)
            y = np.load(b / f"{variant}_{name}.npy").astype(np.int16)
            assert x.shape == y.shape, (variant, name, x.shape, y.shape)
            delta = np.abs(x - y)
            results.append(dict(variant=variant, frame=name, max_diff=int(delta.max()), MAE=float(delta.mean()),
                                different_pixels=int(np.any(delta, axis=2).sum())))
    report = dict(dll_a=ma["sha256"], dll_b=mb["sha256"], loaded_a=ma["loaded_module"], loaded_b=mb["loaded_module"],
                  identical_dll_files=same_dll, results=results)
    Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    bad = [r for r in results if r["max_diff"] != 0]
    print("COMPARE", "MATCH" if not bad else f"DIFFERENT in {len(bad)} of {len(results)}", flush=True)
    for r in bad:
        print("  ", r, flush=True)
    return 0 if not bad else 1


def cmd_run(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    this = str(Path(__file__).resolve())
    codes = {}
    for label, dll in (("A", args.dll_a), ("B", args.dll_b)):
        proc = subprocess.run([sys.executable, this, "render", "--dll", dll, "--out", str(out / label),
                               "--variants", args.variants, "--seq", str(args.seq)] + (["--variants-file", args.variants_file] if args.variants_file else []), capture_output=True, text=True, timeout=900)
        (out / f"render_{label}.log").write_text(proc.stdout + "\n" + proc.stderr, encoding="utf-8")
        codes[label] = proc.returncode
        print(f"process {label}: exit={proc.returncode} dll={dll}", flush=True)
    if any(code != 0 for code in codes.values()):
        print("FAIL: a render process did not exit with code 0 - result is not valid", codes, flush=True)
        return 2
    report = out / "parity_report.json"
    proc = subprocess.run([sys.executable, this, "compare", "--a", str(out / "A"), "--b", str(out / "B"),
                           "--report", str(report)], capture_output=True, text=True, timeout=900)
    (out / "compare.log").write_text(proc.stdout + "\n" + proc.stderr, encoding="utf-8")
    codes["C"] = proc.returncode
    print(f"process C: exit={proc.returncode}\n{proc.stdout}", flush=True)
    print("EXIT_CODES", json.dumps(codes), flush=True)
    return 0 if proc.returncode == 0 else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render")
    r.add_argument("--dll", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--variants", default="B,C,D,E,F,G,H,I,J,K,L,M,N,O")
    r.add_argument("--seq", type=int, default=0, help="render N consecutive frames of one multi-state upload per window")
    r.add_argument("--variants-file", default="")
    c = sub.add_parser("compare")
    c.add_argument("--a", required=True)
    c.add_argument("--b", required=True)
    c.add_argument("--report", required=True)
    u = sub.add_parser("run")
    u.add_argument("--dll-a", required=True)
    u.add_argument("--dll-b", required=True)
    u.add_argument("--out", default=str(ROOT / "scratch/rtx_hud_p0/parity_3proc"))
    u.add_argument("--variants", default="B,C,D,E,F,G,H,I,J,K,L,M,N,O")
    u.add_argument("--seq", type=int, default=0)
    u.add_argument("--variants-file", default="")
    args = parser.parse_args()
    return {"render": cmd_render, "compare": cmd_compare, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
