"""P10.61F3B1: the CPU export of a recording whose sound ends early is a correct film.

The output check allowed 50 ms between the end of the sound and the end of the picture.  A correct film was reported
as failed when the sound of the recording itself was shorter than that.  Now exactly that much may be missing.
"""
import json
from types import SimpleNamespace

import pytest

from src.ffmpeg import live_av_mux, render_errors
from src.multifile import VideoClip, VideoTimeline

FPS = 30000 / 1001


@pytest.fixture
def check(tmp_path, monkeypatch):
    film = tmp_path / "film.mp4"
    film.write_bytes(b"x")

    def run(sound_s, picture_s=10.0, start_s=0.0, **kwargs):
        streams = [dict(codec_type="video", start_time="0", duration=str(picture_s)),
                   dict(codec_type="audio", start_time=str(start_s), duration=str(sound_s), sample_rate="48000")]
        reply = SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(dict(format=dict(duration=str(picture_s)), streams=streams)))
        monkeypatch.setattr(render_errors.subprocess, "run", lambda *a, **k: reply)
        return render_errors.validate_partial_output("ffprobe", film, 0, check_av_timing=True, **kwargs)[0]
    return run


@pytest.mark.parametrize("short_s", [0.053, 0.099, 0.4])
def test_only_the_sound_the_recording_does_not_have_may_be_missing(check, short_s):
    assert not check(10.0 - short_s)                                        # unexplained: still an error
    assert check(10.0 - short_s, source_audio_shortfall_s=short_s)
    assert not check(10.0 - short_s - 0.06, source_audio_shortfall_s=short_s)   # more is missing than that
    assert not check(10.06, source_audio_shortfall_s=short_s)               # sound behind the picture
    assert not check(10.0, start_s=0.06, source_audio_shortfall_s=short_s)  # late sound
    assert check(9.96) and check(10.04)                                     # limits without a shortfall are unchanged
    assert not check(9.94, source_audio_shortfall_s=-1.0)


def _timeline(*frames):
    return VideoTimeline.from_clips([VideoClip(path=f"{i}.mp4", duration_s=n / FPS, fps=FPS, frame_count=n) for i, n in enumerate(frames)])


def test_shortfall_is_measured_on_the_clip_with_the_last_exported_frame(monkeypatch):
    sound = {"0.mp4": 90 / FPS - 0.099, "1.mp4": 60 / FPS + 0.01, "2.mp4": 100 / FPS - 0.053, "3.mp4": None}
    monkeypatch.setattr(live_av_mux, "audio_stream_duration_s", lambda _exe, path: sound[str(path)])
    shortfall = lambda *a: pytest.approx(live_av_mux.source_audio_shortfall_s("ffprobe", *a), abs=1e-6)
    assert shortfall(_timeline(90)) == 0.099
    assert shortfall(_timeline(90, 60)) == 0.0                              # gaps inside the film are none of its business
    assert shortfall(_timeline(90, 60, 100)) == 0.053
    assert shortfall(_timeline(90, 60, 100, 10)) == 0.0                     # no sound track: nothing is excused
    assert shortfall(_timeline(90, 60, 100), 0, 90) == 0.099                # range ends with the first clip
    assert shortfall(_timeline(90, 60, 100), 0, 80) == 0.0
    assert shortfall(_timeline(90, 60, 100), 60, 30) == 0.099
    assert shortfall(None) == shortfall(_timeline()) == 0.0
