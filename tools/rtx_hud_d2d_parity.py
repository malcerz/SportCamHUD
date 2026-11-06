"""Pre-encode HUD surface parity for NVIDIA D2D changes (one DLL per process).

render:  python tools/rtx_hud_d2d_parity.py render --dll X.dll --work WORK --out DIR [--variants A,B,C,D,E,H]
         Uploads the whole prepared telemetry table (as the export does), HUD rotation 180 (as GX010427) and renders
         consecutive frames of several windows with ONE renderer per variant (cache history as in an export).
         Variants are derived from WORK/variants.json["A"] (the user's preset):
           A full HUD, M map only, B compass only, C Garmin segment bar only, D compass + segment bar, E empty HUD,
           H sequence on one handle: layout A -> changed compass/segment style + size -> HUD rotation 0 -> rotation 180
             -> renderer closed and re-created (new D3D11/D2D device) -> layout A again.
         Every premultiplied BGRA surface is stored zlib-compressed.
compare: python tools/rtx_hud_d2d_parity.py compare DIR_A DIR_B [--json OUT]
         max_diff, MAE, different_pixels per variant, per frame, plus diff bounding boxes.
"""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import argparse, copy, json, os, pickle, zlib, hashlib

# 0..: no heading yet ("--"), 136..: battery text change at 142, 1080..: change at 1086,
# 1585..: heading appears at 1593, 1690..: fastest turn, then middle and end of the clip.
WINDOWS = ((0, 24), (136, 12), (1080, 12), (1585, 16), (1690, 30), (2260, 24), (4530, 28))
H_FRAMES = (1700, 1701, 1702, 142, 143)


def derive(work):
    variants = json.loads((Path(work) / "variants.json").read_text(encoding="utf-8"))
    A = variants["A"]
    def only(*keys):
        v = copy.deepcopy(A)
        v["indicators"] = {k: copy.deepcopy(A["indicators"][k]) for k in keys}
        return v
    out = {"A": A, "M": only("track_map"), "B": only("compass"), "C": only("fit_garmin_battery_percent_text"),
           "D": only("compass", "fit_garmin_battery_percent_text"), "E": dict(copy.deepcopy(A), indicators={})}
    h = copy.deepcopy(A)
    c = h["indicators"]["compass"]; c["size"] = round(float(c["size"]) * 1.25, 3); c["compass_ring_color"] = "#FFC040"
    s = h["indicators"]["fit_garmin_battery_percent_text"]; s["size"] = round(float(s["size"]) * 1.2, 3)
    s["segment_color_start"] = "#21E5FF"; s["label"] = "Garmin Bat"
    out["H2"] = h
    return out


def frame_list(n, stride=0):
    """Ascending frames of WINDOWS; with --stride S also every S-th frame of the whole clip and its last frames."""
    frames = {f for start, count in WINDOWS for f in range(start, min(n, start + count))}
    if stride:
        frames |= set(range(0, n, stride)) | set(range(max(0, n - 8), n))
    return sorted(frames)


def render(args):
    from user_data_isolation import isolate_user_dirs
    isolate_user_dirs(Path(args.out) / "userdata")
    os.environ["TELEM_NVENC_DLL_OVERRIDE"] = str(Path(args.dll).resolve())
    os.environ.pop("TELEM_NVIDIA_DIAG_SKIP", None)
    os.environ.pop("TELEM_NVIDIA_HUD_TIMING", None)
    from src.ffmpeg.nvidia_native_preview import NvidiaNativePreviewRenderer
    from src.ffmpeg.nvidia_config import telemetry_array_for_dll, TelemIndicatorDesc
    from src.ffmpeg.nvidia_metric_values import upload_metric_values
    from src.ffmpeg.nvidia_native_exporter import build_canonical_indicators, build_map_indicator_desc
    from src.prepared_native_hud import native_states
    work = Path(args.work)
    provider = pickle.loads((work / "provider_hyb.pickle").read_bytes())
    layouts = derive(work)
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    meta = {"dll": args.dll, "sha256": hashlib.sha256(Path(args.dll).read_bytes()).hexdigest(), "frames": {},
            "env": {k: v for k, v in os.environ.items() if k.startswith("TELEM_")}}
    n = provider.frames
    states = native_states(provider, 0, n)
    shape = []

    def open_renderer(layout, rot=1):
        r = NvidiaNativePreviewRenderer(layout, prepared_hud_provider=provider)
        assert r.initialize()
        r.dll.telem_nvenc_set_hud_rotation(r.handle, rot)
        upload_metric_values(r.dll, r.handle, layout, provider, r._metric_indicators, frame=None)
        assert r.dll.telem_nvenc_set_telemetry(r.handle, telemetry_array_for_dll(r.dll, states, n), n)
        return r

    def grab(r, name, f):
        img = r.render_hud_qimage(f)
        raw = bytes(img.constBits())[: img.bytesPerLine() * img.height()]
        (out / f"{name}_{f:05d}.z").write_bytes(zlib.compress(raw, 1))
        meta["frames"].setdefault(name, []).append(f)
        if not shape:
            shape.extend([img.height(), img.bytesPerLine() // 4])

    for v in args.variants.split(","):
        if v == "H":
            r = open_renderer(layouts["A"])
            try:
                for f in H_FRAMES: grab(r, "H1_A", f)
                inds = build_canonical_indicators(layouts["H2"], provider.cache.static.auto_ranges)
                md = build_map_indicator_desc(layouts["H2"])
                if md: inds.append(md)
                r.dll.telem_nvenc_set_indicators(r.handle, (TelemIndicatorDesc * len(inds))(*inds), len(inds))
                upload_metric_values(r.dll, r.handle, layouts["H2"], provider, inds, frame=None)
                for f in H_FRAMES: grab(r, "H2_style", f)
                r.dll.telem_nvenc_set_hud_rotation(r.handle, 0)
                for f in H_FRAMES: grab(r, "H3_rot0", f)
                r.dll.telem_nvenc_set_hud_rotation(r.handle, 1)
                for f in H_FRAMES: grab(r, "H4_rot180", f)
            finally:
                r.close()
            r = open_renderer(layouts["A"])   # new pipeline handle = new D3D11/D2D device
            try:
                for f in H_FRAMES: grab(r, "H5_newdev", f)
            finally:
                r.close()
            print("RENDERED H", flush=True)
            continue
        r = open_renderer(layouts[v], args.rot)
        try:
            for f in frame_list(n, args.stride):
                grab(r, v, f)
        finally:
            r.close()
        print("RENDERED", v, len(meta["frames"][v]), flush=True)
    meta["shape"] = shape
    (out / "meta.json").write_text(json.dumps(meta), encoding="utf-8")


def compare(a, b, json_out=None):
    import numpy as np
    ma = json.loads((Path(a) / "meta.json").read_text()); mb = json.loads((Path(b) / "meta.json").read_text())
    h, w = ma["shape"]
    total, per_frame = {}, {}
    for v, frames in ma["frames"].items():
        if v not in mb["frames"]:
            continue
        agg = dict(frames=0, max_diff=0, sum_abs=0, values=0, different_pixels=0, frames_diff=0, bbox=None)
        rows = []
        for f in frames:
            x = np.frombuffer(zlib.decompress((Path(a) / f"{v}_{f:05d}.z").read_bytes()), np.uint8).reshape(h, w, 4).astype(np.int16)
            y = np.frombuffer(zlib.decompress((Path(b) / f"{v}_{f:05d}.z").read_bytes()), np.uint8).reshape(h, w, 4).astype(np.int16)
            d = np.abs(x - y)
            m = np.any(d, axis=2)
            px = int(m.sum())
            mx = int(d.max())
            agg["frames"] += 1; agg["max_diff"] = max(agg["max_diff"], mx); agg["sum_abs"] += int(d.sum())
            agg["values"] += d.size; agg["different_pixels"] += px; agg["frames_diff"] += px > 0
            box = None
            if px:
                ys, xs = np.nonzero(m)
                box = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
                bb = agg["bbox"]
                agg["bbox"] = box if bb is None else [min(bb[0], box[0]), min(bb[1], box[1]), max(bb[2], box[2]), max(bb[3], box[3])]
            rows.append([f, px, mx, box])
        agg["MAE"] = agg["sum_abs"] / agg["values"]
        del agg["sum_abs"], agg["values"]
        total[v] = agg
        per_frame[v] = rows
        print("PARITY", v, json.dumps(agg), flush=True)
    if json_out:
        Path(json_out).write_text(json.dumps({"a": ma["sha256"], "b": mb["sha256"], "total": total, "per_frame": per_frame}), encoding="utf-8")
    ok = all(t["max_diff"] == 0 for t in total.values())
    print("PARITY_" + ("EXACT" if ok else "DIFF"), ma["sha256"][:8], "vs", mb["sha256"][:8])
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("render"); r.add_argument("--dll", required=True); r.add_argument("--work", required=True)
    r.add_argument("--out", required=True); r.add_argument("--variants", default="A,B,C,D,E,H")
    r.add_argument("--stride", type=int, default=0, help="add every N-th frame of the clip (0 = windows only)")
    r.add_argument("--rot", type=int, default=1, help="HUD rotation 180 (1, GX010427) or 0 for variants A-E")
    c = sub.add_parser("compare"); c.add_argument("a"); c.add_argument("b"); c.add_argument("--json")
    a = ap.parse_args()
    sys.exit(render(a) if a.cmd == "render" else compare(a.a, a.b, a.json))
