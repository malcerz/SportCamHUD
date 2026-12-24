"""P10.61F1: frames hidden by an MP4 edit list (lossless trims) are neither planned nor exported.

Real FFmpeg, no GPU."""
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ffmpeg.amd_native_exporter import _decoder_start_s
from src.mp4_edit_list import video_edit_frames
from src.multifile import build_timeline_from_paths, probe_video_info

FFMPEG = Path(__file__).resolve().parents[1] / "runtime/common/ffmpeg/ffmpeg.exe"
FFPROBE = FFMPEG.with_name("ffprobe.exe")
pytestmark = pytest.mark.skipif(not (FFMPEG.is_file() and FFPROBE.is_file()), reason="bundled FFmpeg not available")
FPS = 30000 / 1001


def _run(*args):
    done = subprocess.run([str(FFMPEG), "-y", "-v", "error", *map(str, args)], capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors="replace")


def _decoded(path):
    probe = subprocess.run([str(FFPROBE), "-v", "error", "-select_streams", "v", "-count_frames", "-show_entries",
                            "stream=nb_read_frames", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return int(probe.stdout.strip().strip(","))


def _source(path, bframes):
    _run("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30000/1001", "-frames:v", 120, "-c:v", "libx264", "-preset", "ultrafast",
         "-pix_fmt", "yuv420p", "-g", 30, "-keyint_min", 30, "-sc_threshold", 0, "-bf", bframes, path)
    return path


@pytest.fixture
def trimmed(tmp_path):
    """Stream copy from the middle of a GOP: 30 frames are kept in the file but hidden."""
    source = _source(tmp_path / "source.mp4", 0)
    _run("-ss", f"{59.5 / FPS:.6f}", "-i", source, "-c", "copy", tmp_path / "trimmed.mp4")
    return tmp_path / "trimmed.mp4"


@pytest.mark.parametrize("bframes", [0, 2])
def test_untrimmed_file_keeps_its_frame_count(tmp_path, bframes):
    source = _source(tmp_path / "source.mp4", bframes)
    assert video_edit_frames(source) in (None, (0, 120))
    info = probe_video_info(str(FFPROBE), source)
    assert (info["frame_count"], info["hidden_lead_frames"]) == (120, 0)


def test_trimmed_file_is_planned_with_the_frames_a_decoder_presents(trimmed):
    shown = _decoded(trimmed)
    raw = subprocess.run([str(FFPROBE), "-v", "error", "-select_streams", "v", "-show_entries", "stream=nb_frames", "-of",
                          "csv=p=0", str(trimmed)], capture_output=True, text=True)
    stored = int(raw.stdout.strip().strip(","))
    assert shown < stored                                            # precondition: the file hides frames
    assert video_edit_frames(trimmed) == (stored - shown, shown)
    info = probe_video_info(str(FFPROBE), trimmed)
    assert (info["frame_count"], info["hidden_lead_frames"]) == (shown, stored - shown)
    assert info["duration_s"] == pytest.approx(shown / FPS)


def test_amd_decoder_starts_behind_the_hidden_frames(trimmed):
    timeline = build_timeline_from_paths([trimmed], str(FFMPEG), str(FFPROBE), absolute_start_fn=lambda _p: None)
    clip = timeline.clips[0]
    assert clip.hidden_lead_frames > 0
    assert _decoder_start_s(clip) == pytest.approx(clip.hidden_lead_frames / clip.fps)
    cut = timeline.subset_excluding([(0.0, 10 / clip.fps)]).clips[0]
    assert _decoder_start_s(cut) * clip.fps == pytest.approx(clip.hidden_lead_frames + 10)
    assert _decoder_start_s(SimpleNamespace(local_start_s=1.5)) == 1.5


def test_unreadable_or_foreign_files_keep_the_container_count(tmp_path):
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"\0\0\0\x10ftypisom\0\0\0\0")
    assert video_edit_frames(broken) is None
    assert video_edit_frames(tmp_path / "missing.mp4") is None
