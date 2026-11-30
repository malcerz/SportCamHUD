"""P10.54E tests: NVIDIA Pascal Native codec detection and Generic GPU adapter selection."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.export_log import begin_export_log_session, end_export_log_session
from src.ffmpeg import backend_capabilities as bc
from src.ffmpeg import generic_d3d11 as tg
from src.ffmpeg import generic_d3d11_exporter as gx
from src.ffmpeg import nvidia_config as nc
from src.gui.export_queue import ExportJob, ExportQueue


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _adapter(
    index: int,
    vendor_id: int,
    device_id: int,
    name: str,
    luid: str,
    *,
    software: int = 0,
    planar: int = 1,
) -> tg.AdapterCaps:
    info = {
        "index": index,
        "name": name,
        "vendor_id": vendor_id,
        "device_id": device_id,
        "luid_low": int(luid.split(":")[1], 16),
        "luid_high": int(luid.split(":")[0], 16),
        "is_software": software,
        "d3d11_ok": 1,
        "p010_planar_views": planar,
        "nv12_planar_views": planar,
        "feature_level": 0xB100,
    }
    return tg.AdapterCaps(
        index=index,
        name=name,
        vendor_id=vendor_id,
        vendor=tg.VENDOR_NAMES.get(vendor_id, f"0x{vendor_id:04x}"),
        device_id=device_id,
        luid=luid,
        driver_version="32.0.15.8278",
        feature_level="11_1",
        info=info,
    )


def _probe_ok(ok: bool, encoder: str) -> dict:
    return {
        "ok": ok,
        "encoder": encoder,
        "sps_profile_idc": 2 if ok else 0,
        "sps_bit_depth_luma": 10 if ok else 0,
        "hw_frames_input": 1,
        "open_ms": 1.0,
        "message": "OK" if ok else "failed",
    }


# ---------------------------------------------------------------------------
# Part 1: NVIDIA Native codec detection separated from FFmpeg/CUDA
# ---------------------------------------------------------------------------

def test_pascal_native_codecs_hevc_only_when_cuda_requires_nvenc_13_1(monkeypatch, tmp_path):
    """On P400 with driver 582.78, CUDA fails (13.1), Native DLL supports HEVC (H264 only if in DLL), AV1 off."""
    fake_dll = tmp_path / "telem_nvenc_p400.dll"
    fake_dll.write_bytes(nc._NV_ENC_CODEC_GUID_BYTES["hevc"] + nc._NV_ENC_CODEC_GUID_BYTES["av1"])

    monkeypatch.setattr(nc, "is_nvidia_native_available", lambda: (True, "Dostępny"))
    monkeypatch.setattr(nc, "get_native_dll_path", lambda: fake_dll)
    monkeypatch.setattr(nc, "_probe_gpu_nvenc_codec_guids", lambda: {"h264": True, "hevc": True, "av1": False})

    res = nc.probe_nvidia_native_capabilities()
    assert res["available"] is True
    assert res["hevc"] is True
    assert res["h264"] is False
    assert res["av1"] is False
    assert res["codecs"] == ["H.265"]

    # If a Native DLL confirms H.264 GUID support, H.264 becomes available too.
    fake_dll.write_bytes(
        nc._NV_ENC_CODEC_GUID_BYTES["hevc"]
        + nc._NV_ENC_CODEC_GUID_BYTES["h264"]
        + nc._NV_ENC_CODEC_GUID_BYTES["av1"]
    )
    res_h264 = nc.probe_nvidia_native_capabilities()
    assert res_h264["h264"] is True
    assert res_h264["hevc"] is True
    assert res_h264["av1"] is False
    assert res_h264["codecs"] == ["H.264", "H.265"]


def test_rtx_modern_native_codecs_preserve_hevc_and_av1(monkeypatch, tmp_path):
    """Modern RTX Ada/Blackwell with telem_nvenc_native.dll keeps HEVC + AV1."""
    fake_dll = tmp_path / "telem_nvenc_native.dll"
    fake_dll.write_bytes(nc._NV_ENC_CODEC_GUID_BYTES["hevc"] + nc._NV_ENC_CODEC_GUID_BYTES["av1"])

    monkeypatch.setattr(nc, "is_nvidia_native_available", lambda: (True, "Dostępny"))
    monkeypatch.setattr(nc, "get_native_dll_path", lambda: fake_dll)
    monkeypatch.setattr(nc, "_probe_gpu_nvenc_codec_guids", lambda: {"h264": True, "hevc": True, "av1": True})

    res = nc.probe_nvidia_native_capabilities()
    assert res["available"] is True
    assert res["hevc"] is True
    assert res["av1"] is True
    assert res["h264"] is False


def test_render_tab_nvidia_native_shows_hevc_not_brak_nvenc(qapp, monkeypatch):
    """When CUDA is unavailable (driver 582.78) and Native D3D11 supports HEVC, GUI offers HEVC, not 'Brak NVENC'."""
    from src.gui.qt.tabs.render_tab import RenderTab

    caps = bc.BackendCapabilities(
        nvidia_available=True,
        nvidia_reason="Dostępny (NVENC Native: H.265)",
        nvidia_h264_nvenc=False,
        nvidia_hevc_nvenc=False,
        nvidia_av1_nvenc=False,
        nvidia_legacy_cuda=False,
        nvidia_native_d3d11=True,
        nvidia_native_h264=False,
        nvidia_native_hevc=True,
        nvidia_native_av1=False,
        nvidia_native_codecs=["H.265"],
        nvidia_codecs=["H.265"],
    )
    monkeypatch.setattr("src.ffmpeg.backend_capabilities.query_backend_capabilities", lambda *a, **k: caps)

    tab = RenderTab()
    try:
        tab._populate_nvidia_backends()
        tab._populate_nvidia_codecs(preserve_selection=False)
        labels = [tab.cmb_nvidia_codec.itemText(i) for i in range(tab.cmb_nvidia_codec.count())]
        data = [tab.cmb_nvidia_codec.itemData(i) for i in range(tab.cmb_nvidia_codec.count())]
        assert "Brak NVENC" not in labels
        assert "hevc_main10" in data
        assert "hevc_sdr" in data
        assert "av1" not in data
        assert "h264" not in data
    finally:
        tab.close()


# ---------------------------------------------------------------------------
# Part 2: Generic GPU selection, persistence, Auto fallback, manual pinning
# ---------------------------------------------------------------------------

def test_select_adapter_stable_selector_survives_luid_and_index_change(monkeypatch):
    monkeypatch.delenv("TELEM_GENERIC_ADAPTER", raising=False)
    p400_boot1 = _adapter(0, 0x10DE, 0x1CB3, "NVIDIA Quadro P400", "00000000:0000bd65")
    uhd_boot1 = _adapter(1, 0x8086, 0x4692, "Intel(R) UHD Graphics 730", "00000000:0000ce35")

    sel_p400 = tg.encode_adapter_selector(p400_boot1)
    sel_uhd = tg.encode_adapter_selector(uhd_boot1)
    assert not sel_p400.isdigit()
    assert not sel_uhd.isdigit()

    # After reboot, DXGI indices swapped and LUIDs regenerated:
    uhd_boot2 = _adapter(0, 0x8086, 0x4692, "Intel(R) UHD Graphics 730", "00000000:0000aa11")
    p400_boot2 = _adapter(1, 0x10DE, 0x1CB3, "NVIDIA Quadro P400", "00000000:0000bb22")
    adapters_boot2 = [uhd_boot2, p400_boot2]

    assert tg.select_adapter(adapters_boot2, sel_p400).name == "NVIDIA Quadro P400"
    assert tg.select_adapter(adapters_boot2, sel_uhd).name == "Intel(R) UHD Graphics 730"
    assert tg.select_adapter(adapters_boot2, "auto").index == 0
    assert tg.select_adapter(adapters_boot2, "Intel UHD Graphics 730").name == "Intel(R) UHD Graphics 730"


def test_resolve_generic_selection_auto_checks_next_adapter_on_failure(monkeypatch):
    monkeypatch.delenv("TELEM_GENERIC_ADAPTER", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_ENCODER", raising=False)
    p400 = _adapter(0, 0x10DE, 0x1CB3, "NVIDIA Quadro P400", "00000000:0000bd65")
    uhd = _adapter(1, 0x8086, 0x4692, "Intel(R) UHD Graphics 730", "00000000:0000ce35")
    warp = _adapter(2, 0x1414, 0x008C, "Microsoft Basic Render Driver", "00000000:0000ce0a", software=1)
    monkeypatch.setattr(tg, "enumerate_adapters", lambda: [p400, uhd, warp])

    probed = []
    def fake_probe(adapter, enc, w, h, m10, kbps):
        probed.append((adapter.name, enc))
        return _probe_ok(adapter.vendor_id == 0x8086 and enc == "hevc_qsv", enc)

    monkeypatch.setattr(tg, "probe_encoder_isolated", fake_probe)

    sel = tg.resolve_generic_selection(3840, 2160, True, 40000, "auto")
    assert not sel.fallback_cpu
    assert sel.adapter.name == "Intel(R) UHD Graphics 730"
    assert sel.encoder == "hevc_qsv"
    assert probed == [("NVIDIA Quadro P400", "hevc_nvenc"), ("Intel(R) UHD Graphics 730", "hevc_qsv")]


def test_resolve_generic_selection_manual_never_switches_silently(monkeypatch):
    monkeypatch.delenv("TELEM_GENERIC_ADAPTER", raising=False)
    monkeypatch.delenv("TELEM_GENERIC_ENCODER", raising=False)
    p400 = _adapter(0, 0x10DE, 0x1CB3, "NVIDIA Quadro P400", "00000000:0000bd65")
    uhd = _adapter(1, 0x8086, 0x4692, "Intel(R) UHD Graphics 730", "00000000:0000ce35")
    monkeypatch.setattr(tg, "enumerate_adapters", lambda: [p400, uhd])

    probed = []
    def fake_probe(adapter, enc, w, h, m10, kbps):
        probed.append((adapter.name, enc))
        return _probe_ok(adapter.vendor_id == 0x8086, enc)  # P400 fails, UHD passes

    monkeypatch.setattr(tg, "probe_encoder_isolated", fake_probe)

    sel = tg.resolve_generic_selection(3840, 2160, True, 40000, tg.encode_adapter_selector(p400))
    assert sel.fallback_cpu is True
    assert sel.encoder is None
    assert sel.adapter.name == "NVIDIA Quadro P400"
    assert probed == [("NVIDIA Quadro P400", "hevc_nvenc")]


def test_gui_generic_gpu_combo_visibility_and_options_roundtrip(qapp, monkeypatch, tmp_path):
    from src.gui.qt.tabs.render_tab import RenderTab

    p400 = _adapter(0, 0x10DE, 0x1CB3, "NVIDIA Quadro P400", "00000000:0000bd65")
    uhd = _adapter(1, 0x8086, 0x4692, "Intel(R) UHD Graphics 730", "00000000:0000ce35")
    warp = _adapter(2, 0x1414, 0x008C, "Microsoft Basic Render Driver", "00000000:0000ce0a", software=1)

    # 1. With 2 hardware adapters: visible ONLY when encoder == generic
    monkeypatch.setattr(tg, "enumerate_adapters", lambda: [p400, uhd, warp])
    tab = RenderTab()
    try:
        tab.show()
        tab._populate_generic_adapters(preserve_selection=False)
        labels = [tab.cmb_generic_adapter.itemText(i) for i in range(tab.cmb_generic_adapter.count())]
        assert labels == ["Auto", "NVIDIA Quadro P400", "Intel UHD Graphics 730"]

        idx_gen = tab.cmb_encoder.findText("generic")
        assert idx_gen >= 0
        tab.cmb_encoder.setCurrentIndex(idx_gen)
        qapp.processEvents()
        assert tab.cmb_generic_adapter.isVisible() is True
        assert tab.lbl_generic_adapter.isVisible() is True

        # Directly below Encoder:
        form = tab.cmb_encoder.parentWidget().layout()
        enc_row, _ = form.getWidgetPosition(tab.cmb_encoder)
        gpu_row, _ = form.getWidgetPosition(tab.cmb_generic_adapter)
        assert gpu_row == enc_row + 1

        # Select Intel UHD 730 and verify _build_options_from_gui & apply_export_settings roundtrip
        idx_uhd = tab.cmb_generic_adapter.findText("Intel UHD Graphics 730")
        tab.cmb_generic_adapter.setCurrentIndex(idx_uhd)
        opts = tab._build_options_from_gui()
        assert opts["generic_adapter"] == tg.encode_adapter_selector(uhd)
        assert opts["generic_adapter_label"] == "Intel UHD Graphics 730"

        # Reset to Auto then restore via apply_export_settings
        tab.cmb_generic_adapter.setCurrentIndex(0)
        tab.apply_export_settings({"generic_adapter": opts["generic_adapter"]})
        assert tab.cmb_generic_adapter.currentText() == "Intel UHD Graphics 730"

        # Queue job stores adapter choice & formats summary
        q = ExportQueue(appdata_dir=tmp_path)
        job = ExportJob(video_paths=["clip.mp4"], options=opts, output_path=str(tmp_path / "out.mp4"))
        q.add_job(job)
        assert job.options["generic_adapter"] == tg.encode_adapter_selector(uhd)
        assert "Intel UHD Graphics 730" in tab._queue_job_text(job)

        q.notify_render_done(
            job.job_id,
            success=True,
            elapsed_s=5.0,
            average_fps=30.0,
            codec="hevc_qsv",
            actual_adapter="Intel(R) UHD Graphics 730",
            actual_encoder="hevc_qsv",
        )
        job.is_expanded = True
        txt = tab._queue_job_text(job)
        assert "Intel UHD Graphics 730" in txt
        assert "hevc_qsv" in txt

        # Switching to non-generic hides the field
        tab.cmb_encoder.setCurrentIndex(0)
        qapp.processEvents()
        assert tab.cmb_generic_adapter.isVisible() is False
        assert tab.lbl_generic_adapter.isVisible() is False

        # 2. With <2 hardware adapters: hidden even when encoder == generic
        monkeypatch.setattr(tg, "enumerate_adapters", lambda: [p400, warp])
        tab._populate_generic_adapters(preserve_selection=False)
        tab.cmb_encoder.setCurrentIndex(idx_gen)
        qapp.processEvents()
        assert tab.cmb_generic_adapter.isVisible() is False
        assert tab.lbl_generic_adapter.isVisible() is False
    finally:
        tab.close()


def test_export_log_records_actual_adapter_and_encoder(tmp_path):
    log_file = tmp_path / "film.log"
    begin_export_log_session(
        log_file,
        output=tmp_path / "film.mp4",
        backend="generic",
        encoder="generic",
        codec="hevc",
        gpu_adapter="Intel UHD Graphics 730",
    )
    end_export_log_session(
        log_file,
        "completed",
        stats={
            "frames_rendered": 120,
            "requested_encoder": "generic",
            "requested_render_mode": "gpu",
            "actual_backend": "generic_d3d11",
            "actual_adapter": "Intel(R) UHD Graphics 730",
            "actual_encoder": "hevc_qsv",
            "fallback_reason": "none",
        },
    )
    text = log_file.read_text(encoding="utf-8")
    assert "GPU Adapter:      Intel UHD Graphics 730" in text
    assert "Selected GPU:       Intel(R) UHD Graphics 730" in text
    assert "Selected Encoder:   hevc_qsv" in text
    assert "actual_adapter=Intel(R) UHD Graphics 730" in text
