"""Direct validation of telem_d3d11_generic.dll (any build) through its C ABI: invalid input, state machine,
preview tap edge cases, concurrent polling while stepping, cancel and repeated open/finish cycles.

    python Raporty/generic_dll_validation_20261101.py OUT_DIR VIDEO [--encoder hevc_nvenc] [--adapter 0]

Uses no HUD (NULL HUD pointer -> video only); the composite, the encoder and the preview tap are the real ones.
Prints one PASS/FAIL line per check and exits non-zero on any FAIL.
"""
from __future__ import annotations

import argparse
import ctypes
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from src.ffmpeg import generic_d3d11 as tg  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


def make_cfg(video: str, out: str, encoder: str, adapter: int, frames: int, keep: list, main10: int = 1,
             w: int = 3840, h: int = 2160):
    cfg = tg.TgPipelineConfig()
    cfg.struct_size = ctypes.sizeof(cfg)
    cfg.abi_version = tg.ABI_VERSION
    cfg.adapter_index = adapter
    keep += [video.encode("utf-8"), encoder.encode(), out.encode(), b"balanced"]
    cfg.input_path, cfg.encoder_name, cfg.output_path, cfg.quality = keep[-4:]
    cfg.out_width, cfg.out_height, cfg.hud_width, cfg.hud_height = w, h, w, h
    cfg.main10, cfg.full_range = main10, 0
    cfg.target_kbps, cfg.max_kbps, cfg.buffer_kbits = 40000, 50000, 80000
    cfg.gop, cfg.fps_num, cfg.fps_den, cfg.allow_hw_decode, cfg.max_frames = 60, 30000, 1001, 1, frames
    return cfg


def pcfg(w=960, h=540, every=15, rot=0, enabled=1, size=None):
    c = tg.TgPreviewConfig()
    c.struct_size = ctypes.sizeof(c) if size is None else size
    c.width, c.height, c.every_n_frames, c.rot180, c.enabled = w, h, every, rot, enabled
    return c


def finish(lib):
    st = tg.TgPipelineStats()
    st.struct_size = ctypes.sizeof(st)
    return lib.tg_pipeline_finish(ctypes.byref(st)), st


def run_frames(lib, n: int) -> int:
    steps = 0
    while steps < n and lib.tg_pipeline_step(None, 0, None, 0) == 0:
        steps += 1
    return steps


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("video")
    ap.add_argument("--encoder", default="hevc_nvenc")
    ap.add_argument("--adapter", type=int, default=0)
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    lib = tg.load_generic_dll()
    has_tap = hasattr(lib, "tg_preview_poll")
    keep: list = []
    check("abi version", lib.tg_get_abi_version() == tg.ABI_VERSION, f"abi={lib.tg_get_abi_version()}")
    buf = ctypes.create_string_buffer(1024)
    lib.tg_verify_libav_abi.argtypes = [ctypes.c_char_p, ctypes.c_int]
    check("libav ABI check", lib.tg_verify_libav_abi(buf, 1024) == 0, buf.value.decode()[:80])
    check("preview exports present", has_tap)
    out = lambda n: str(args.out_dir / n)  # noqa: E731

    # --- state machine without a pipeline ---------------------------------------
    if has_tap:
        frame_buf = (ctypes.c_char * (960 * 540 * 4))()
        info = tg.TgPreviewFrame()
        info.struct_size = ctypes.sizeof(info)
        check("poll before open returns 0", lib.tg_preview_poll(ctypes.addressof(frame_buf), len(frame_buf), ctypes.byref(info)) == 0)
        lib.tg_preview_set_enabled(1)
        lib.tg_preview_set_enabled(0)
        check("set_enabled without pipeline does not crash", True)
        check("configure before open fails cleanly", lib.tg_preview_configure(ctypes.byref(pcfg())) != 0,
              tg.last_error(lib))

    # --- invalid inputs ----------------------------------------------------------
    cases = [("missing file", str(args.out_dir / "does_not_exist.mp4")),
             ("not a video (text)", str(Path(__file__))),
             ("empty path", ""),
             ("directory", str(args.out_dir))]
    for label, path in cases:
        cfg = make_cfg(path, out("invalid.hevc"), args.encoder, args.adapter, 10, keep)
        rc = lib.tg_pipeline_open(ctypes.byref(cfg))
        check(f"invalid input: {label}", rc != 0, f"rc={rc} {tg.last_error(lib)[:70]}")
        if rc == 0:
            finish(lib)
    for label, kw in (("odd output size", dict(w=3839, h=2160)), ("unknown encoder", None)):
        if kw is None:
            cfg = make_cfg(args.video, out("invalid.hevc"), "no_such_encoder", args.adapter, 10, keep)
        else:
            cfg = make_cfg(args.video, out("invalid.hevc"), args.encoder, args.adapter, 10, keep, **kw)
        rc = lib.tg_pipeline_open(ctypes.byref(cfg))
        check(f"invalid config: {label}", rc != 0, f"rc={rc} {tg.last_error(lib)[:70]}")
        if rc == 0:
            finish(lib)
    cfg = make_cfg(args.video, out("small.hevc"), args.encoder, args.adapter, 10, keep)
    cfg.struct_size = 16
    check("config with too small struct_size is refused", lib.tg_pipeline_open(ctypes.byref(cfg)) != 0)

    # --- valid run + preview edge cases -------------------------------------------
    cfg = make_cfg(args.video, out("valid1.hevc"), args.encoder, args.adapter, 120, keep)
    rc = lib.tg_pipeline_open(ctypes.byref(cfg))
    check("valid open after failures", rc == 0, tg.last_error(lib) if rc else "")
    if rc == 0 and has_tap:
        check("second open while open is refused", lib.tg_pipeline_open(ctypes.byref(cfg)) != 0)
        check("configure with too small struct refused", lib.tg_preview_configure(ctypes.byref(pcfg(size=8))) != 0)
        for label, c in (("odd width", pcfg(w=961)), ("tiny", pcfg(w=8, h=8)), ("huge", pcfg(w=8192, h=4320))):
            check(f"configure invalid size: {label}", lib.tg_preview_configure(ctypes.byref(c)) != 0)
        check("configure ok", lib.tg_preview_configure(ctypes.byref(pcfg(every=10))) == 0, tg.last_error(lib))
        check("configure twice refused", lib.tg_preview_configure(ctypes.byref(pcfg())) != 0)
        small = (ctypes.c_char * 100)()
        seen, seqs, idxs, errors = [], [], [], []
        stop = threading.Event()

        def hammer():
            b = (ctypes.c_char * (960 * 540 * 4))()
            fi = tg.TgPreviewFrame()
            fi.struct_size = ctypes.sizeof(fi)
            n = 0
            while not stop.is_set():
                r = lib.tg_preview_poll(ctypes.addressof(b), len(b), ctypes.byref(fi))
                if r == 1:
                    seqs.append(fi.sequence)
                    idxs.append(fi.frame_index)
                    if bytes(b[:4]) == b"\0\0\0\0" and bytes(b[-4:]) == b"\0\0\0\0":
                        errors.append("all-zero frame edges")
                elif r < 0:
                    errors.append(f"poll rc {r}")
                n += 1

        th = threading.Thread(target=hammer, daemon=True)
        th.start()
        t0 = time.time()
        steps = run_frames(lib, 60)
        lib.tg_preview_set_enabled(0)
        steps += run_frames(lib, 20)  # disabled: nothing may be captured
        lib.tg_preview_set_enabled(1)
        steps += run_frames(lib, 40)
        time.sleep(0.3)
        stop.set()
        th.join(2)
        check("120 frames stepped while polling/toggling", steps == 120, f"steps={steps} {time.time() - t0:.1f}s")
        check("preview frames delivered", len(seqs) >= 8, f"{len(seqs)} frames, indices {idxs[:6]}...")
        check("sequence strictly increasing", all(b > a for a, b in zip(seqs, seqs[1:])))
        check("frame indices follow the cadence", all(i % 10 == 0 for i in idxs), str(sorted(set(i % 10 for i in idxs))))
        check("no poll errors / empty frames", not errors, str(errors[:3]))
        rc_f, st = finish(lib)
        check("finish rc 0", rc_f == 0 and st.frames_encoded == 120, f"rc={rc_f} frames={st.frames_encoded}")
        ps = tg.TgPreviewStats()
        ps.struct_size = ctypes.sizeof(ps)
        check("stats readable after finish", lib.tg_preview_get_stats(ctypes.byref(ps)) == 0)
        d = tg.struct_to_dict(ps)
        check("no dropped/failed captures", d["errors"] == 0 and d["captured"] == d["ready"],
              f"captured={d['captured']} ready={d['ready']} dropped={d['dropped_busy']}")
        check("disabled window captured nothing", d["offered"] == 10,
              f"offered={d['offered']} (12 cadence slots in 120 frames, 2 fell into the disabled window)")
        fi2 = tg.TgPreviewFrame()
        fi2.struct_size = ctypes.sizeof(fi2)
        check("poll after finish is safe", lib.tg_preview_poll(ctypes.addressof(frame_buf), len(frame_buf),
                                                              ctypes.byref(fi2)) in (0, 1))
    elif rc == 0:
        finish(lib)

    # --- poll with a too small buffer when a frame is ready ------------------------
    if has_tap:
        cfg = make_cfg(args.video, out("small_buf.hevc"), args.encoder, args.adapter, 40, keep)
        if lib.tg_pipeline_open(ctypes.byref(cfg)) == 0:
            lib.tg_preview_configure(ctypes.byref(pcfg(every=5)))
            run_frames(lib, 30)
            time.sleep(0.2)
            run_frames(lib, 5)
            r = lib.tg_preview_poll(ctypes.addressof(small), len(small), None)
            check("poll with undersized buffer is an error, not a write", r < 0, f"rc={r}")
            finish(lib)

    # --- cancel from another thread -------------------------------------------------
    cfg = make_cfg(args.video, out("cancel.hevc"), args.encoder, args.adapter, 300, keep)
    if lib.tg_pipeline_open(ctypes.byref(cfg)) == 0:
        if has_tap:
            lib.tg_preview_configure(ctypes.byref(pcfg()))
        run_frames(lib, 25)
        threading.Thread(target=lib.tg_pipeline_cancel, daemon=True).start()
        time.sleep(0.1)
        r = lib.tg_pipeline_step(None, 0, None, 0)
        check("step after cancel returns CANCELLED", r == -61, f"rc={r}")
        rc_f, st = finish(lib)
        check("finish after cancel", rc_f in (0, -61), f"rc={rc_f} frames={st.frames_encoded}")
    else:
        check("cancel scenario open", False, tg.last_error(lib))

    # --- repeated cycles (state reset, resource release) ----------------------------
    ok = 0
    for i in range(4):
        cfg = make_cfg(args.video, out(f"cycle{i}.hevc"), args.encoder, args.adapter, 30, keep)
        if lib.tg_pipeline_open(ctypes.byref(cfg)) != 0:
            break
        if has_tap and lib.tg_preview_configure(ctypes.byref(pcfg(every=5))) != 0:
            finish(lib)
            break
        n = run_frames(lib, 30)
        rc_f, _ = finish(lib)
        ok += int(n == 30 and rc_f == 0)
    check("4 open/configure/step/finish cycles", ok == 4, f"{ok}/4")

    bad = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
