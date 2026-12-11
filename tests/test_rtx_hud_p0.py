from types import SimpleNamespace
import ctypes
import json
import os
from pathlib import Path
from datetime import datetime, timedelta, timezone

import pytest
import numpy as np

from src.ffmpeg.nvidia_native_exporter import build_canonical_indicators, _resolve_native_font_family
from src.gui.preview_continuity import covered_preview_layout, preview_layout_snapshot
from src.indicators.contract import indicator_metric


def test_metric_aliases_preserve_keys_and_geometry():
    cfg = {"form": "gauge", "field": "enhanced_speed", "enabled": True, "source": "fit", "size": 16}
    layout = {"indicators": {"fit_enhanced_speed_text": cfg,
                              "speed_text_gpx": dict(cfg, source="gpx"),
                              "speed_text": dict(cfg, source="gpmf")}}
    descs = build_canonical_indicators(layout)
    assert {d.key.decode() for d in descs} == set(layout["indicators"])
    assert len({bytes(d.style) for d in descs}) == 1
    assert all(d.type == 5 for d in descs)
    assert {cfg["source"] for cfg in layout["indicators"].values()} == {"fit", "gpx", "gpmf"}


@pytest.mark.parametrize("key,field,kind", [("alt_text_gpx", "alt", 3),
    ("fit_enhanced_altitude_text", "enhanced_altitude", 3), ("dist_text", "distance", 2)])
def test_metric_aliases_are_not_dropped(key, field, kind):
    ds = build_canonical_indicators({"indicators": {key: {"field": field}}})
    assert len(ds) == 1 and ds[0].key.decode() == key and ds[0].type == kind


def test_empty_and_disabled_layouts_have_no_descriptors():
    assert build_canonical_indicators({"indicators": {}}) == []
    assert build_canonical_indicators({"indicators": {"speed_text": {"enabled": False}}}) == []


def test_preview_detects_in_place_edits_and_owns_snapshot():
    layout = {"indicators": {"speed_text": {"size": 15}}}
    snapshot, before = preview_layout_snapshot(layout)
    layout["indicators"]["speed_text"]["size"] = 20
    assert preview_layout_snapshot(layout)[1] != before
    assert snapshot["indicators"]["speed_text"]["size"] == 15


def test_continuity_keeps_existing_widgets_and_excludes_unprepared_channels():
    old = {"indicators": {"speed_text": {"source": "gpmf", "field": "speed"}}}
    current = {"indicators": {"speed_text": dict(old["indicators"]["speed_text"], size=20),
                              "fit_heart_rate_text": {"source": "fit", "field": "heart_rate"}}}
    assert list(covered_preview_layout(current, old)["indicators"]) == ["speed_text"]
    current["indicators"]["speed_text"]["source"] = "fit"
    assert covered_preview_layout(current, old)["indicators"] == {}


def test_first_native_preview_state_is_not_lost():
    from src.ffmpeg.nvidia_native_preview import NvidiaNativePreviewRenderer
    from src.ffmpeg.nvidia_config import ScHFrameState
    renderer = NvidiaNativePreviewRenderer.__new__(NvidiaNativePreviewRenderer)
    calls = []
    renderer._initialized = False
    renderer.handle = 1
    renderer.dll = SimpleNamespace(sc_h_nvenc_set_telemetry=lambda *args: calls.append(args),
                                   sc_h_nvenc_destroy=lambda *args: None)
    renderer.initialize = lambda: True
    renderer.layout = {"indicators": {}}
    renderer.provider = None
    renderer._metric_indicators = []
    renderer.set_telemetry_state(ScHFrameState(speed_kmh=23.5))
    assert len(calls) == 1 and calls[0][1][0].speed_kmh == 23.5
    renderer.handle = None


def test_native_font_uses_same_resolved_file_family(tmp_path):
    from PIL import ImageFont
    from src.gui.layout_manager import resolve_font_path
    font = tmp_path / "custom-font.ttf"
    font.write_bytes(Path(resolve_font_path("Courier New")).read_bytes())
    assert _resolve_native_font_family({"font": str(font)}, {}) == ImageFont.truetype(str(font), 10).getname()[0]
    assert _resolve_native_font_family({"font": ""}, {"global": {"font": "Arial"}}) == "Arial"


def test_source_metric_values_remain_independent():
    from src.indicators.frame_data import prepare_overlay_frame_data
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    series = lambda v: [(start, v), (start + timedelta(seconds=10), v + 10)]
    layout = {"indicators": {"speed_text": {"field": "speed", "source": "gpmf"},
                              "speed_text_gpx": {"field": "speed", "source": "gpx"},
                              "fit_enhanced_speed_text": {"field": "enhanced_speed", "source": "fit"}}}
    for second in (0, 5, 10):
        data = prepare_overlay_frame_data(layout=layout, target_dt=start + timedelta(seconds=second),
            start_dt_utc=start, tz_offset_hours=0, speed_samples=series(10), track_samples=[], alt_samples=[],
            gpx_speed_samples=series(30), fit_data={"speed": series(50), "enhanced_speed": series(50)},
            indicator_availability={k: True for k in layout["indicators"]})
        assert data["indicator_values"]["speed_text"] == pytest.approx(10 + second)
        assert data["indicator_values"]["speed_text_gpx"] == pytest.approx(30 + second)
        assert data["indicator_values"]["fit_enhanced_speed_text"] == pytest.approx(50 + second)


def test_prepared_source_channels_allow_new_consumer_without_rebuilding_frames():
    from src.indicators.prepared_metrics import prepare_metric_columns, bind_metric_values
    from src.ffmpeg.intel_native_exporter import is_hud_provider_compatible
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    times = [start + timedelta(seconds=s) for s in (0, 5, 10)]
    ctx = dict(speed_samples=[(times[0], 10), (times[-1], 20)],
               fit_data={"speed": [(times[0], 50), (times[-1], 60)]})
    columns = prepare_metric_columns(ctx, [SimpleNamespace(target_dt=t) for t in times])
    np.testing.assert_equal(columns["metric_gpmf_speed"], [10, 15, 20])
    np.testing.assert_equal(columns["metric_fit_speed"], [50, 55, 60])
    cache = SimpleNamespace(frames=3, has_channel=lambda name:name in columns,
                            get_scalar=lambda name,frame:float(columns[name][frame]))
    provider = SimpleNamespace(cache=cache, data_layout={"indicators": {}})
    layout = {"indicators": {"speed_text": {"source":"gpmf", "field":"speed"},
                              "fit_speed_text": {"source":"fit", "field":"speed"}}}
    assert is_hud_provider_compatible(provider,layout)
    data = bind_metric_values({"indicator_values":{}},layout,cache,1)
    assert data["indicator_values"] == {"speed_text":15, "fit_speed_text":55}


def test_frame_index_view_slices_metric_channels():
    from src.prepared_hud_frames import FrameIndexView
    values = np.array([10,20,30,40])
    cache = SimpleNamespace(fps=30, static=None, get_scalar=lambda channel,i:values[i],
                            get_vector=lambda channel:values)
    view = FrameIndexView(cache,np.array([1,3]))
    np.testing.assert_equal(view.get_vector("metric_gpmf_speed"),[20,40])
    assert view.get_scalar("metric_gpmf_speed",1) == 40


def test_missing_sample_overwrites_previous_native_value_with_nan():
    from src.ffmpeg.nvidia_metric_values import upload_metric_values
    captured = []
    dll = SimpleNamespace(sc_h_nvenc_metric_values_version=lambda:1,
        sc_h_nvenc_set_chart_samples=lambda handle,key,ptr,count: captured.append(float(ptr[0])) or 1)
    cache = SimpleNamespace(has_channel=lambda name:True, get_scalar=lambda name,index:None)
    provider = SimpleNamespace(cache=cache, frame=lambda index:{"indicator_values":{},
        "extra_indicators":{"speed_text":(99,"km/h","stale")}})
    desc = SimpleNamespace(key=b"speed_text")
    upload_metric_values(dll,1,{"indicators":{"speed_text":{"source":"gpmf","field":"speed"}}},provider,[desc],frame=0)
    assert len(captured) == 1 and np.isnan(captured[0])


def test_visual_templates_keep_source_and_field(tmp_path,monkeypatch):
    from tests.test_indicator_config_parity import DummyGUI
    from src import config_paths
    template=tmp_path/"def_layout.json"
    template.write_text(json.dumps({"indicators":{
        "speed_text":{"form":"gauge","size":17,"source":"fit","field":"enhanced_speed"},
        "alt_text":{"form":"bar","size":18,"source":"fit","field":"enhanced_altitude"},
        "fit_distance_text":{"form":"bar","size":19,"source":"fit","field":"distance"}}}))
    monkeypatch.setattr(config_paths,"default_layout_path",lambda base_dir:template)
    gui=DummyGUI()
    for key,size,form in [("speed_text",17,"gauge"),("alt_text",18,"bar"),("dist_text",19,"bar")]:
        gui._create_indicator(key)
        cfg=gui.layout["indicators"][key]
        assert cfg["source"] == "gpmf" and cfg["size"] == size and cfg["form"] == form
        assert cfg.get("field") not in ("enhanced_speed","enhanced_altitude")


def test_map_does_not_take_stale_fit_context():
    from tests.test_indicator_config_parity import DummyGUI
    gui=DummyGUI()
    gui.map_context=SimpleNamespace(gps_source="fit",provider="light_all")
    gui.telemetry.resolve_gps_track=lambda source:([],"gpmf")
    gui._create_indicator("track_map")
    cfg=gui.layout["indicators"]["track_map"]
    assert cfg["gps_source"] == cfg["source"] == "gpmf"


def test_project_font_fallback_matches_layout_and_native():
    from src.gui.qt._mixins.preset_mixin import PresetMixin
    restored=[]
    ctrl=SimpleNamespace(layout={"global":{}},signals=SimpleNamespace(
        sig_global_font_restored=SimpleNamespace(emit=lambda family:restored.append(family))))
    PresetMixin._apply_layout_font(ctrl)
    assert ctrl._global_font_family == "Arial" and restored == ["Arial"]
    assert _resolve_native_font_family({"font":""},ctrl.layout) == "Arial"


@pytest.mark.skipif(os.environ.get("SC_H_RTX_HARDWARE_TEST") != "1" and os.environ.get("TELEM_RTX_HARDWARE_TEST") != "1", reason="explicit NVIDIA hardware run")
def test_actual_native_empty_after_nonempty_is_transparent():
    import src.ffmpeg.nvidia_config as nc
    dll = nc.load_native_pipeline()
    handle = dll.sc_h_nvenc_create()
    try:
        cfg = nc.ScHNvencConfig(width=3840, height=2160, fps_num=30000, fps_den=1001, ring_size=4, bit_depth=10)
        assert dll.sc_h_nvenc_configure(handle, ctypes.byref(cfg))
        state = (nc.ScHFrameState * 1)(nc.ScHFrameState(speed_kmh=25))
        assert dll.sc_h_nvenc_set_telemetry(handle, state, 1)
        pixels = (ctypes.c_uint8 * (3840 * 2160 * 4))()
        w, h, pitch = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
        def render():
            assert dll.sc_h_nvenc_render_hud_frame_to_buffer(handle, 0, pixels, len(pixels),
                ctypes.byref(w), ctypes.byref(h), ctypes.byref(pitch))
            return np.ctypeslib.as_array(pixels)
        ds = build_canonical_indicators({"indicators": {"speed_text": {"size": 16}}})
        assert dll.sc_h_nvenc_set_indicators(handle, (nc.ScHIndicatorDesc * len(ds))(*ds), len(ds))
        assert np.any(render())
        assert dll.sc_h_nvenc_set_indicators(handle, None, 0)
        assert not np.any(render())
        assert not np.any(render())
    finally:
        dll.sc_h_nvenc_destroy(handle)
