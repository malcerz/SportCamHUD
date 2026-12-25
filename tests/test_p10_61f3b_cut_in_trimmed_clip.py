"""P10.61F3B: a cut inside a losslessly trimmed MP4 keeps the sound on the picture.

After ``-ss`` FFmpeg skipped the hidden lead of the sound a second time: the kept range began with sound from up to
that much later and ended in silence.  Real FFmpeg, no GPU; the exported sound is compared with the source samples."""
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from src.ffmpeg import generic_d3d11_exporter as generic
from src.ffmpeg.kept_segments import segment_inputs
from src.ffmpeg.live_av_mux import AudioSegment, build_live_audio_inputs
from src.mp4_edit_list import exact_audio_seek_args, hides_lead_frames

FFMPEG = Path(__file__).resolve().parents[1] / "runtime/common/ffmpeg/ffmpeg.exe"
FFPROBE = FFMPEG.with_name("ffprobe.exe")
pytestmark = pytest.mark.skipif(not (FFMPEG.is_file() and FFPROBE.is_file()), reason="bundled FFmpeg not available")
FPS, RATE = 30000 / 1001, 48000
STARTS = (2, 9, 20, 33, 47)          # frames of the trimmed clip where the kept range starts
KEPT = 30                            # its length in frames


def _run(*args, stdin=None):
    done = subprocess.run([str(FFMPEG), "-y", "-v", "error", *map(str, args)], input=stdin, capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors="replace")
    return done.stdout


def _sound(*args):
    return np.frombuffer(_run(*args, "-ac", 1, "-ar", RATE, "-f", "s16le", "-"), np.int16).astype(float)


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    folder = tmp_path_factory.mktemp("clips")
    source, trimmed = folder / "source.mp4", folder / "trimmed.mp4"
    # a rising tone: every moment sounds different
    _run("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30000/1001", "-f", "lavfi", "-i", "aevalsrc=0.5*sin(2*PI*(300*t+200*t*t)):s=48000",
         "-t", f"{150 / FPS:.6f}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", 30, "-keyint_min", 30,
         "-sc_threshold", 0, "-bf", 0, "-c:a", "aac", source)
    _run("-ss", f"{59.5 / FPS:.6f}", "-i", source, "-c", "copy", trimmed)
    assert hides_lead_frames(trimmed) and not hides_lead_frames(source)
    return dict(source=source, trimmed=trimmed, sound={p: _sound("-i", p, "-map", "0:a") for p in (source, trimmed)})


def _offset_ms(clip_sound, exported, start_s):
    """How much later than the picture this part of the source sound is, from the middle half second."""
    part = exported[int(0.25 * RATE):int(0.75 * RATE)]
    assert len(part) == int(0.5 * RATE) and np.abs(part).max() > 1000, "silence instead of sound"
    size = 1 << int(np.ceil(np.log2(len(clip_sound) + len(part))))
    match = np.fft.irfft(np.fft.rfft(clip_sound, size) * np.conj(np.fft.rfft(part, size)), size)[:len(clip_sound) - len(part)]
    return (int(np.argmax(match)) / RATE - 0.25 - start_s) * 1000


@pytest.fixture(scope="module")
def raw_video(tmp_path_factory):
    out = tmp_path_factory.mktemp("raw") / "film.hevc"
    _run("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30000/1001", "-frames:v", KEPT * len(STARTS), "-c:v", "libx265", "-preset", "ultrafast",
         "-x265-params", "log-level=error:bframes=0", "-pix_fmt", "yuv420p", "-f", "hevc", out)
    return out.read_bytes()


@pytest.mark.parametrize("name", ["source", "trimmed"])
def test_generic_film(clips, raw_video, tmp_path, name):
    path = clips[name]
    segments = [SimpleNamespace(path=str(path), start=f / FPS, duration=KEPT / FPS, frames=KEPT, output_first=i * KEPT, has_audio=True)
                for i, f in enumerate(STARTS)]
    plan = generic.GenericPlan(input_path=str(path), adapter_index=0, adapter_name="a", encoder="amf_native", main10=True, full_range=False,
                               out_w=320, out_h=180, fps_num=30000, fps_den=1001, target_kbps=1000, max_kbps=1500, buffer_kbits=2000,
                               rotation=0, segments=segments)
    out, frames = tmp_path / "film.mp4", KEPT * len(STARTS)
    command, _mode = generic.build_mux_cmd(str(FFMPEG), plan, str(out), frames / FPS, total_frames=frames)
    done = subprocess.run(command, input=raw_video, capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors="replace")
    film = _sound("-i", out, "-map", "0:a")
    for i, first in enumerate(STARTS):
        exported = film[round(i * KEPT / FPS * RATE):]
        assert abs(_offset_ms(clips["sound"][path], exported, first / FPS)) < 0.1, (i, first)


@pytest.mark.parametrize("name", ["source", "trimmed"])
def test_shared_segment_inputs(clips, name):
    path = clips[name]
    segments = [AudioSegment(path=str(path), start_s=f / FPS, duration_s=KEPT / FPS) for f in STARTS]
    audio = build_live_audio_inputs(segments, first_input_index=0, ffprobe_exe=str(FFPROBE))
    film = _sound(*audio.input_args, *audio.map_args)
    for i, first in enumerate(STARTS):
        exported = film[round(i * KEPT / FPS * RATE):]
        assert abs(_offset_ms(clips["sound"][path], exported, first / FPS)) < 0.5, (i, first)      # -t rounds each range


@pytest.mark.parametrize("name", ["source", "trimmed"])
def test_cpu_segment_inputs(clips, name):
    path = clips[name]
    for first in STARTS:
        segment = SimpleNamespace(path=str(path), start=first / FPS, duration=KEPT / FPS, fps=FPS)
        exported = _sound(*segment_inputs([segment]), "-map", "0:a")
        assert abs(_offset_ms(clips["sound"][path], exported, (first - 0.25) / FPS)) < 0.1, first


def test_ordinary_files_are_opened_as_before(clips):
    assert exact_audio_seek_args(clips["source"]) == [] and exact_audio_seek_args("missing.mp4") == []
    whole = [AudioSegment(path=str(clips["trimmed"]), start_s=0.0, duration_s=1.0)] * 2
    assert "-flags2:a" not in build_live_audio_inputs(whole, first_input_index=0, ffprobe_exe=str(FFPROBE)).input_args
