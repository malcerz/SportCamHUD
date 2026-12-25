"""P10.61F3B: a one-clip live mux keeps every frame wherever the source audio ends.

Two losses the mux reported as a success: the end of the audio rounded up to a microsecond put the last frame a
fraction of a microsecond behind it, and audio that ends before the last frame let ``-shortest`` cut the film there.

Real FFmpeg, no GPU: the raw video goes through stdin exactly as from the native exporters."""
import subprocess
from pathlib import Path

import pytest

from src.ffmpeg import generic_d3d11_exporter as generic
from src.ffmpeg.live_av_mux import audio_stream_duration_s, last_frame_ts_args, shortest_args

FFMPEG = Path(__file__).resolve().parents[1] / "runtime/common/ffmpeg/ffmpeg.exe"
FFPROBE = FFMPEG.with_name("ffprobe.exe")
real_ffmpeg = pytest.mark.skipif(not (FFMPEG.is_file() and FFPROBE.is_file()), reason="bundled FFmpeg not available")
FRAMES, FRAME_S = 60, 1001 / 30000


def _run(*args, stdin=None):
    done = subprocess.run([str(a) for a in args], input=stdin, capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors="replace")
    return done.stdout


@pytest.fixture(scope="module")
def raw_video(tmp_path_factory):
    out = tmp_path_factory.mktemp("raw") / "film.hevc"
    _run(FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30000/1001", "-frames:v", FRAMES, "-c:v", "libx265",
         "-preset", "ultrafast", "-x265-params", "log-level=error:bframes=0", "-pix_fmt", "yuv420p", "-f", "hevc", out)
    return out.read_bytes()


def _source(tmp_path, samples):
    """A recording whose sound has exactly this many samples (48 kHz)."""
    out = tmp_path / f"sound_{samples}.mp4"
    _run(FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=r=48000", "-af", f"atrim=end_sample={samples}", "-c:a", "aac", out)
    return out


def _played(movie, stream):
    """Packets a player presents; the AAC priming packet in front of time zero carries the flag D."""
    out = _run(FFPROBE, "-v", "error", "-select_streams", stream, "-show_entries", "packet=flags", "-of", "csv=p=0", movie).decode()
    return sum("D" not in flags for flags in out.split())


def _generic_mux(tmp_path, raw, source):
    plan = generic.GenericPlan(input_path=str(source), adapter_index=0, adapter_name="a", encoder="amf_native", main10=True,
                               full_range=False, out_w=320, out_h=180, fps_num=30000, fps_den=1001, target_kbps=1000,
                               max_kbps=1500, buffer_kbits=2000, rotation=0)
    out = tmp_path / f"out_{source.stem}.mp4"
    command, mode = generic.build_mux_cmd(str(FFMPEG), plan, str(out), FRAMES * FRAME_S, total_frames=FRAMES)
    assert mode == "copy"
    _run(*command, stdin=raw)
    return _played(out, "v:0"), _played(out, "a:0")


@real_ffmpeg
@pytest.mark.parametrize("extra", range(6))      # six lengths in a row cover every fraction of a microsecond
def test_audio_that_ends_inside_the_last_frame(tmp_path, raw_video, extra):
    samples = 95100 + extra                      # the last frame starts at sample 94494.4 and ends at 96096
    source = _source(tmp_path, samples)
    assert audio_stream_duration_s(str(FFPROBE), source) == pytest.approx(samples / 48000, abs=1e-9)
    assert _generic_mux(tmp_path, raw_video, source) == (FRAMES, _played(source, "a:0"))     # no sound is lost either


@real_ffmpeg
@pytest.mark.parametrize("missing_frames", [1.0, 1.4, 3.2, 20.5])
def test_audio_that_ends_before_the_last_frame(tmp_path, raw_video, missing_frames):
    source = _source(tmp_path, int((FRAMES - missing_frames) * FRAME_S * 48000))
    assert _generic_mux(tmp_path, raw_video, source) == (FRAMES, _played(source, "a:0"))


def test_shortest_is_dropped_only_when_the_audio_ends_before_the_last_frame():
    start_of_last = (FRAMES - 1) * FRAME_S
    assert shortest_args(30000, 1001, FRAMES, start_of_last - 0.001) == []
    for audio_s in (start_of_last + 0.001, FRAMES * FRAME_S, 100.0, None):
        assert shortest_args(30000, 1001, FRAMES, audio_s) == ["-shortest"]
    assert shortest_args(30000, 1001, 0, 0.5) == ["-shortest"]           # unknown film length: unchanged


def test_the_last_frame_never_ends_after_the_audio():
    base = ["-bsf:v", "setts=ts=N*1001/30000/TB:duration=1001/30000/TB"]
    tick = 1200000                                                       # time base of a raw HEVC stream
    for samples in range(94495, 96096, 7):
        expression = last_frame_ts_args(base, 30000, 1001, FRAMES, samples / 48000)[1]
        seconds = float(expression.split("floor(")[1].split("/TB")[0])
        end = (FRAMES - 1) * 40040 + int(seconds * tick + 0.001)
        assert end == samples * 25                                       # 1/48000 s = 25 ticks: exactly the end
