"""P10.53E: Generic D3D11 10-bit SDR — bit depth decoupled from HLG.

Covers export planning (source classification -> main10 / colour signal), the encoder/MP4 colour tags,
the ScHGenericPipelineConfig/ScHGenericPipelineStats ABI (color_signal occupies the former reserved[0], sizes unchanged),
capability detection of the loaded DLL and safe behaviour with an older DLL (no sc_h_generic_get_color_caps).
No GPU work: the real-DLL checks stop at argument validation before any device is created.
"""
from __future__ import annotations

import ctypes
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ffmpeg import generic_d3d11 as tg
from src.ffmpeg import generic_d3d11_exporter as gx
from src.ffmpeg.hdr_color import classify_stream

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "src" / "native" / "generic" / "d3d11_generic" / "sc_h_d3d11_generic.h"
ALL_CAPS = (tg.COLOR_CAP_SDR8_BT709 | tg.COLOR_CAP_HLG10_BT2020 | tg.COLOR_CAP_SDR10_BT709
            | tg.COLOR_CAP_SIGNAL_FIELD)


def _stream(pix_fmt="yuv420p10le", prim="bt709", trc="bt709", space="bt709", rng="tv", profile="Main 10"):
    return {"codec_name": "hevc", "profile": profile, "pix_fmt": pix_fmt, "width": 3840, "height": 2160,
            "avg_frame_rate": "30000/1001", "color_primaries": prim, "color_transfer": trc,
            "color_space": space, "color_range": rng}


DJI_ACTION6_SDR10 = _stream()                                                      # real DJI Osmo Action 6 tags
GOPRO_HLG = _stream(prim="bt2020", trc="arib-std-b67", space="bt2020nc", rng="pc")
SDR8 = _stream(pix_fmt="yuv420p", profile="Main")


# ---- source classification -> (main10, signal) --------------------------------------------------------------

def test_10bit_sdr_bt709_is_main10_sdr_not_hlg():
    color = classify_stream(DJI_ACTION6_SDR10, "dji.mp4")
    assert color.kind == "sdr10"
    assert gx.resolve_generic_color(color, ALL_CAPS) == (True, gx.COLOR_SDR_BT709)


def test_hlg_and_8bit_sdr_decisions_are_unchanged():
    assert gx.resolve_generic_color(classify_stream(GOPRO_HLG, "g.mp4"), 0) == (True, gx.COLOR_HLG_BT2020)
    assert gx.resolve_generic_color(classify_stream(SDR8, "s.mp4"), 0) == (False, gx.COLOR_SDR_BT709)


def test_caps_are_only_consulted_for_10bit_sdr():
    calls = []

    def caps():
        calls.append(1)
        return ALL_CAPS

    gx.resolve_generic_color(classify_stream(GOPRO_HLG, "g.mp4"), caps)
    gx.resolve_generic_color(classify_stream(SDR8, "s.mp4"), caps)
    assert calls == []
    gx.resolve_generic_color(classify_stream(DJI_ACTION6_SDR10, "d.mp4"), caps)
    assert calls == [1]


@pytest.mark.parametrize("caps", [None, tg.LEGACY_COLOR_CAPS, tg.COLOR_CAP_SIGNAL_FIELD])
def test_10bit_sdr_refused_without_dll_capability(caps):
    with pytest.raises(gx.GenericFallback, match="10-bit SDR"):
        gx.resolve_generic_color(classify_stream(DJI_ACTION6_SDR10, "d.mp4"), caps)


@pytest.mark.parametrize("stream,match", [
    (_stream(prim="bt2020", trc="smpte2084", space="bt2020nc"), "PQ/HDR10"),
    (_stream(prim="bt2020", trc="bt709", space="bt2020nc"), "not recognised"),          # wide gamut / Log-like
    (_stream(trc="unknown"), "not recognised"),                                         # no transfer: ambiguous
    (_stream(prim="smpte170m", trc="smpte170m", space="smpte170m"), "BT.709 signalling"),
    (_stream(prim="unknown"), "BT.709 signalling"),                                     # incomplete tags
    (_stream(space="unknown"), "BT.709 signalling"),
    (_stream(rng="unknown"), "unknown range"),
    (_stream(pix_fmt="yuv420p12le"), "10-bit only"),
    (_stream(prim="bt2020", trc="arib-std-b67", space="bt709", rng="pc"), "not recognised"),  # HLG, bad matrix
])
def test_non_sdr_bt709_10bit_sources_are_refused_not_guessed(stream, match):
    with pytest.raises(gx.GenericFallback, match=match):
        gx.resolve_generic_color(classify_stream(stream, "x.mp4"), ALL_CAPS)


def test_pq_is_refused_even_at_8bit():
    with pytest.raises(gx.GenericFallback, match="PQ"):
        gx.resolve_generic_color(classify_stream(_stream(pix_fmt="yuv420p", prim="bt2020", trc="smpte2084",
                                                         space="bt2020nc"), "p.mp4"), ALL_CAPS)


def test_ffprobe_failure_is_refused():
    color = SimpleNamespace(reason="ffprobe: kod 1", is_hlg=False, bit_depth=0, summary=lambda: "x")
    with pytest.raises(gx.GenericFallback, match="unknown"):
        gx.resolve_generic_color(color, ALL_CAPS)


# ---- plan ---------------------------------------------------------------------------------------------------

def _adapter():
    info = {"is_software": 0, "d3d11_ok": 1, "p010_planar_views": 1, "nv12_planar_views": 1, "feature_level": 0xB100}
    return tg.AdapterCaps(index=0, name="GPU0", vendor_id=0x1002, vendor="AMD", device_id=1,
                          luid="00000000:00000000", driver_version="1.0.0.0", feature_level="11_1", info=info)


def _plan(monkeypatch, streams, caps=ALL_CAPS):
    import src.ffmpeg.hdr_color as hdr
    by_path = dict(streams)
    monkeypatch.setattr(hdr, "probe_video_color", lambda path, *a, **k: classify_stream(by_path[path], path))
    monkeypatch.setattr(tg, "loaded_color_caps", lambda: caps)
    monkeypatch.delenv("TELEM_GENERIC_FORCE_CPU", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_GPU_HUD", raising=False)
    seen = {}

    def selection(w, h, main10, kbps):
        seen["main10"] = main10
        return tg.GenericSelection(_adapter(), "amf_native", [], "probe passed", False)

    monkeypatch.setattr(tg, "resolve_generic_selection", selection)
    plan = gx.plan_generic_export("ffmpeg", [p for p, _ in streams], None, {}, 3840, 2160, 29.97, "40M", 180, 180)
    return plan, seen


def test_plan_dji_10bit_sdr_main10_bt709_limited(monkeypatch):
    plan, seen = _plan(monkeypatch, [("dji.mp4", DJI_ACTION6_SDR10)])
    assert plan.main10 and seen["main10"] is True
    assert plan.signal == gx.COLOR_SDR_BT709 and not plan.hlg
    assert plan.full_range is False and plan.rotation == 180
    assert plan.format_label == "Main10/SDR BT.709"


def test_plan_hlg_and_sdr8_regression(monkeypatch):
    plan, seen = _plan(monkeypatch, [("g.mp4", GOPRO_HLG)], caps=tg.LEGACY_COLOR_CAPS)
    assert plan.main10 and plan.hlg and plan.full_range and plan.format_label == "Main10/HLG"
    plan, seen = _plan(monkeypatch, [("s.mp4", SDR8)], caps=tg.LEGACY_COLOR_CAPS)
    assert not plan.main10 and not plan.hlg and seen["main10"] is False and plan.format_label == "Main/SDR BT.709"


def test_plan_with_old_dll_refuses_10bit_sdr_explicitly(monkeypatch):
    with pytest.raises(gx.GenericFallback, match="P10.53E"):
        _plan(monkeypatch, [("dji.mp4", DJI_ACTION6_SDR10)], caps=tg.LEGACY_COLOR_CAPS)


def test_mixed_segments_are_refused(monkeypatch):
    import src.ffmpeg.hdr_color as hdr
    monkeypatch.setattr(tg, "loaded_color_caps", lambda: ALL_CAPS)
    for pair in ((DJI_ACTION6_SDR10, GOPRO_HLG), (SDR8, DJI_ACTION6_SDR10), (DJI_ACTION6_SDR10, _stream(rng="pc"))):
        by_path = {"a.mp4": pair[0], "b.mp4": pair[1]}
        monkeypatch.setattr(hdr, "probe_video_color", lambda path, *a, **k: classify_stream(by_path[path], path))
        with pytest.raises(gx.GenericFallback, match="segments differ"):
            gx.generic_source_color(["a.mp4", "b.mp4"], "ffmpeg")
    by_path = {"a.mp4": DJI_ACTION6_SDR10, "b.mp4": DJI_ACTION6_SDR10}
    monkeypatch.setattr(hdr, "probe_video_color", lambda path, *a, **k: classify_stream(by_path[path], path))
    main10, signal, full, _ = gx.generic_source_color(["a.mp4", "b.mp4"], "ffmpeg")
    assert (main10, signal, full) == (True, gx.COLOR_SDR_BT709, False)


def test_legacy_plan_without_color_signal_keeps_main10_hlg_coupling():
    base = dict(input_path="x.mp4", adapter_index=0, adapter_name="a", encoder="amf_native", full_range=True,
                out_w=3840, out_h=2160, fps_num=30000, fps_den=1001, target_kbps=40000, max_kbps=50000,
                buffer_kbits=80000, rotation=0)
    assert gx.GenericPlan(main10=True, **base).hlg
    assert not gx.GenericPlan(main10=False, **base).hlg
    assert not gx.GenericPlan(main10=True, color_signal=gx.COLOR_SDR_BT709, **base).hlg


# ---- MP4 colour tags (live mux) -----------------------------------------------------------------------------

@pytest.mark.parametrize("signal,full,expected", [
    (gx.COLOR_SDR_BT709, False, ["bt709", "bt709", "bt709", "tv"]),
    (gx.COLOR_HLG_BT2020, True, ["bt2020", "arib-std-b67", "bt2020nc", "pc"]),
])
def test_mux_colour_tags_follow_signal_not_bit_depth(monkeypatch, signal, full, expected):
    import src.ffmpeg.live_av_mux as lam
    from src.ffmpeg.live_mux_common import LiveAudioInputs
    monkeypatch.setattr(lam, "build_live_audio_inputs", lambda *a, **k: LiveAudioInputs())
    monkeypatch.setattr(lam, "raw_video_timestamp_args", lambda *a, **k: [])
    plan = gx.GenericPlan(input_path="x.mp4", adapter_index=0, adapter_name="a", encoder="amf_native", main10=True,
                          full_range=full, out_w=3840, out_h=2160, fps_num=30000, fps_den=1001, target_kbps=40000,
                          max_kbps=50000, buffer_kbits=80000, rotation=0, color_signal=signal)
    cmd, _ = gx.build_mux_cmd("ffmpeg", plan, "out.mp4", 4.0)
    tags = [cmd[cmd.index(flag) + 1] for flag in ("-color_primaries", "-color_trc", "-colorspace", "-color_range")]
    assert tags == expected
    assert cmd[cmd.index("-c:v") + 1] == "copy"           # LIVE MUX: video copied, no re-encode / remux stage


# ---- ABI ------------------------------------------------------------------------------------------------------

def test_pipeline_config_color_signal_replaces_reserved0_without_size_change():
    c = tg.ScHGenericPipelineConfig
    assert ctypes.sizeof(c) == 200
    assert c.color_signal.offset == c.quality.offset + ctypes.sizeof(ctypes.c_char_p)
    assert c.reserved.offset == c.color_signal.offset + 4
    assert c.reserved.size == 15 * 4
    assert c.segment_count.offset == 184 and c.segments.offset == 192


def test_pipeline_stats_color_signal_replaces_reserved0_without_size_change():
    class Old(ctypes.Structure):
        _fields_ = [f if f[0] != "color_signal" else ("reserved_old0", ctypes.c_int32)
                    for f in tg.ScHGenericPipelineStats._fields_ if f[0] != "reserved"] + [("reserved", ctypes.c_int32 * 1)]
    assert ctypes.sizeof(tg.ScHGenericPipelineStats) == ctypes.sizeof(Old)
    assert tg.ScHGenericPipelineStats.color_signal.offset == tg.ScHGenericPipelineStats.amf_runtime_version.offset + 8
    assert "color_signal" in tg.struct_to_dict(tg.ScHGenericPipelineStats())


def test_header_constants_match_python_binding():
    text = HEADER.read_text(encoding="utf-8")
    defs = {m.group(1): m.group(2) for m in re.finditer(r"#define\s+(SC_H_GENERIC_COLOR_\w+)\s+(\S+(?:\s*<<\s*\d+\))?)", text)}
    assert defs["SC_H_GENERIC_COLOR_SIGNAL_LEGACY"] == "0"
    assert defs["SC_H_GENERIC_COLOR_SIGNAL_SDR_BT709"] == str(tg.COLOR_SIGNAL_SDR_BT709)
    assert defs["SC_H_GENERIC_COLOR_SIGNAL_HLG_BT2020"] == str(tg.COLOR_SIGNAL_HLG_BT2020)
    for name, value in (("SDR8_BT709", tg.COLOR_CAP_SDR8_BT709), ("HLG10_BT2020", tg.COLOR_CAP_HLG10_BT2020),
                        ("SDR10_BT709", tg.COLOR_CAP_SDR10_BT709), ("SIGNAL_FIELD", tg.COLOR_CAP_SIGNAL_FIELD)):
        shift = int(re.search(r"<<\s*(\d+)", defs[f"SC_H_GENERIC_COLOR_CAP_{name}"]).group(1))
        assert 1 << shift == value
    assert re.search(r"int32_t color_signal;.*\n\s*int32_t reserved\[15\];", text)
    assert re.search(r"int32_t color_signal;.*\n\s*int32_t reserved\[1\];", text)


def test_old_dll_without_caps_export_is_legacy():
    assert tg.color_caps_of(SimpleNamespace()) == tg.LEGACY_COLOR_CAPS
    assert not tg.color_caps_of(SimpleNamespace()) & tg.COLOR_CAP_SDR10_BT709


PREV_GENERIC_DLL_SHA = "12bfc1be5adf322a95d3fab70dc419d2a15224b0623e4c0f482c563d9bfb3eca"
PREV_GENERIC_DLL_SIZE = 104960


def _locate_or_fetch_prev_generic_dll(request, tmp_path: Path) -> tuple[bytes, Path]:
    """Locate the pre-P10.53E production DLL (12bfc1be, 104960 B) by SHA-256 rather than backup filename."""
    import hashlib
    import io
    import os
    import sys

    def _matches(path: Path) -> bytes | None:
        if not path.is_file() or path.stat().st_size != PREV_GENERIC_DLL_SIZE:
            return None
        raw = path.read_bytes()
        return raw if hashlib.sha256(raw).hexdigest() == PREV_GENERIC_DLL_SHA else None

    cache_dir = Path(request.config.cache.makedir("p10_53e_prev_generic_dll"))
    cached_dll = cache_dir / f"telem_d3d11_generic_{PREV_GENERIC_DLL_SHA[:12]}.dll"

    candidates: list[Path] = []
    env_override = os.environ.get("TELEM_GENERIC_PREV_DLL", "").strip()
    if env_override:
        candidates.append(Path(env_override))
    candidates.append(cached_dll)
    gen_bin = ROOT / "runtime" / "generic" / "bin"
    if gen_bin.is_dir():
        for p in sorted(gen_bin.glob("telem_d3d11_generic.dll*")):
            if p.name.lower() != "telem_d3d11_generic.dll":
                candidates.append(p)

    for cand in candidates:
        raw = _matches(cand)
        if raw is not None:
            if cand != cached_dll:
                cached_dll.write_bytes(raw)
            return raw, cached_dll

    # Fallback: fetch the pinned pre-P10.53E artifact from durable release runtime-p10-48.
    tools_dir = str(ROOT / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import provision_runtime as pr

    entry = {
        "path": "runtime/generic/bin/telem_d3d11_generic.dll",
        "size": PREV_GENERIC_DLL_SIZE,
        "sha256": PREV_GENERIC_DLL_SHA,
        "download_url": f"{pr.RELEASE_PREFIX}runtime-p10-48/sportcamhud-runtime-generic-native-win-x64.zip",
    }
    dl_tmp = tmp_path / "gcm_tmp"
    dl_tmp.mkdir(parents=True, exist_ok=True)
    old_temp, old_tmp = os.environ.get("TEMP"), os.environ.get("TMP")
    try:
        os.environ["TEMP"] = os.environ["TMP"] = str(dl_tmp)
        pkg = pr.download_release_asset(entry["download_url"], PREV_GENERIC_DLL_SIZE + 262144)
        raw = pr.extract_from_package(io.BytesIO(pkg), entry)
    except Exception as exc:
        pytest.skip(f"pre-P10.53E Generic DLL ({PREV_GENERIC_DLL_SHA[:8]}) unavailable locally or via release: {exc}")
    finally:
        if old_temp is not None:
            os.environ["TEMP"] = old_temp
        if old_tmp is not None:
            os.environ["TMP"] = old_tmp
    cached_dll.write_bytes(raw)
    return raw, cached_dll


def test_previous_production_dll_has_no_color_caps(request, tmp_path):
    """The pre-P10.53E DLL (12bfc1be, verified by SHA-256) lacks SC_H exports (rejected by load_generic_dll) and has no color caps."""
    import subprocess
    import sys

    data, dll_path = _locate_or_fetch_prev_generic_dll(request, tmp_path)
    assert len(data) == PREV_GENERIC_DLL_SIZE
    assert b"sc_h_generic_get_color_caps" not in data and b"tg_get_color_caps" not in data and b"tg_pipeline_open" in data

    # Verify in an isolated subprocess:
    # 1) load_generic_dll() rejects legacy telem_d3d11_generic.dll ABI;
    # 2) raw CDLL + color_caps_of still reports LEGACY_COLOR_CAPS and no color caps export.
    probe_code = (
        "import ctypes, json, os, sys\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        f"os.environ['SC_H_GENERIC_DLL_OVERRIDE'] = {str(dll_path)!r}\n"
        "from src.ffmpeg import generic_d3d11 as tg\n"
        "rejected = False\n"
        "try:\n"
        "    tg.load_generic_dll()\n"
        "except RuntimeError:\n"
        "    rejected = True\n"
        f"os.add_dll_directory({str((ROOT / 'runtime' / 'generic' / 'bin').resolve())!r})\n"
        "lib = ctypes.CDLL(os.environ['SC_H_GENERIC_DLL_OVERRIDE'])\n"
        "print(json.dumps({'rejected': rejected, 'caps': tg.color_caps_of(lib), "
        "'has_sc_export': hasattr(lib, 'sc_h_generic_get_color_caps'), 'has_tg_export': hasattr(lib, 'tg_get_color_caps')}))\n"
    )
    proc = subprocess.run([sys.executable, "-c", probe_code], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"Isolated legacy DLL probe failed: {proc.stderr}"
    import json
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info == {"rejected": True, "caps": tg.LEGACY_COLOR_CAPS, "has_sc_export": False, "has_tg_export": False}


def test_loaded_dll_reports_sdr10_capability_and_validates_color_signal():
    lib = tg.load_generic_dll()
    caps = tg.color_caps_of(lib)
    assert caps == ALL_CAPS
    cfg = tg.ScHGenericPipelineConfig()
    cfg.struct_size = ctypes.sizeof(cfg)
    cfg.abi_version = tg.ABI_VERSION
    cfg.input_path = b"not-opened.mp4"
    cfg.encoder_name = b"none"
    cfg.out_width, cfg.out_height, cfg.hud_width, cfg.hud_height = 64, 64, 64, 64
    cfg.fps_num, cfg.fps_den, cfg.target_kbps = 30, 1, 1000
    cfg.color_signal = 7
    assert lib.sc_h_generic_pipeline_open(ctypes.byref(cfg)) == -1           # SC_H_GENERIC_ERR_ARGS, before any device/file work
    assert b"color_signal" in lib.sc_h_generic_get_last_error()
    cfg.color_signal, cfg.main10 = tg.COLOR_SIGNAL_HLG_BT2020, 0
    assert lib.sc_h_generic_pipeline_open(ctypes.byref(cfg)) == -1
    assert b"HLG" in lib.sc_h_generic_get_last_error()
