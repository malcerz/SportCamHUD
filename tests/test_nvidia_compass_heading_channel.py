"""NVIDIA Native: the compass reads its own prepared course, never the Track-Up map course.

TelemFrameState (656 B) keeps map_heading_deg/has_map_heading for the map only. The compass course
travels through the keyed sample channel ``compass#heading`` (metric_values_version >= 2); NaN means
"no compass course" and is drawn as "--°" by the DLL.
"""
import ctypes
from types import SimpleNamespace

import numpy as np


def _capture_dll(version=2):
    uploads = {}

    def set_samples(handle, key, ptr, count):
        uploads[key] = [float(ptr[i]) for i in range(count)]
        return 1

    return SimpleNamespace(telem_nvenc_metric_values_version=lambda: version,
                           telem_nvenc_set_chart_samples=set_samples), uploads


def _provider(frames):
    vec = {"heading_compass": np.array([f["heading_compass"] if f["heading_compass"] is not None else np.nan
                                        for f in frames], dtype=np.float64),
           "map_heading": np.array([f["map_heading"] for f in frames], dtype=np.float64)}
    cache = SimpleNamespace(get_vector=lambda name: vec.get(name), has_channel=lambda name: False)
    return SimpleNamespace(cache=cache, frame=lambda i: frames[i])


FRAMES = [  # GX010422 reference values (frames 899 and 13187)
    {"heading_compass": 35.209598541259766, "map_heading": 49.05086551116354},
    {"heading_compass": None, "map_heading": 159.28425026527898},
]
LAYOUT = {"indicators": {"compass": {"enabled": True, "source": "gpmf"},
                         "track_map": {"enabled": True, "source": "gpmf"}}}
DESC = [SimpleNamespace(key=b"compass")]


def test_preview_frame_upload_uses_compass_course_not_map_course():
    from src.ffmpeg.nvidia_metric_values import upload_metric_values
    dll, uploads = _capture_dll()
    upload_metric_values(dll, 1, LAYOUT, _provider(FRAMES), DESC, frame=0)
    assert uploads[b"compass#heading"] == [np.float32(35.209598541259766)]


def test_missing_compass_course_is_nan_not_map_course_or_zero():
    from src.ffmpeg.nvidia_metric_values import upload_metric_values
    dll, uploads = _capture_dll()
    upload_metric_values(dll, 1, LAYOUT, _provider(FRAMES), DESC, frame=1)
    assert len(uploads[b"compass#heading"]) == 1 and np.isnan(uploads[b"compass#heading"][0])


def test_export_vector_upload_keeps_gaps_and_independent_values():
    from src.ffmpeg.nvidia_metric_values import upload_metric_values
    dll, uploads = _capture_dll()
    upload_metric_values(dll, 1, LAYOUT, _provider(FRAMES), DESC)
    sent = uploads[b"compass#heading"]
    assert sent[0] == np.float32(35.209598541259766) and np.isnan(sent[1])


def test_map_state_keeps_track_up_heading_when_compass_is_also_enabled():
    """With a map consumer the ABI heading field carries only the map course."""
    from src.prepared_native_hud import prepare_native_states
    import datetime as dt
    from pathlib import Path
    import tempfile
    base = dt.datetime(2026, 11, 3, 14, 43, 33)
    frames = [dict(f, target_dt=base, date_text="", time_text="") for f in FRAMES]
    tmp = Path(tempfile.mkdtemp())
    provider = SimpleNamespace(
        frames=len(frames), fps=29.97, data_layout=LAYOUT, frame=lambda i: frames[i],
        cache=SimpleNamespace(static=SimpleNamespace(gps_track=[(base, 54.3, 18.6)])),
        prepare_snapshot=lambda: str(tmp / "snap.bin"))
    prepare_native_states(provider)
    from src.ffmpeg.nvidia_config import TelemFrameState
    assert ctypes.sizeof(TelemFrameState) == 656
    raw = Path(provider.native_states_path).read_bytes()
    states = (TelemFrameState * 2).from_buffer_copy(raw)
    assert abs(states[0].map_heading_deg - 49.05086551116354) < 1e-4 and states[0].has_map_heading == 1
    assert abs(states[1].map_heading_deg - 159.28425026527898) < 1e-4 and states[1].has_map_heading == 1


def _states_provider(frame):
    import datetime as dt
    from pathlib import Path
    import tempfile
    base = dt.datetime(2026, 11, 3, 14, 43, 33)
    frames = [dict(f, target_dt=base, date_text="", time_text="") for f in FRAMES]
    tmp = Path(tempfile.mkdtemp())
    return frames, SimpleNamespace(
        frames=len(frames), fps=29.97, data_layout=LAYOUT, frame=frame(frames),
        cache=SimpleNamespace(static=SimpleNamespace(gps_track=[(base, 54.3, 18.6)])),
        prepare_snapshot=lambda: str(tmp / "snap.bin"))


def test_frame_type_error_is_not_hidden_by_the_one_argument_fallback():
    """A TypeError raised inside provider.frame(i, channels) is a preparation error, not a signature probe."""
    import pytest
    from src.prepared_native_hud import prepare_native_states
    calls = []

    def factory(frames):
        def frame(index, channels=None):
            calls.append((index, channels is not None))
            raise TypeError("broken frame preparation")
        return frame

    _, provider = _states_provider(factory)
    with pytest.raises(TypeError, match="broken frame preparation"):
        prepare_native_states(provider)
    assert calls == [(0, True)]  # no silent retry as frame(i)


def test_frame_signature_is_resolved_once_for_old_and_new_providers(monkeypatch):
    import inspect
    import unittest.mock as mock
    import src.prepared_native_hud as pnh
    probes = []
    real = inspect.signature
    monkeypatch.setattr(pnh.inspect, "signature", lambda f: (probes.append(f), real(f))[1])

    seen = []
    _, old = _states_provider(lambda frames: (lambda i: frames[i]))
    pnh.prepare_native_states(old)                      # legacy mock: frame(index)
    _, new = _states_provider(lambda frames: (lambda i, channels=None: (seen.append(channels), frames[i])[1]))
    pnh.prepare_native_states(new)                      # current provider: frame(index, channels)
    assert len(probes) == 2 and seen == [[], []]        # one probe per call, channels passed every frame

    frames, magic = _states_provider(lambda frames: mock.Mock(side_effect=lambda i, *a: frames[i]))
    pnh.prepare_native_states(magic)                    # Mock/(*args) doubles stay compatible
    assert magic.frame.call_count == len(frames)
    assert not pnh._frame_accepts_channels(len)         # uninspectable/1-arg builtin -> frame(index)
