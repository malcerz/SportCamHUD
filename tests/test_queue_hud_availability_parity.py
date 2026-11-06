"""Direct GUI export and queued export must hand the same indicators to the NVIDIA renderer.

The queue job snapshot drops the runtime ``_indicator_availability`` key, so the export resolves
availability itself (``resolve_export_indicator_availability``) with the same function and data the
GUI uses for its flags. Real-export parity (bit-identical MP4s, A-F) is in
Raporty/RAPORT_QUEUE_HUD_AVAILABILITY_PARITY.md; these tests pin the rule and the wiring.
"""
from __future__ import annotations

import copy
import json
import re
import types
from pathlib import Path

from src.ffmpeg.nvidia_native_exporter import build_canonical_indicators, build_map_indicator_desc
from src.indicators.availability import compute_indicator_availability, resolve_export_indicator_availability

ROOT = Path(__file__).resolve().parents[1]


def _project_telemetry(with_fit: bool):
    """Minimal telemetry object as the GUI holds it: GPMF speed/track, optional FIT columns."""
    track = [(float(i), 54.36 + i * 1e-5, 18.6 + i * 1e-5) for i in range(50)]
    fit = {"heart_rate": [100.0] * 50, "cadence": [80.0] * 50, "distance": [float(i) for i in range(50)]} if with_fit else None
    return types.SimpleNamespace(speed_samples=[(float(i), 20.0) for i in range(50)], gps_track=track, track_samples=track,
                                 fit_data=fit, video_duration_s=50.0)


def _layout():
    return {"global": {"font": "Arial"}, "indicators": {
        "speed_text": {"form": "gauge", "enabled": True, "source": "gpmf", "x": 50, "y": 90, "size": 15},
        "fit_heart_rate_text": {"form": "text", "enabled": True, "source": "fit", "x": 10, "y": 10, "size": 3},
        "fit_cadence_text": {"form": "text", "enabled": True, "source": "fit", "x": 10, "y": 20, "size": 3},
        "iso_text": {"form": "text", "enabled": False, "x": 10, "y": 30, "size": 3},
    }}


def _gui_layout(layout, telemetry):
    """What AppController does for the direct export (controller.py: _indicator_availability)."""
    gui = copy.deepcopy(layout)
    gui["_indicator_availability"] = {k: v[0] for k, v in compute_indicator_availability(gui, telemetry=telemetry).items()}
    return gui


def _queue_layout(gui_layout):
    """The queue snapshot drops runtime keys (project_mixin._working_layout_copy)."""
    snap = copy.deepcopy(gui_layout)
    snap.pop("_indicator_availability", None)
    return snap


def _keys(layout, telemetry=None, provider=None):
    flags, source = resolve_export_indicator_availability(layout, telemetry=telemetry, provider=provider)
    if flags is not None and "_indicator_availability" not in layout:
        layout = dict(layout, _indicator_availability=flags)
    descs = build_canonical_indicators(layout)
    m = build_map_indicator_desc(layout)
    if m:
        descs.append(m)
    return [bytes(d.key).split(b"\0", 1)[0].decode() for d in descs], source


def test_queue_and_direct_submit_identical_sets_without_fit():
    tel = _project_telemetry(with_fit=False)
    gui = _gui_layout(_layout(), tel)
    direct, src_d = _keys(gui, telemetry=tel)
    queued, src_q = _keys(_queue_layout(gui), telemetry=tel)
    assert (src_d, src_q) == ("gui", "export_check")
    assert direct == queued == ["speed_text"]        # FIT-only widgets (Case A) hidden in both paths


def test_queue_and_direct_submit_identical_sets_with_fit():
    tel = _project_telemetry(with_fit=True)
    gui = _gui_layout(_layout(), tel)
    assert _keys(gui, telemetry=tel)[0] == _keys(_queue_layout(gui), telemetry=tel)[0] == \
        ["speed_text", "fit_heart_rate_text", "fit_cadence_text"]


def test_previous_queue_behaviour_submitted_unavailable_indicators():
    """Regression guard: without resolved flags every enabled key reached the DLL (the bug)."""
    snap = _queue_layout(_gui_layout(_layout(), _project_telemetry(with_fit=False)))
    keys = [bytes(d.key).split(b"\0", 1)[0].decode() for d in build_canonical_indicators(snap)]
    assert keys == ["speed_text", "fit_heart_rate_text", "fit_cadence_text"]


def test_resolution_order_gui_then_export_check_then_prepared_model():
    lay = _layout()
    gui = dict(lay, _indicator_availability={"speed_text": False})
    assert resolve_export_indicator_availability(gui, telemetry=object()) == ({"speed_text": False}, "gui")
    provider = types.SimpleNamespace(cache=types.SimpleNamespace(static=types.SimpleNamespace(
        indicator_availability={"speed_text": True, "fit_heart_rate_text": False})))
    flags, src = resolve_export_indicator_availability(lay, telemetry=None, provider=provider)
    assert src == "prepared_model" and flags["fit_heart_rate_text"] is False
    assert resolve_export_indicator_availability(lay) == (None, "none")
    flags, src = resolve_export_indicator_availability(lay, telemetry=_project_telemetry(False), provider=provider)
    assert src == "export_check" and flags["fit_cadence_text"] is False


def test_empty_hud_submits_nothing_in_both_paths():
    tel = _project_telemetry(with_fit=True)
    empty = _layout()
    for c in empty["indicators"].values():
        c["enabled"] = False
    gui = _gui_layout(empty, tel)
    assert _keys(gui, telemetry=tel)[0] == _keys(_queue_layout(gui), telemetry=tel)[0] == []


def test_exporter_resolves_before_building_and_submitted_is_the_dll_list():
    src = (ROOT / "src/ffmpeg/nvidia_native_exporter.py").read_text(encoding="utf-8")
    i_resolve = src.index("resolve_export_indicator_availability(layout, telemetry=telemetry, provider=provider)")
    i_build = src.index("indicators_list = build_canonical_indicators(layout, auto_ranges)")
    i_map = src.index("map_desc = build_map_indicator_desc(layout)")
    i_set = src.index("dll.telem_nvenc_set_indicators(handle, c_inds, len(indicators_list))")
    i_sub = src.index("_hud_submitted = [bytes(d.key)")
    assert i_resolve < i_build < i_map < i_set < i_sub
    # SUBMITTED keys are read from the very list whose array is handed to telem_nvenc_set_indicators
    assert re.search(r"c_inds = \(TelemIndicatorDesc \* len\(indicators_list\)\)\(\*indicators_list\)", src)
    assert "for d in indicators_list]" in src[i_sub:i_sub + 200]
