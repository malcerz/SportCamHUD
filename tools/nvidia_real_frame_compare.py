"""Full-frame comparison at one source frame: CPU reference vs real NVIDIA exports.

Usage:
    python tools/nvidia_real_frame_compare.py OUT_DIR --before MP4 --after MP4 [--frame 3596 --start 3536]

The reference is the frozen CPU/Python golden HUD (tests/golden_hud/fixtures) composited
over the same decoded source frame. Exports start at --start, so the matching export
frame index is frame - start. All three are decoded by the bundled FFmpeg (autorotate on,
8-bit RGB), and the crop regions of nvidia_hud_parity_crops are written side by side.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "tools"))
from nvidia_hud_parity_crops import FIXTURES, REGIONS, label  # noqa: E402

FFMPEG = PROJECT_ROOT / "runtime" / "common" / "ffmpeg" / "ffmpeg.exe"
SOURCE = r"D:\GoPro\2026-08-31\GX010239.MP4"


def decode(path: str, index: int, fps: float = 30000 / 1001) -> np.ndarray:
    t = index / fps
    cmd = [str(FFMPEG), "-v", "error", "-ss", f"{max(0.0, t - 1.0):.6f}", "-i", path,
           "-ss", "1.0" if t >= 1.0 else f"{t:.6f}", "-frames:v", "1",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape((2160, 3840, 3)).copy()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    ap.add_argument("--frame", type=int, default=3596)
    ap.add_argument("--start", type=int, default=3536)
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    src = decode(SOURCE, args.frame)
    hud = cv2.imread(str(FIXTURES / "golden_hud_rgba.png"), cv2.IMREAD_UNCHANGED)
    a = hud[:, :, 3:4].astype(np.float32) / 255.0
    ref = np.clip(hud[:, :, :3] * a + src * (1.0 - a), 0, 255).astype(np.uint8)
    before = decode(args.before, args.frame - args.start)
    after = decode(args.after, args.frame - args.start)
    for name, img in (("ref_cpu", ref), ("nvidia_before", before), ("nvidia_after", after)):
        cv2.imwrite(str(args.out_dir / f"full_{name}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    half = lambda im: cv2.resize(im, (1920, 1080), interpolation=cv2.INTER_AREA)  # noqa: E731
    cv2.imwrite(str(args.out_dir / "full_compare_ref_before_after.jpg"),
                np.vstack([label(half(ref), "REF CPU/Intel"), label(half(before), "NVIDIA before"),
                           label(half(after), "NVIDIA after")]), [cv2.IMWRITE_JPEG_QUALITY, 90])
    sep_w = 4
    for name, x1, y1, x2, y2 in REGIONS:
        sep = np.full((y2 - y1, sep_w, 3), 255, np.uint8)
        row = np.hstack([label(ref[y1:y2, x1:x2], "REF CPU/Intel"), label(sep, ""),
                         label(before[y1:y2, x1:x2], "NVIDIA before"), label(sep, ""),
                         label(after[y1:y2, x1:x2], "NVIDIA after")])
        cv2.imwrite(str(args.out_dir / f"real_crop_{name}.png"), row)
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
