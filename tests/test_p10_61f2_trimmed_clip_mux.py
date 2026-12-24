"""P10.61F2: sound and joined clips stay on the picture of a losslessly trimmed MP4.

Real FFmpeg, no GPU."""
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ffmpeg.kept_segments import segment_inputs
from src.ffmpeg.live_av_mux import AudioSegment, build_live_audio_inputs
from src.mp4_edit_list import hides_lead_frames

FFMPEG = Path(__file__).resolve().parents[1] / "runtime/common/ffmpeg/ffmpeg.exe"
FFPROBE = FFMPEG.with_name("ffprobe.exe")
real_ffmpeg = pytest.mark.skipif(not (FFMPEG.is_file() and FFPROBE.is_file()), reason="bundled FFmpeg not available")
FPS = 30000 / 1001


def test_a_whole_clip_is_not_opened_with_a_seek():
    """``-ss 0`` skips the AAC priming packet in front of time zero: the sound came 21 ms early."""
    whole = SimpleNamespace(path="a.mp4", start=0.0, duration=4.0, fps=FPS)
    later = SimpleNamespace(path="a.mp4", start=2.0, duration=1.0, fps=FPS)
    args = segment_inputs([whole, later])
    assert args.count("-ss") == 1
    assert args.index("-ss") > args.index("-i")


def test_generic_opens_a_whole_clip_without_a_seek(monkeypatch):
    from src.ffmpeg import generic_d3d11_exporter as generic
    monkeypatch.setattr(generic, "_audio_duration_s", lambda *_a: None)
    monkeypatch.setattr("src.ffmpeg.live_av_mux.raw_video_timestamp_args", lambda *_a, **_k: [])
    segments = [SimpleNamespace(path="a.mp4", start=start, duration=2.0, frames=60, output_first=first, has_audio=True)
                for start, first in ((0.0, 0), (3.0, 60))]
    plan = SimpleNamespace(segments=segments, input_path="a.mp4", fps_num=30000, fps_den=1001, signal=next(iter(generic.COLOR_TAGS)),
                           full_range=False, rotation=0)
    command, _mode = generic.build_mux_cmd("ffmpeg.exe", plan, "out.mp4", 4.0)
    assert command.count("-ss") == 1
    assert command[command.index("-ss") + 1].startswith("3.0")


def _run(*args):
    done = subprocess.run([str(FFMPEG), "-y", "-v", "error", *map(str, args)], capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors="replace")
    return done.stdout


def _packets(path, stream):
    out = subprocess.run([str(FFPROBE), "-v", "error", "-select_streams", stream, "-show_entries", "packet=pts_time,data_hash",
                          "-show_data_hash", "md5", "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
    return [(float(line.split(",")[0]), line.split(",")[1]) for line in out.split() if line]


@pytest.fixture
def clips(tmp_path):
    """A plain recording and a stream copy of it from the middle of a GOP (30 hidden frames)."""
    source, trimmed = tmp_path / "source.mp4", tmp_path / "trimmed.mp4"
    _run("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30000/1001", "-f", "lavfi", "-i", "sine=r=48000", "-t", f"{120 / FPS:.6f}",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", 30, "-keyint_min", 30, "-sc_threshold", 0,
         "-bf", 0, "-c:a", "aac", source)
    _run("-ss", f"{59.5 / FPS:.6f}", "-i", source, "-c", "copy", trimmed)
    return source, trimmed


@real_ffmpeg
def test_sound_of_hidden_frames_is_not_muxed(clips, tmp_path):
    source, trimmed = clips
    assert hides_lead_frames(trimmed) and not hides_lead_frames(source)
    for clip in clips:
        audio = build_live_audio_inputs([AudioSegment(str(clip))], first_input_index=1, ffprobe_exe=str(FFPROBE))
        out = tmp_path / f"out_{clip.name}"
        _run("-i", clip, *audio.input_args, "-map", "0:v", *audio.map_args, "-c:v", "copy", *audio.codec_args, out)
        before, after = _packets(clip, "a:0"), _packets(out, "a:0")
        if clip == source:
            assert audio.codec_args == ["-c:a", "copy"] and after == before
        else:
            assert before[0][0] < -0.9                               # precondition: a second of hidden sound
            assert 0.0 <= after[0][0] < 0.03
            assert after == [packet for packet in before if packet[0] >= 0.0]    # same bytes, same times
