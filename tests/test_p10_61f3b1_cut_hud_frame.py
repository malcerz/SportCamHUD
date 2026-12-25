"""P10.61F3B1: CUDA with cuts drew the HUD of the previous frame on every sixth frame.

``setpts`` drops the fraction of N/FRAME_RATE/TB; one tick before the time of its HUD frame, a picture got the HUD
frame before it from ``overlay``.
"""
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest

from src.ffmpeg.command_builder import _build_stream_ffmpeg_cmd
from src.ffmpeg.streaming import cut_select_regions

FFMPEG = Path(__file__).resolve().parents[1] / "runtime/common/ffmpeg/ffmpeg.exe"


@pytest.mark.skipif(not FFMPEG.is_file(), reason="runtime FFmpeg missing")
@pytest.mark.parametrize("rate,time_base", [("30000/1001", "1/30000"), ("60000/1001", "1/90000"), ("25", "1/90000"),
                                            ("50", "1/12800"), ("24000/1001", "1/24000"), ("30", "1/1000")])
def test_every_kept_picture_meets_its_own_hud_frame(rate, time_base):
    fps, tick, frames, cuts = Fraction(rate), Fraction(time_base), 1500, [(100, 180), (700, 701)]
    _cmd, graph = _build_stream_ffmpeg_cmd(
        str(FFMPEG), ["-i", "film.mp4"], "out.mp4", canvas_w=64, canvas_h=64, stream_w=2, stream_h=2, render_w=64, render_h=64,
        resolution_name="source", generation_fps=float(fps), encoder="nv",
        cut_regions=cut_select_regions([(a / float(fps), b / float(fps)) for a, b in cuts], float(fps)))
    chain = graph.split(";")[0].removeprefix("[0:v]").removesuffix("[v0cut]")
    done = subprocess.run([str(FFMPEG), "-v", "error", "-f", "lavfi", "-i", f"color=s=16x16:r={rate}", "-frames:v", str(frames - 81),
                           "-vf", f"settb={time_base},{chain}", "-enc_time_base", "filter", "-fps_mode", "passthrough", "-f", "framecrc", "-"],
                          check=True, capture_output=True, text=True, timeout=60).stdout
    assert f"#tb 0: {tick.numerator}/{tick.denominator}" in done
    shown = [int(line.split(",")[2]) * tick for line in done.splitlines() if line and not line.startswith("#")]
    assert len(shown) == frames - 81
    late = [t - n / fps for n, t in enumerate(shown)]                 # the picture against HUD frame n
    assert min(late) >= 0 and max(late) < tick
