"""P10.61E3a: a live mux must keep the last video frames when the source audio ends earlier (GoPro: ~20 ms per file).

Real FFmpeg, no GPU: the raw video goes through stdin exactly as from the native exporters."""
import subprocess
from pathlib import Path

import pytest

from src.ffmpeg.live_av_mux import (AudioSegment, audio_stream_duration_s, build_live_audio_inputs, last_frame_ts_args,
                                    raw_video_timestamp_args)

FFMPEG = Path(__file__).resolve().parents[1] / "runtime/common/ffmpeg/ffmpeg.exe"
FFPROBE = FFMPEG.with_name("ffprobe.exe")
pytestmark = pytest.mark.skipif(not (FFMPEG.is_file() and FFPROBE.is_file()), reason="bundled FFmpeg not available")
FRAMES = 60


def _run(*args, stdin=None):
    done = subprocess.run([str(FFMPEG), "-y", "-v", "error", *map(str, args)], input=stdin, capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors="replace")


def _sources(tmp_path, clips):
    """Raw H.264 of the whole film and per-clip audio files 20 ms shorter than their video."""
    raw = tmp_path / "film.h264"
    _run("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30000/1001", "-frames:v", FRAMES * clips, "-c:v", "libx264",
         "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-bf", "0", "-f", "h264", raw)
    files = []
    for i in range(clips):
        files.append(tmp_path / f"clip{i}.mp4")
        _run("-f", "lavfi", "-t", f"{FRAMES*1001/30000-0.030:.6f}", "-i", "sine=r=48000", "-c:a", "aac", files[-1])
    return raw.read_bytes(), files


def _mux(tmp_path, raw, files, total, *, fixed):
    audio = build_live_audio_inputs([AudioSegment(path=str(f)) for f in files], 1, ffprobe_exe=str(FFPROBE), pad_end=fixed)
    ts = raw_video_timestamp_args(str(FFMPEG), "h264", 30000, 1001)
    if not ts:
        pytest.skip("FFmpeg without input bitstream filters")
    if fixed and audio.mode == "copy":
        ts = last_frame_ts_args(ts, 30000, 1001, total, audio_stream_duration_s(str(FFPROBE), files[0]))
    out = tmp_path / f"out_{fixed}.mp4"
    _run("-r", "30000/1001", "-f", "h264", *ts, "-i", "pipe:0", *audio.input_args, "-map", "0:v:0", *audio.map_args,
         "-c:v", "copy", *audio.codec_args, "-shortest", "-t", f"{total*1001/30000:.6f}", out, stdin=raw)
    probe = subprocess.run([str(FFPROBE), "-v", "error", "-select_streams", "v", "-count_packets", "-show_entries",
                            "stream=nb_read_packets", "-of", "csv=p=0", str(out)], capture_output=True, text=True)
    return int(probe.stdout.strip().strip(",")), audio_stream_duration_s(str(FFPROBE), out)


@pytest.mark.parametrize("clips", [1, 3])
def test_last_frames_survive_audio_that_ends_earlier(tmp_path, clips):
    raw, files = _sources(tmp_path, clips)
    total = FRAMES * clips
    audio_s = audio_stream_duration_s(str(FFPROBE), files[0])
    assert 0 < FRAMES*1001/30000 - audio_s < 1001/30000            # precondition: ends inside the last frame
    assert _mux(tmp_path, raw, files, total, fixed=False)[0] < total    # the defect being fixed
    frames, audio_out = _mux(tmp_path, raw, files, total, fixed=True)
    assert frames == total
    assert abs(audio_out - total*1001/30000) < 0.05


def test_joined_audio_is_padded_only_on_request():
    files = [AudioSegment(path="a.mp4"), AudioSegment(path="b.mp4")]
    plain = build_live_audio_inputs(files, 1, has_audio=lambda _p: True)
    padded = build_live_audio_inputs(files, 1, has_audio=lambda _p: True, pad_end=True)
    assert "apad" not in " ".join(plain.map_args)
    assert "concat=n=2:v=0:a=1,apad[aout]" in " ".join(padded.map_args)
    assert build_live_audio_inputs(files[:1], 1, pad_end=True).codec_args == ["-c:a", "copy"]   # stays bit-exact
