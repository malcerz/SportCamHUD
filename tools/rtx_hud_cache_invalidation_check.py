"""Static-layer cache invalidation: a long-lived pipeline handle (cache history) must equal a fresh pipeline after
font / size / range changes, preset (indicator set) changes, HUD rotation toggles, scrubbing and clock-text changes.
Accepted tolerance (user decision): <=100 differing pixels, max_diff<=16 (known AA fringe); stale cache gives thousands."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import copy, ctypes, json, os, pickle
import numpy as np


def main():
    os.environ["TELEM_NVENC_DLL_OVERRIDE"] = str(ROOT / "runtime/nvidia/bin/telem_nvenc_native.dll")
    from src.ffmpeg.nvidia_native_preview import NvidiaNativePreviewRenderer
    from src.ffmpeg.nvidia_native_exporter import build_canonical_indicators
    from src.ffmpeg.nvidia_metric_values import register_layout_fonts, upload_metric_values
    from src.ffmpeg.nvidia_config import TelemIndicatorDesc, telemetry_array_for_dll
    from src.prepared_native_hud import native_states
    from PySide6.QtGui import QImage
    prov = pickle.load((ROOT / "scratch/rtx_hud_p0/matrix/provider.pickle").open("rb"))
    V = json.loads((ROOT / "scratch/rtx_hud_p0/variants_p2.json").read_text(encoding="utf-8"))
    n = prov.frames

    def arr(img):
        img = img.convertToFormat(QImage.Format_RGBA8888)
        w, h = img.width(), img.height()
        return np.frombuffer(bytes(img.constBits()), dtype=np.uint8).reshape(h, img.bytesPerLine() // 4, 4)[:, :w].astype(int)

    def show(r, k):
        return arr(r.render_state_qimage(native_states(prov, k, 1)[0]))

    def fresh(layout, k, rot):
        r = NvidiaNativePreviewRenderer(layout, prepared_hud_provider=prov)
        try:
            r.initialize()
            r.dll.telem_nvenc_set_hud_rotation(r.handle, 1 if rot else 0)
            return show(r, k)
        finally:
            r.close()

    def retarget(r, layout):
        register_layout_fonts(r.dll, r.handle, layout)
        inds = build_canonical_indicators(layout, prov.cache.static.auto_ranges)
        c = (TelemIndicatorDesc * len(inds))(*inds)
        assert r.dll.telem_nvenc_set_indicators(r.handle, c, len(inds))
        r.layout = layout
        r._metric_indicators = inds

    results, bad = [], 0

    def check(name, got, layout, k, rot, before=None):
        nonlocal bad
        if os.environ.get("INVAL_DUMP"):
            np.savez_compressed(os.path.join(os.environ["INVAL_DUMP"], f"{len(results):02d}.npz"), a=got)
        ref = fresh(layout, k, rot)
        d = np.abs(got - ref).max(axis=2)
        px, mx = int((d > 0).sum()), int(d.max())
        changed = int((np.abs(got - before).max(axis=2) > 0).sum()) if before is not None else -1
        ok = px <= 100 and mx <= 16
        bad += not ok
        results.append(dict(step=name, diff_px_vs_fresh=px, max_diff=mx, px_changed_vs_previous_step=changed, ok=ok))
        print("INVAL", json.dumps(results[-1]), flush=True)

    lay = V["R1"]                                    # clock + altitude ruler
    r = NvidiaNativePreviewRenderer(lay, prepared_hud_provider=prov)
    r.initialize()
    r.dll.telem_nvenc_set_hud_rotation(r.handle, 1)
    rot = True
    a = show(r, 0); check("start frame 0", a, lay, 0, rot)
    prev = a
    for name, k in (("next second (clock text change)", 45), ("scrub back to frame 0", 0), ("scrub to middle", n // 2), ("scrub to end", n - 1)):
        a = show(r, k); check(name, a, lay, k, rot, prev); prev = a
    for k in range(100, 140, 7):                     # consecutive frames across second boundaries
        a = show(r, k); check(f"consecutive frame {k}", a, lay, k, rot, prev); prev = a
    r.dll.telem_nvenc_set_hud_rotation(r.handle, 0); rot = False
    a = show(r, 120); check("orientation 180 -> 0", a, lay, 120, rot, prev); prev = a
    r.dll.telem_nvenc_set_hud_rotation(r.handle, 1); rot = True
    a = show(r, 120); check("orientation 0 -> 180", a, lay, 120, rot, prev); prev = a
    steps = [("font change (alt+clock Comic Sans)", {"alt_text": {"font": "Comic Sans MS"}, "time_display": {"font": "Comic Sans MS"}}),
             ("size change (clock 2.0, alt 22)", {"alt_text": {"size": 22.0}, "time_display": {"size": 2.0}}),
             ("range change (alt -20..40)", {"alt_text": {"min_val": -20.0, "max_val": 40.0}}),
             ("appearance change (flags/shadow)", {"time_display": {"show_date": False, "show_avg_speed": False}, "alt_text": {"shadow_enabled": False}})]
    cur = copy.deepcopy(lay)
    for name, ch in steps:
        for key, kv in ch.items():
            cur["indicators"][key].update(kv)
        retarget(r, cur)
        a = show(r, 120); check(name, a, cur, 120, rot, prev); prev = a
    preset = V["O"]                                  # different preset / indicator set (project change)
    retarget(r, preset); a = show(r, 120); check("preset change (test.json set)", a, preset, 120, rot, prev); prev = a
    retarget(r, lay); a = show(r, 120); check("back to original project", a, lay, 120, rot, prev)
    r.close()
    print("INVAL_" + ("PASS" if not bad else "FAIL"), flush=True)
    json.dump(results, open(ROOT / "scratch/rtx_hud_p0/cache_invalidation.json", "w"), indent=2)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
