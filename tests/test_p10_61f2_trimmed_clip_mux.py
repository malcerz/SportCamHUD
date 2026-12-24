"""P10.61F2: sound and joined clips stay on the picture of a losslessly trimmed MP4.

Real FFmpeg, no GPU."""
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ffmpeg.kept_segments import segment_inputs
from src.ffmpeg.live_av_mux import AudioSegment, build_live_audio_inputs
from src.ffmpeg.streaming import concat_list_text, concat_start_args, cut_select_regions
from src.mp4_edit_list import hides_lead_frames, video_edit_frames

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


def test_cut_limits_on_a_frame_keep_the_planned_frames():
    cuts = [(90 / FPS, 150 / FPS), (255 / FPS, 300 / FPS)]
    limits = cut_select_regions(cuts, FPS)
    kept = [n for n in range(466) if not any(a <= n / FPS <= b for a, b in limits)]       # FFmpeg between()
    assert kept == [n for n in range(466) if not (90 <= n < 150 or 255 <= n < 300)]
    assert cut_select_regions([], FPS) == [] and cut_select_regions(None, FPS) is None


def test_joined_clips_carry_their_picture_length(tmp_path):
    first, second = tmp_path / "it's.mp4", tmp_path / "b.mp4"
    timeline = SimpleNamespace(clips=[SimpleNamespace(path=first, source_duration_s=3.7037, duration_s=1.0),
                                      SimpleNamespace(path=second, source_duration_s=0.0, duration_s=6.006)])
    text = concat_list_text([first, second], timeline).splitlines()
    assert text[1::2] == ["duration 3.703700", "duration 6.006000"]
    assert text[0].endswith("it'\\''s.mp4'")
    assert "duration" not in concat_list_text([first, second], None)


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


@real_ffmpeg
def test_joined_clips_leave_no_gap_when_another_track_is_longer(clips, tmp_path):
    overhang = tmp_path / "overhang.mp4"                            # e.g. the time code track of a trimmed GoPro file
    _run("-i", clips[0], "-f", "lavfi", "-t", 5, "-i", "sine=r=48000", "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", overhang)
    order = [overhang, clips[1], clips[0]]
    shown = [120, video_edit_frames(clips[1])[1], 120]
    timeline = SimpleNamespace(clips=[SimpleNamespace(path=p, source_duration_s=n / FPS, duration_s=n / FPS)
                                      for p, n in zip(order, shown)])
    listing = tmp_path / "clips.txt"

    def times(text, options=()):
        listing.write_text(text, encoding="utf-8")
        done = subprocess.run([str(FFMPEG), "-v", "info", *options, "-f", "concat", "-safe", "0", "-i", str(listing), "-vf",
                               "showinfo", "-fps_mode", "passthrough", "-f", "null", "-"], capture_output=True, text=True)
        return [float(line.split("pts_time:")[1].split()[0]) for line in done.stderr.splitlines() if "pts_time:" in line]
    exact = times(concat_list_text(order, timeline))
    assert len(exact) == sum(shown)
    assert max(b - a for a, b in zip(exact, exact[1:])) == pytest.approx(1 / FPS, abs=0.001)
    loose = times(concat_list_text(order, None))
    assert max(b - a for a, b in zip(loose, loose[1:])) > 0.5       # what the list did without lengths

    # Hidden sound in front of the first clip must not delay the picture against the HUD.
    text = concat_list_text(order[1:], timeline)
    assert times(text)[0] > 0.9
    start = concat_start_args(listing, str(FFMPEG))
    assert times(text, start)[0] == pytest.approx(0.0, abs=0.0001)
    listing.write_text(concat_list_text([tmp_path / "missing.mp4"]), encoding="utf-8")
    assert concat_start_args(listing, str(FFMPEG)) == []
