"""NVIDIA Native colour probe (P10.54L2): pre-NVENC pixels of the production VideoProcessor composite.

Builds a synthetic decode-format frame (luma ramp over the whole code range incl. sub-black / super-white,
a Y x Cb x Cr grid incl. out-of-gamut chroma, mid-grey background) and a HUD with opaque and translucent
sRGB patches, runs ``telem_nvenc_debug_composite_frame`` (P10.54L2+) for each colour case and compares the
output surface read back before NVENC with the reference math:

* video passthrough: same depth -> identical codes; 10 -> 8 bit -> round(code / 4) for limited range,
  round(code * 255 / 1023) (chroma around 2^(n-1)) for full range;
* HUD: sRGB codes converted with the matrix of the signal (BT.709 or BT.2020 NCL) and the range of the
  signal, blended linearly with the background in the code domain (straight alpha).

Optionally (``--real NAME=PATH[:SECONDS]``) a real frame decoded by FFmpeg is pushed through the composite
without HUD to prove passthrough on camera footage.

usage: nvidia_color_probe.py OUT_JSON [--dll PATH] [--real NAME=MP4[:SEC]] [--case NAME ...]
"""
from __future__ import annotations

import argparse
import ctypes
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
W, H = 3840, 2160

# name: (signal, full_range, source_bit_depth, output_bit_depth, codec 0=HEVC 1=AV1)
CASES = {
    "sdr8_limited_hevc8": (1, 0, 8, 8, 0),
    "sdr8_full_hevc8": (1, 1, 8, 8, 0),
    "sdr8_limited_to_hevc10": (1, 0, 8, 10, 0),
    "sdr8_limited_to_av1": (1, 0, 8, 10, 1),
    "sdr10_limited_hevc10": (1, 0, 10, 10, 0),
    "sdr10_limited_to_hevc8": (1, 0, 10, 8, 0),
    "sdr10_full_to_hevc8": (1, 1, 10, 8, 0),
    "sdr10_limited_av1": (1, 0, 10, 10, 1),
    "hlg10_full_hevc10": (2, 1, 10, 10, 0),
    "hlg10_limited_hevc10": (2, 0, 10, 10, 0),
    "hlg10_full_av1": (2, 1, 10, 10, 1),
}
INVALID = {
    "hlg10_to_hevc8_rejected": (2, 1, 10, 8, 0),   # HDR -> SDR without tone mapping: configure must fail
    "hlg_8bit_source_rejected": (2, 1, 8, 8, 0),    # set_color_config must reject
}
KR_KB = {1: (0.2126, 0.0722), 2: (0.2627, 0.0593)}
HUD_COLORS = {"white": (255, 255, 255), "black": (0, 0, 0), "red": (255, 0, 0), "green": (0, 255, 0),
              "blue": (0, 0, 255), "grey50": (128, 128, 128), "orange": (255, 140, 0), "cyan": (0, 255, 255)}
HUD_ALPHAS = (255, 128, 64)
PATCH, STEP, X0, Y0 = 128, 160, 64, 64


def code_scale(bits: int, full: bool) -> tuple[float, float, float, float]:
    """(y_off, y_span, c_mid, c_span) of the YCbCr code range."""
    mx = (1 << bits) - 1
    if full:
        return 0.0, float(mx), float(1 << (bits - 1)), float(mx)
    k = 1 << (bits - 8)
    return 16.0 * k, 219.0 * k, 128.0 * k, 224.0 * k


def rgb_to_codes(rgb, signal: int, bits: int, full: bool) -> np.ndarray:
    kr, kb = KR_KB[signal]
    r, g, b = (np.asarray(rgb, dtype=np.float64) / 255.0).T
    y = kr * r + (1 - kr - kb) * g + kb * b
    cb = (b - y) / (2 * (1 - kb))
    cr = (r - y) / (2 * (1 - kr))
    yo, ys, cm, cs = code_scale(bits, full)
    return np.stack([yo + ys * y, cm + cs * cb, cm + cs * cr], axis=-1)


def convert_depth(codes: np.ndarray, plane: str, full: bool, src_bits: int, out_bits: int) -> np.ndarray:
    """Reference code conversion between 10 and 8 bit (no dithering, round half away from zero)."""
    c = codes.astype(np.float64)
    if src_bits == out_bits:
        return c
    if src_bits == 10:
        if not full:
            v = c / 4.0
        elif plane == "y":
            v = c * 255.0 / 1023.0
        else:
            v = (c - 512.0) * 255.0 / 1023.0 + 128.0
    else:
        if not full:
            v = c * 4.0
        elif plane == "y":
            v = c * 1023.0 / 255.0
        else:
            v = (c - 128.0) * 1023.0 / 255.0 + 512.0
    return np.clip(np.floor(v + 0.5), 0, (1 << out_bits) - 1)


def build_video(src_bits: int, full: bool) -> tuple[np.ndarray, np.ndarray, dict]:
    """Y (H x W) and interleaved CbCr (H/2 x W) code planes plus region descriptors."""
    mx = (1 << src_bits) - 1
    yo, ys, cm, _ = code_scale(src_bits, full)
    y = np.full((H, W), round(yo + ys * 0.45), dtype=np.int32)
    uv = np.full((H // 2, W), 1 << (src_bits - 1), dtype=np.int32)
    # Band B: luma ramp 0..max over x (chroma neutral), rows 640..1151
    ramp = np.round(np.linspace(0, mx, W)).astype(np.int32)
    y[640:1152, :] = ramp[None, :]
    # Band C: Y x Cb x Cr grid of 64x64 blocks, rows 1216..1855
    levels_y = [round(yo + ys * f) for f in (0.1, 0.5, 0.9)]
    lv = [0, (mx + 1) // 4, 1 << (src_bits - 1), 3 * (mx + 1) // 4, mx]
    blocks = []
    bx, by = 64, 1216
    for yv in levels_y:
        for cb in lv:
            for cr in lv:
                y[by:by + 64, bx:bx + 64] = yv
                uv[by // 2:(by + 64) // 2, bx:bx + 64:2] = cb
                uv[by // 2:(by + 64) // 2, bx + 1:bx + 64:2] = cr
                blocks.append((bx, by, yv, cb, cr))
                bx += 80
                if bx + 64 > W:
                    bx, by = 64, by + 80
    return y, uv, {"blocks": blocks, "bg_y": int(y[300, 3000]), "bg_c": int(uv[150, 3000])}


def pack_video(y: np.ndarray, uv: np.ndarray, bits: int) -> bytes:
    if bits == 8:
        return np.concatenate([y.astype(np.uint8).ravel(), uv.astype(np.uint8).ravel()]).tobytes()
    return np.concatenate([(y.astype(np.uint16) << 6).ravel(), (uv.astype(np.uint16) << 6).ravel()]).tobytes()


def unpack_out(buf: bytes, bits: int) -> tuple[np.ndarray, np.ndarray]:
    if bits == 8:
        a = np.frombuffer(buf, dtype=np.uint8).astype(np.int32)
    else:
        a = (np.frombuffer(buf, dtype=np.uint16) >> 6).astype(np.int32)
    return a[:W * H].reshape(H, W), a[W * H:W * H * 3 // 2].reshape(H // 2, W)


def build_hud() -> tuple[np.ndarray, list]:
    """Premultiplied BGRA HUD (as D2D renders it) and the patch list."""
    hud = np.zeros((H, W, 4), dtype=np.uint8)
    patches = []
    for row, a in enumerate(HUD_ALPHAS):
        for col, (name, rgb) in enumerate(HUD_COLORS.items()):
            x, yy = X0 + col * STEP, Y0 + row * STEP
            pre = [int(round(c * a / 255.0)) for c in rgb]
            hud[yy:yy + PATCH, x:x + PATCH] = (pre[2], pre[1], pre[0], a)
            patches.append({"name": name, "rgb": rgb, "alpha": a, "x": x, "y": yy})
    return hud, patches


def sample(yp: np.ndarray, uvp: np.ndarray, x: int, y: int, r: int = 16) -> np.ndarray:
    """Mean Y, Cb, Cr over a (2r x 2r) window centred at (x, y)."""
    ys = yp[y - r:y + r, x - r:x + r].astype(np.float64)
    c = uvp[(y - r) // 2:(y + r) // 2, (x - r) & ~1:(x + r) & ~1].astype(np.float64)
    return np.array([ys.mean(), c[:, 0::2].mean(), c[:, 1::2].mean()])


def run_case(dll, name: str, spec: tuple, cfg_mod, info_fn, hud: np.ndarray, patches: list,
             real_frames: dict) -> dict:
    signal, full, src_bits, out_bits, codec = spec
    handle = dll.telem_nvenc_create()
    res: dict = {"case": name, "signal": signal, "full_range": full, "source_bits": src_bits,
                 "output_bits": out_bits, "codec": "AV1" if codec else "HEVC"}
    try:
        cc = cfg_mod.TelemColorConfig(struct_size=ctypes.sizeof(cfg_mod.TelemColorConfig), signal=signal,
                                      full_range=full, source_bit_depth=src_bits)
        res["set_color_config"] = int(dll.telem_nvenc_set_color_config(handle, ctypes.byref(cc)))
        enc = cfg_mod.TelemEncoderConfig(codec=codec, quality_mode=0, bit_depth=out_bits, bitrate_bps=40_000_000,
                                         max_bitrate_bps=50_000_000, vbv_size_bits=40_000_000, gop_length=250)
        cfg = cfg_mod.TelemNvencConfig(width=W, height=H, fps_num=30000, fps_den=1001, ring_size=4,
                                       bit_depth=out_bits, preset_p1_to_p7=1, tuning_info=1, async_nvenc=0,
                                       enable_debug_layer=0, encoder_config=enc)
        res["configure"] = int(dll.telem_nvenc_configure(handle, ctypes.byref(cfg)))
        if not (res["set_color_config"] and res["configure"]):
            return res
        res["color_info"] = info_fn(dll, handle)
        y, uv, regions = build_video(src_bits, bool(full))
        vid = pack_video(y, uv, src_bits)
        out_len = W * H * 3 // 2 * (2 if out_bits == 10 else 1)
        out = ctypes.create_string_buffer(out_len)
        hud_c = np.ascontiguousarray(hud)
        ok = dll.telem_nvenc_debug_composite_frame(handle, vid, len(vid), hud_c.ctypes.data, hud_c.nbytes, 1,
                                                   out, out_len)
        res["composite"] = int(ok)
        if not ok:
            return res
        oy, ouv = unpack_out(out.raw, out_bits)

        def exp_plane(a, plane):
            return convert_depth(a, plane, bool(full), src_bits, out_bits)

        # passthrough: ramp band (rows 700..1100) and grid block centres (8x8 core)
        ey = exp_plane(y[700:1100], "y")
        dy = oy[700:1100] - ey
        ramp = {"max_abs": float(np.abs(dy).max()), "mae": float(np.abs(dy).mean()),
                "different_pixels": int((dy != 0).sum()), "pixels": int(dy.size),
                "first_last_out": [int(oy[900, 0]), int(oy[900, W - 1])]}
        errs, diff_blocks = [], 0
        for bx, by, yv, cb, cr in regions["blocks"]:
            cy = oy[by + 28:by + 36, bx + 28:bx + 36].astype(np.float64)
            cc_ = ouv[(by + 28) // 2:(by + 36) // 2, bx + 28:bx + 36]
            got = np.array([cy.mean(), cc_[:, 0::2].mean(), cc_[:, 1::2].mean()])
            exp = np.array([exp_plane(np.array([yv]), "y")[0], exp_plane(np.array([cb]), "c")[0],
                            exp_plane(np.array([cr]), "c")[0]])
            e = got - exp
            errs.append(np.abs(e).max())
            diff_blocks += int(np.abs(e).max() > 0)
        grid = {"blocks": len(errs), "max_abs": float(max(errs)), "mean_abs": float(np.mean(errs)),
                "different_blocks": diff_blocks}
        # HUD patches over the mid-grey background
        bg = np.array([regions["bg_y"], regions["bg_c"], regions["bg_c"]], dtype=np.float64)
        bg_out = np.array([exp_plane(np.array([bg[0]]), "y")[0], exp_plane(np.array([bg[1]]), "c")[0],
                           exp_plane(np.array([bg[2]]), "c")[0]])
        hud_rows = []
        for p in patches:
            ref = rgb_to_codes([p["rgb"]], signal, out_bits, bool(full))[0]
            a = p["alpha"] / 255.0
            exp = a * ref + (1 - a) * bg_out
            got = sample(oy, ouv, p["x"] + PATCH // 2, p["y"] + PATCH // 2)
            hud_rows.append({"name": p["name"], "alpha": p["alpha"], "out": [round(v, 2) for v in got],
                             "expected": [round(v, 2) for v in exp],
                             "err": [round(v, 2) for v in (got - exp)]})
        res["passthrough_ramp"] = ramp
        res["passthrough_grid"] = grid
        res["background_out"] = [round(v, 2) for v in sample(oy, ouv, 3000, 1000 - 400)]
        res["hud"] = hud_rows
        res["hud_max_abs_err"] = {
            str(a): max(max(abs(e) for e in r["err"]) for r in hud_rows if r["alpha"] == a) for a in HUD_ALPHAS}
        # real camera frame passthrough (no HUD)
        rf = real_frames.get(src_bits)
        if rf is not None:
            ry, ruv, label = rf
            vid = pack_video(ry, ruv, src_bits)
            ok = dll.telem_nvenc_debug_composite_frame(handle, vid, len(vid), None, 0, 0, out, out_len)
            if ok:
                oy2, ouv2 = unpack_out(out.raw, out_bits)
                dy2 = oy2 - exp_plane(ry, "y")
                duv2 = ouv2 - exp_plane(ruv, "c")
                res["real_frame"] = {"source": label,
                                     "y": {"max_abs": float(np.abs(dy2).max()), "mae": float(np.abs(dy2).mean()),
                                           "different": int((dy2 != 0).sum())},
                                     "cbcr": {"max_abs": float(np.abs(duv2).max()),
                                              "mae": float(np.abs(duv2).mean()), "different": int((duv2 != 0).sum())},
                                     "input_y_minmax": [int(ry.min()), int(ry.max())]}
    finally:
        dll.telem_nvenc_destroy(handle)
    return res


def load_real(spec: str) -> tuple[int, np.ndarray, np.ndarray, str]:
    name, _, rest = spec.partition("=")
    path, _, sec = rest.rpartition(":") if rest.count(":") > 1 else (rest, "", "")
    from src.video_helpers import find_executable
    ffprobe = find_executable("ffprobe") or "ffprobe"
    ffmpeg = find_executable("ffmpeg") or "ffmpeg"
    pf = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                         "stream=pix_fmt,width,height", "-of", "json", path], capture_output=True, text=True,
                        timeout=60, check=True)
    st = json.loads(pf.stdout)["streams"][0]
    bits = 10 if "10" in st["pix_fmt"] else 8
    if (st["width"], st["height"]) != (W, H):
        raise SystemExit(f"{path}: {st['width']}x{st['height']} != {W}x{H}")
    # Native planar output (no -pix_fmt): no swscale range/format conversion of the decoded codes.
    if st["pix_fmt"] not in ("yuv420p", "yuvj420p", "yuv420p10le"):
        raise SystemExit(f"{path}: unsupported pix_fmt {st['pix_fmt']}")
    raw = subprocess.run([ffmpeg, "-v", "error", "-noautorotate", "-ss", sec or "1", "-i", path, "-frames:v", "1",
                          "-f", "rawvideo", "-"], capture_output=True, timeout=120, check=True).stdout
    a = np.frombuffer(raw, dtype=np.uint16 if bits == 10 else np.uint8).astype(np.int32)
    y = a[:W * H].reshape(H, W)
    u = a[W * H:W * H + W * H // 4].reshape(H // 2, W // 2)
    v = a[W * H + W * H // 4:W * H * 3 // 2].reshape(H // 2, W // 2)
    uv = np.empty((H // 2, W), dtype=np.int32)
    uv[:, 0::2], uv[:, 1::2] = u, v
    return bits, y, uv, f"{name} ({st['pix_fmt']}, t={sec or '1'}s)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_json", type=Path)
    ap.add_argument("--dll", type=Path)
    ap.add_argument("--real", action="append", default=[], help="NAME=MP4[:SECONDS]; one per bit depth")
    ap.add_argument("--case", action="append", default=[])
    args = ap.parse_args()
    import src.ffmpeg.nvidia_config as cfg_mod
    dll = cfg_mod.load_native_pipeline(args.dll) if args.dll else cfg_mod.load_native_pipeline()
    caps = cfg_mod.native_color_caps(dll)
    if not caps & cfg_mod.NV_COLOR_CAP_DEBUG_FRAME:
        raise SystemExit(f"DLL has no telem_nvenc_debug_composite_frame (color caps 0x{caps:X})")
    real_frames = {}
    for spec in args.real:
        bits, y, uv, label = load_real(spec)
        real_frames[bits] = (y, uv, label)
    hud, patches = build_hud()
    cases = {k: v for k, v in CASES.items() if not args.case or k in args.case}
    results = {"color_caps": caps, "cases": [], "invalid": []}
    for name, spec in cases.items():
        r = run_case(dll, name, spec, cfg_mod, cfg_mod.query_native_color_info, hud, patches, real_frames)
        results["cases"].append(r)
        print(f"[COLOR PROBE] {name}: cfg={r.get('set_color_config')} conf={r.get('configure')} "
              f"comp={r.get('composite')} ramp={r.get('passthrough_ramp', {}).get('max_abs')} "
              f"grid={r.get('passthrough_grid', {}).get('max_abs')} hud={r.get('hud_max_abs_err')} "
              f"real={json.dumps(r.get('real_frame'))}", flush=True)
    for name, spec in INVALID.items():
        r = run_case(dll, name, spec, cfg_mod, cfg_mod.query_native_color_info, hud, patches, {})
        r["rejected"] = not (r.get("set_color_config") and r.get("configure"))
        results["invalid"].append(r)
        print(f"[COLOR PROBE] {name}: set={r.get('set_color_config')} configure={r.get('configure')} "
              f"rejected={r['rejected']}", flush=True)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
