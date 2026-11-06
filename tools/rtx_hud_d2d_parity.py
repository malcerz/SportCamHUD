"""Pre-encode HUD surface parity for the P1 D2D optimisation (one DLL per process).

render:  python tools/rtx_hud_d2d_parity.py render --dll X.dll --work WORK --out DIR [--variants A,B,C,E]
         Uploads the whole prepared telemetry table (as the export does), HUD rotation 180 (as GX010427),
         and renders consecutive frames of several windows with ONE renderer (cache history as in export).
         Every premultiplied BGRA surface is stored zlib-compressed.
compare: python tools/rtx_hud_d2d_parity.py compare DIR_A DIR_B
         Reports max_diff, MAE and different_pixels per frame and in total.
"""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import argparse, json, os, pickle, zlib, hashlib

WINDOWS = ((0, 40), (2260, 40), (4510, 48))


def render(args):
    os.environ["TELEM_NVENC_DLL_OVERRIDE"] = str(Path(args.dll).resolve())
    for k in ("TELEM_NVIDIA_DIAG_SKIP", "TELEM_NVIDIA_HUD_TIMING"):
        os.environ.pop(k, None)
    from src.ffmpeg.nvidia_native_preview import NvidiaNativePreviewRenderer
    from src.ffmpeg.nvidia_config import telemetry_array_for_dll
    from src.ffmpeg.nvidia_metric_values import upload_metric_values
    from src.prepared_native_hud import native_states
    work = Path(args.work)
    provider = pickle.loads((work / "provider_hyb.pickle").read_bytes())
    variants = json.loads((work / "variants.json").read_text(encoding="utf-8"))
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    meta = {"dll": args.dll, "sha256": hashlib.sha256(Path(args.dll).read_bytes()).hexdigest(), "frames": {}}
    for v in args.variants.split(","):
        r = NvidiaNativePreviewRenderer(variants[v], prepared_hud_provider=provider)
        try:
            assert r.initialize()
            r.dll.telem_nvenc_set_hud_rotation(r.handle, 1)
            upload_metric_values(r.dll, r.handle, variants[v], provider, r._metric_indicators, frame=None)
            n = provider.frames
            states = native_states(provider, 0, n)
            assert r.dll.telem_nvenc_set_telemetry(r.handle, telemetry_array_for_dll(r.dll, states, n), n)
            for start, count in WINDOWS:
                for f in range(start, min(n, start + count)):
                    img = r.render_hud_qimage(f)
                    raw = bytes(img.constBits())[: img.bytesPerLine() * img.height()]
                    (out / f"{v}_{f:05d}.z").write_bytes(zlib.compress(raw, 1))
                    meta["frames"].setdefault(v, []).append(f)
        finally:
            r.close()
        print("RENDERED", v, len(meta["frames"][v]), flush=True)
    meta["shape"] = [img.height(), img.bytesPerLine() // 4]
    (out / "meta.json").write_text(json.dumps(meta), encoding="utf-8")


def compare(a, b):
    import numpy as np
    ma = json.loads((Path(a) / "meta.json").read_text()); mb = json.loads((Path(b) / "meta.json").read_text())
    h, w = ma["shape"]
    total = {}
    worst = []
    for v, frames in ma["frames"].items():
        if v not in mb["frames"]:
            continue
        agg = dict(frames=0, max_diff=0, sum_abs=0, values=0, different_pixels=0, frames_diff=0)
        for f in frames:
            x = np.frombuffer(zlib.decompress((Path(a) / f"{v}_{f:05d}.z").read_bytes()), np.uint8).reshape(h, w, 4).astype(np.int16)
            y = np.frombuffer(zlib.decompress((Path(b) / f"{v}_{f:05d}.z").read_bytes()), np.uint8).reshape(h, w, 4).astype(np.int16)
            d = np.abs(x - y)
            px = int(np.any(d, axis=2).sum())
            agg["frames"] += 1; agg["max_diff"] = max(agg["max_diff"], int(d.max())); agg["sum_abs"] += int(d.sum())
            agg["values"] += d.size; agg["different_pixels"] += px; agg["frames_diff"] += px > 0
            if px:
                ys, xs = np.nonzero(np.any(d, axis=2))
                worst.append((v, f, px, int(d.max()), [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]))
        agg["MAE"] = agg["sum_abs"] / agg["values"]
        del agg["sum_abs"], agg["values"]
        total[v] = agg
        print("PARITY", v, json.dumps(agg), flush=True)
    for row in worst[:20]:
        print("DIFF", row)
    ok = all(t["max_diff"] == 0 for t in total.values())
    print("PARITY_" + ("EXACT" if ok else "DIFF"), ma["sha256"][:8], "vs", mb["sha256"][:8])
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("render"); r.add_argument("--dll", required=True); r.add_argument("--work", required=True)
    r.add_argument("--out", required=True); r.add_argument("--variants", default="A,B,C,E")
    c = sub.add_parser("compare"); c.add_argument("a"); c.add_argument("b")
    a = ap.parse_args()
    sys.exit(render(a) if a.cmd == "render" else compare(a.a, a.b))
