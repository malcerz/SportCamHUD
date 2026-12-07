"""Generic D3D11 P0: encoder selection and CPU-fallback contract (no GPU needed)."""
from types import SimpleNamespace

import pytest

from src.ffmpeg import generic_d3d11 as tg
from src.ffmpeg import generic_d3d11_exporter as gx


def _adapter(index=0, vendor_id=0x1002, software=0, planar=1):
    info = {"is_software": software, "d3d11_ok": 1, "p010_planar_views": planar, "nv12_planar_views": planar,
            "feature_level": 0xB100}
    return tg.AdapterCaps(index=index, name=f"GPU{index}", vendor_id=vendor_id,
                          vendor=tg.VENDOR_NAMES.get(vendor_id, "?"), device_id=1, luid=f"00000000:0000000{index}",
                          driver_version="1.0.0.0", feature_level="11_1", info=info)


def _probe_result(ok, encoder):
    return {"ok": ok, "encoder": encoder, "sps_profile_idc": 2 if ok else 0, "sps_bit_depth_luma": 10 if ok else 0,
            "hw_frames_input": 1, "open_ms": 1.0, "message": "OK" if ok else "refused"}


def test_vendor_encoder_only_unless_media_foundation_opt_in(monkeypatch):
    monkeypatch.delenv("TELEM_GENERIC_ENCODER", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_ALLOW_MF", raising=False)
    assert tg.candidate_encoders(_adapter(vendor_id=0x10DE)) == ["hevc_nvenc"]
    assert tg.candidate_encoders(_adapter(vendor_id=0x8086)) == ["hevc_qsv"]
    assert tg.candidate_encoders(_adapter(vendor_id=0x1002)) == ["hevc_amf", "amf_native"]
    assert tg.candidate_encoders(_adapter(vendor_id=0x1414)) == []
    monkeypatch.setenv("TELEM_GENERIC_ALLOW_MF", "1")
    assert tg.candidate_encoders(_adapter(vendor_id=0x1002)) == ["hevc_amf", "amf_native", "hevc_mf"]


def test_native_amf_is_automatic_after_libav_amf_and_can_be_forced(monkeypatch):
    monkeypatch.delenv("TELEM_GENERIC_ALLOW_MF", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_ENCODER", raising=False)
    assert tg.candidate_encoders(_adapter(vendor_id=0x1002)) == ["hevc_amf", "amf_native"]
    monkeypatch.setenv("TELEM_GENERIC_ENCODER", "amf_native")
    assert tg.candidate_encoders(_adapter(vendor_id=0x1002)) == ["amf_native"]


def test_forced_encoder_none_means_cpu(monkeypatch):
    monkeypatch.setenv("TELEM_GENERIC_ENCODER", "none")
    assert tg.candidate_encoders(_adapter()) == []


@pytest.mark.parametrize("passing", ["amf_native", "hevc_mf"])
def test_selection_uses_first_passing_probe(monkeypatch, passing):
    monkeypatch.delenv("TELEM_GENERIC_ENCODER", raising=False)
    monkeypatch.setenv("TELEM_GENERIC_ALLOW_MF", "1")
    monkeypatch.delenv("TELEM_GENERIC_ADAPTER", raising=False)
    monkeypatch.setattr(tg, "enumerate_adapters", lambda: [_adapter()])
    calls = []

    def probe(adapter, enc, w, h, main10, kbps):
        calls.append(enc)
        return _probe_result(enc == passing, enc)

    monkeypatch.setattr(tg, "probe_encoder_isolated", probe)
    sel = tg.resolve_generic_selection(3840, 2160, True, 40000)
    expected = ["hevc_amf", "amf_native"] + (["hevc_mf"] if passing == "hevc_mf" else [])
    assert calls == expected
    assert sel.encoder == passing and not sel.fallback_cpu


def test_no_passing_probe_falls_back_to_cpu(monkeypatch):
    monkeypatch.delenv("TELEM_GENERIC_ENCODER", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_ADAPTER", raising=False)
    monkeypatch.setattr(tg, "enumerate_adapters", lambda: [_adapter()])
    monkeypatch.setattr(tg, "probe_encoder_isolated", lambda *a: _probe_result(False, a[1]))
    sel = tg.resolve_generic_selection(3840, 2160, True, 40000)
    assert sel.fallback_cpu and sel.encoder is None


def test_hung_probe_child_is_killed_and_counts_as_failed(monkeypatch):
    import subprocess
    monkeypatch.delenv("TELEM_GENERIC_PROBE_INPROC", raising=False)

    def hang(cmd, **kw):
        assert kw["timeout"] == 3.0 and cmd[1:4] == ["-m", "src.ffmpeg.generic_d3d11", "probe"]
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(subprocess, "run", hang)
    res = tg.probe_encoder_isolated(_adapter(), "hevc_mf", 3840, 2160, True, 40000, timeout_s=3.0)
    assert res["ok"] is False and res["isolated"] and "timed out" in res["message"]


def test_override_pass_is_marked_diagnostic_only(monkeypatch):
    import src.ffmpeg.hdr_color as hdr
    color = SimpleNamespace(reason="ok", is_hlg=True, bit_depth=10, color_primaries="bt2020",
                            color_space="bt2020nc", color_range="pc", summary=lambda: "hlg")
    monkeypatch.setattr(hdr, "probe_video_color", lambda *a, **k: color)
    probe = dict(_probe_result(True, "hevc_amf"), amf_main10_gate_overridden=1)
    monkeypatch.setattr(tg, "resolve_generic_selection",
                        lambda *a: tg.GenericSelection(_adapter(), "hevc_amf", [probe], "probe passed", False))
    monkeypatch.delenv("TELEM_GENERIC_FORCE_CPU", raising=False)
    plan = gx.plan_generic_export("ffmpeg", ["a.mp4"], None, {}, 3840, 2160, 29.97, "40M", 180, 180)
    assert plan.diagnostic_only and plan.encoder == "hevc_amf"


def test_adapter_without_planar_views_falls_back(monkeypatch):
    monkeypatch.setattr(tg, "enumerate_adapters", lambda: [_adapter(planar=0)])
    sel = tg.resolve_generic_selection(1920, 1080, False, 20000)
    assert sel.fallback_cpu and "planar" in sel.reason


def test_adapter_selection_by_index_luid_vendor_and_warp():
    adapters = [_adapter(0, 0x8086), _adapter(1, 0x10DE), _adapter(2, 0x1414, software=1)]
    assert tg.select_adapter(adapters, "1").index == 1
    assert tg.select_adapter(adapters, "00000000:00000000").index == 0
    assert tg.select_adapter(adapters, "nvidia").index == 1
    assert tg.select_adapter(adapters, "warp").index == 2
    assert tg.select_adapter(adapters, "").index == 0  # first hardware adapter


def test_vbr_rule_matches_native_backends():
    assert gx.generic_vbr("40M") == (40000, 50000, 80000)
    with pytest.raises(gx.GenericFallback):
        gx.generic_vbr("fast please")


@pytest.mark.parametrize("paths,cuts,expected", [
    (["a.mp4"], [[2., 4.]], [("a.mp4", 0, 60, 0), ("a.mp4", 120, 180, 60)]),
    (["a.mp4", "b.mp4"], [], [("a.mp4", 0, 300, 0), ("b.mp4", 0, 300, 300)]),
    (["a.mp4", "b.mp4"], [[9., 11.]], [("a.mp4", 0, 270, 0), ("b.mp4", 30, 270, 270)]),
])
def test_plan_supports_abi_v2_cfr_multiclip_and_cuts(monkeypatch, paths, cuts, expected):
    from pathlib import Path
    from src.multifile import VideoClip, VideoTimeline
    import src.ffmpeg.hdr_color as hdr
    import src.ffmpeg.kept_segments as kept
    timeline = VideoTimeline([VideoClip(Path(p), duration_s=10., fps=30.) for p in paths])
    color = SimpleNamespace(reason="sdr", is_hlg=False, bit_depth=8, color_range="tv")
    monkeypatch.delenv("TELEM_GENERIC_FORCE_CPU", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_GPU_HUD", raising=False)
    monkeypatch.setattr(hdr, "probe_video_color", lambda *a: color)
    monkeypatch.setattr(tg, "loaded_generic_abi", lambda: 2)
    monkeypatch.setattr(tg, "resolve_generic_selection",
                        lambda *a: tg.GenericSelection(_adapter(), "amf_native", [], "probe passed", False))
    # Only the planner's read-only audio presence probe is mocked; cut/frame mapping is real.
    monkeypatch.setattr(kept.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(stdout='{"streams":[{"index":1}]}'))
    plan = gx.plan_generic_export("ffmpeg", paths, timeline, {"cut_regions": cuts},
                                  1920, 1080, 30., "40M", 0, 0)
    assert [(Path(s.path).name, s.first, s.frames, s.output_first) for s in plan.segments] == expected
    monkeypatch.setattr(tg, "loaded_generic_abi", lambda: 1)
    with pytest.raises(gx.GenericFallback, match="ABI 1"):
        gx.plan_generic_export("ffmpeg", paths, timeline, {"cut_regions": cuts},
                              1920, 1080, 30., "40M", 0, 0)


def test_hlg_source_requires_main10_probe(monkeypatch):
    import src.ffmpeg.hdr_color as hdr
    color = SimpleNamespace(reason="color_transfer=arib-std-b67", is_hlg=True, bit_depth=10,
                            color_primaries="bt2020", color_space="bt2020nc", color_range="pc",
                            summary=lambda: "hlg")
    monkeypatch.setattr(hdr, "probe_video_color", lambda *a, **k: color)
    seen = {}

    def fake_selection(w, h, main10, kbps):
        seen["main10"] = main10
        return tg.GenericSelection(_adapter(), None, [], "no hardware encoder passed the probe", True)

    monkeypatch.setattr(tg, "resolve_generic_selection", fake_selection)
    monkeypatch.delenv("TELEM_GENERIC_FORCE_CPU", raising=False)
    with pytest.raises(gx.GenericFallback, match="Main10"):
        gx.plan_generic_export("ffmpeg", ["a.mp4"], None, {}, 3840, 2160, 29.97, "40M", 180, 180)
    assert seen["main10"] is True


def test_generic_backend_is_never_automatic():
    from src.ffmpeg.backend_capabilities import get_available_backends, query_backend_capabilities, resolve_auto_backend
    caps = query_backend_capabilities()
    assert "generic" in get_available_backends(caps)
    assert resolve_auto_backend(caps) != "generic"


def test_diagnostic_hud_modes_default_full_and_reject_unknown(monkeypatch):
    monkeypatch.delenv("TELEM_GENERIC_HUD_MODE", raising=False)
    assert gx.generic_hud_mode() == "full"
    for mode in ("none", "static", "static_upload", "FULL"):
        monkeypatch.setenv("TELEM_GENERIC_HUD_MODE", mode)
        assert gx.generic_hud_mode() == mode.lower()
    monkeypatch.setenv("TELEM_GENERIC_HUD_MODE", "dirty")
    with pytest.raises(ValueError):
        gx.generic_hud_mode()


def test_pdh_sampler_aggregates_engine_types(monkeypatch):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import pdh_sampler

    s = pdh_sampler.PdhSampler.__new__(pdh_sampler.PdhSampler)
    s.counters = {"engine": 1, "dedicated": 2, "shared": 3}
    data = {1: [("pid_1_luid_0x0_phys_0_eng_0_engtype_3D", 40.0), ("pid_2_luid_0x0_phys_0_eng_0_engtype_3D", 5.0),
                ("pid_1_luid_0x0_phys_0_eng_4_engtype_Video Codec 0", 80.0)],
            2: [("a", 100.0)], 3: [("a", 7.0), ("b", 3.0)]}
    s._array = lambda h: data[h]
    monkeypatch.setattr(pdh_sampler.pdh, "PdhCollectQueryData", lambda q: 0)
    s.query = None
    r = s.sample()
    assert r["d3"] == 45.0 and r["codec"] == 80.0 and r["ded"] == 100.0 and r["sh"] == 10.0


def test_generic_hud_worker_policy_scales_with_cpu_ram_and_resolution():
    from src.ffmpeg.generic_hud_workers import choose_generic_hud_workers as pick
    gib = 2**30
    # measured machine: 8C/16T, 4K canvas, plenty of RAM -> 4
    assert pick(3840, 2160, cpu_logical=16, cpu_physical=8, available_ram_bytes=12 * gib).workers == 4
    # 1080p: the HUD is not the limit -> unchanged base
    assert pick(1920, 1080, cpu_logical=16, cpu_physical=8, available_ram_bytes=12 * gib).workers == 2
    # small CPUs never exceed the base / scale down
    assert pick(3840, 2160, cpu_logical=8, cpu_physical=4, available_ram_bytes=12 * gib).workers == 2
    assert pick(3840, 2160, cpu_logical=12, cpu_physical=6, available_ram_bytes=12 * gib).workers == 3
    # low RAM falls back, one worker at a time, down to the base; unknown RAM -> base
    assert pick(3840, 2160, cpu_logical=16, cpu_physical=8, available_ram_bytes=int(7.5 * gib)).workers == 3
    assert pick(3840, 2160, cpu_logical=16, cpu_physical=8, available_ram_bytes=4 * gib).workers == 2
    assert pick(3840, 2160, cpu_logical=16, cpu_physical=8, available_ram_bytes=None).workers == 2
    # the base is a floor even when RAM is short
    assert pick(3840, 2160, cpu_logical=32, cpu_physical=16, available_ram_bytes=1 * gib, base=3).workers == 3


def test_generic_hud_worker_policy_is_only_wired_for_generic_plans():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "src" / "ffmpeg" / "streaming.py").read_text(encoding="utf-8")
    assert "if generic_plan is not None and not _workers_explicit:" in src
    assert src.count("generic_hud_workers_for_this_machine") == 2  # import + call, nowhere else


def test_hud_profile_is_off_by_default_and_parses_ranges():
    from src.ffmpeg import hud_profile as hp
    assert hp.enabled() is False          # TELEM_GENERIC_HUD_PROFILE unset: the worker hook does nothing
    assert hp._parse_ranges("300-380, 800 ,x") == [(300, 380), (800, 800)]
    assert hp._memory()["private_mb"] > 0


def test_trackup_native_rotation_is_bit_identical_to_pillow(monkeypatch):
    """P2.E: the Generic-only native rotation must equal Pillow's BICUBIC viewport rotation byte for byte."""
    import random
    from pathlib import Path
    import numpy as np
    from PIL import Image
    import src.moving_map as mm
    dll = Path(mm.__file__).resolve().parent.parent / "runtime" / "generic" / "bin" / "telem_trackup_rotate.dll"
    if not dll.exists():
        import pytest
        pytest.skip("telem_trackup_rotate.dll not built")
    out = 96
    size = mm.track_up_working_size(out)
    rng = np.random.default_rng(2)
    arr = rng.integers(0, 256, (size, size, 4), dtype=np.uint8)
    arr[..., 3] = np.where(rng.random((size, size)) < 0.3, rng.integers(0, 256, (size, size)), 255)
    img = Image.fromarray(arr, "RGBA")
    random.seed(5)
    angles = [random.uniform(0, 360) for _ in range(40)] + [0.0001, 359.9999, 179.9999, 180.0001, -33.3, 720.25, 90.0, 180.0]
    monkeypatch.setattr(mm, "_FAST_ROTATE", False)
    reference = [mm._rotate_track_up_viewport(img, a, out).tobytes() for a in angles]
    monkeypatch.setenv("TELEM_HUD_TRACKUP_FAST", "1")
    monkeypatch.setattr(mm, "_FAST_ROTATE", None)
    assert mm._fast_rotate_function()
    assert [mm._rotate_track_up_viewport(img, a, out).tobytes() for a in angles] == reference


def test_trackup_native_rotation_is_only_enabled_for_generic_exports():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "src" / "ffmpeg" / "streaming.py").read_text(encoding="utf-8")
    assert 'if generic_plan is not None and sc_h_env("GENERIC_TRACKUP_FAST", "1") != "0":' in src
    assert 'sc_h_env_set("HUD_TRACKUP_FAST", "1", propagate_crt=False)' in src
    assert src.count("SC_H_HUD_TRACKUP_FAST") == 3
    assert src.count("TELEM_HUD_TRACKUP_FAST") == 3


def test_trackup_native_rotation_falls_back_to_pillow_when_dll_cannot_load(monkeypatch):
    import ctypes
    import numpy as np
    from PIL import Image
    import src.moving_map as mm
    out = 64
    size = mm.track_up_working_size(out)
    img = Image.fromarray(np.random.default_rng(9).integers(0, 256, (size, size, 4), dtype=np.uint8), "RGBA")
    monkeypatch.setattr(mm, "_FAST_ROTATE", False)
    reference = mm._rotate_track_up_viewport(img, 33.3, out).tobytes()
    monkeypatch.setenv("TELEM_HUD_TRACKUP_FAST", "1")
    monkeypatch.setattr(mm, "_FAST_ROTATE", None)
    monkeypatch.setattr(ctypes, "CDLL", lambda *a, **k: (_ for _ in ()).throw(OSError("missing")))
    assert mm._fast_rotate_function() is False
    assert mm._rotate_track_up_viewport(img, 33.3, out).tobytes() == reference


def _mux_plan(rotation):
    from src.ffmpeg.generic_d3d11_exporter import GenericPlan
    return GenericPlan(input_path="x.mp4", adapter_index=0, adapter_name="a", encoder="amf_native", main10=True,
                       full_range=True, out_w=3840, out_h=2160, fps_num=30000, fps_den=1001, target_kbps=40000,
                       max_kbps=50000, buffer_kbits=80000, rotation=rotation)


def test_last_frame_duration_keeps_final_frame_when_audio_ends_inside_it():
    """P2.G: -shortest dropped the last video frame of a full-length export (audio 26 ms shorter than the video)."""
    from src.ffmpeg.generic_d3d11_exporter import _last_frame_ts_args
    plan = _mux_plan(180)
    ts = ["-bsf:v", "setts=ts=N*1001/30000/TB:duration=1001/30000/TB"]
    out = _last_frame_ts_args(ts, plan, 39769, 1326.933333)
    assert out[0] == "-bsf:v" and "if(eq(N\\,39768)" in out[1] and out[1].startswith("setts=ts=N*1001/30000/TB:")
    assert _last_frame_ts_args(ts, plan, 39769, 1330.0) == ts       # audio at least as long as the video
    assert _last_frame_ts_args(ts, plan, 39769, None) == ts         # no audio probe: unchanged
    assert _last_frame_ts_args(ts, plan, 0, 1326.9) == ts
    assert _last_frame_ts_args([], plan, 39769, 1326.933333) == []  # no timestamp args: unchanged


def test_generic_rotation_contract_0_and_180_only(monkeypatch):
    """0 and 180 pass the rotation gate; 90/270 (or a conflicting user rotation) fall back instead of mis-rotating."""
    monkeypatch.delenv("TELEM_GENERIC_FORCE_CPU", raising=False)
    for container, user in ((90, 0), (270, 0), (180, 90), (0, 180)):
        with pytest.raises(gx.GenericFallback, match="rotation"):
            gx.plan_generic_export("ffmpeg", ["a.mp4"], None, {}, 3840, 2160, 29.97, "40M", container, user)
    # 0/180 get past the rotation gate (a later probe failure is a different fallback reason)
    import src.ffmpeg.hdr_color as hdr
    color = SimpleNamespace(reason="sdr", is_hlg=False, bit_depth=8, color_primaries="bt709", color_space="bt709",
                            color_range="tv", summary=lambda: "sdr")
    monkeypatch.setattr(hdr, "probe_video_color", lambda *a, **k: color)
    monkeypatch.setattr(tg, "resolve_generic_selection",
                        lambda *a, **k: (_ for _ in ()).throw(gx.GenericFallback("stop after the rotation gate")))
    for container, user in ((0, 0), (180, 0), (180, 180)):
        with pytest.raises(gx.GenericFallback, match="stop after the rotation gate"):
            gx.plan_generic_export("ffmpeg", ["a.mp4"], None, {}, 3840, 2160, 29.97, "40M", container, user)


@pytest.mark.parametrize('flag', [None, '0', 'false', ''])
def test_mf_never_probed_without_opt_in(monkeypatch, flag):
    monkeypatch.delenv('TELEM_GENERIC_ENCODER', raising=False)
    monkeypatch.delenv('TELEM_GENERIC_ADAPTER', raising=False)
    if flag is None:
        monkeypatch.delenv('TELEM_GENERIC_ALLOW_MF', raising=False)
    else:
        monkeypatch.setenv('TELEM_GENERIC_ALLOW_MF', flag)
    monkeypatch.setattr(tg, 'enumerate_adapters', lambda: [_adapter()])
    calls = []
    def probe(adapter, encoder, *args):
        calls.append(encoder)
        return _probe_result(encoder == 'hevc_mf', encoder)
    monkeypatch.setattr(tg, 'probe_encoder_isolated', probe)
    result = tg.resolve_generic_selection(3840, 2160, True, 40000)
    assert calls == ['hevc_amf', 'amf_native']
    assert result.fallback_cpu and result.encoder is None


@pytest.mark.parametrize('forced', ['amf_native', 'hevc_amf', 'hevc_mf', 'not_an_encoder'])
@pytest.mark.parametrize('passes', [True, False])
def test_forced_encoder_is_the_only_probe_no_hidden_substitution(monkeypatch, forced, passes):
    monkeypatch.setenv('TELEM_GENERIC_ENCODER', forced)
    monkeypatch.setenv('TELEM_GENERIC_ALLOW_MF', '1')
    monkeypatch.delenv('TELEM_GENERIC_ADAPTER', raising=False)
    monkeypatch.setattr(tg, 'enumerate_adapters', lambda: [_adapter()])
    calls = []
    def probe(adapter, encoder, *args):
        calls.append(encoder)
        return _probe_result(passes and forced != 'not_an_encoder', encoder)
    monkeypatch.setattr(tg, 'probe_encoder_isolated', probe)
    result = tg.resolve_generic_selection(3840, 2160, True, 40000)
    expected_pass = passes and forced != 'not_an_encoder'
    assert calls == [forced]
    assert result.encoder == (forced if expected_pass else None)
    assert result.fallback_cpu is not expected_pass


def test_first_vendor_encoder_success_does_not_probe_later_candidates(monkeypatch):
    monkeypatch.delenv('TELEM_GENERIC_ENCODER', raising=False)
    monkeypatch.delenv('TELEM_GENERIC_ADAPTER', raising=False)
    monkeypatch.setenv('TELEM_GENERIC_ALLOW_MF', '1')
    monkeypatch.setattr(tg, 'enumerate_adapters', lambda: [_adapter()])
    calls = []
    def probe(adapter, encoder, *args):
        calls.append(encoder)
        return _probe_result(True, encoder)
    monkeypatch.setattr(tg, 'probe_encoder_isolated', probe)
    result = tg.resolve_generic_selection(3840, 2160, True, 40000)
    assert calls == ['hevc_amf']
    assert result.encoder == 'hevc_amf' and not result.fallback_cpu


@pytest.mark.parametrize('paths,cuts', [(['a.mp4', 'b.mp4'], []), (['a.mp4'], [[1., 2.]])])
def test_native_segments_require_real_project_timeline(paths, cuts):
    with pytest.raises(gx.GenericFallback, match='VideoTimeline'):
        gx.plan_generic_export('ffmpeg', paths, None, {'cut_regions': cuts},
                               1920, 1080, 30., '40M', 0, 0)


@pytest.mark.parametrize('fps', [25., 60.])
def test_native_segments_refuse_mismatched_source_cfr(monkeypatch, fps):
    from pathlib import Path
    from src.multifile import VideoClip, VideoTimeline
    import src.ffmpeg.kept_segments as kept
    timeline = VideoTimeline([VideoClip(Path('a.mp4'), duration_s=10., fps=fps)])
    monkeypatch.delenv('TELEM_GENERIC_FORCE_CPU', raising=False)
    monkeypatch.setattr(kept.subprocess, 'run', lambda *a, **k: SimpleNamespace(stdout='{"streams":[]}'))
    with pytest.raises(gx.GenericFallback, match='matching CFR'):
        gx.plan_generic_export('ffmpeg', ['a.mp4'], timeline, {'cut_regions': [[2., 3.]]},
                               1920, 1080, 30., '40M', 0, 0)


def test_historical_abi_v1_still_supports_single_clip_without_cuts(monkeypatch):
    from pathlib import Path
    from src.multifile import VideoClip, VideoTimeline
    import src.ffmpeg.hdr_color as hdr
    timeline = VideoTimeline([VideoClip(Path('a.mp4'), duration_s=10., fps=30.)])
    monkeypatch.delenv('TELEM_GENERIC_FORCE_CPU', raising=False)
    monkeypatch.delenv('TELEM_GENERIC_GPU_HUD', raising=False)
    monkeypatch.setattr(tg, 'loaded_generic_abi', lambda: 1)
    monkeypatch.setattr(hdr, 'probe_video_color', lambda *a: SimpleNamespace(
        reason='sdr', is_hlg=False, bit_depth=8, color_range='tv'))
    monkeypatch.setattr(tg, 'resolve_generic_selection', lambda *a: tg.GenericSelection(
        _adapter(), 'amf_native', [], 'probe passed', False))
    plan = gx.plan_generic_export('ffmpeg', ['a.mp4'], timeline, {}, 1920, 1080, 30., '40M', 0, 0)
    assert not plan.segments and plan.encoder == 'amf_native'
