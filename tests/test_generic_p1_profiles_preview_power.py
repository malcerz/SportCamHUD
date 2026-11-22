"""Regression tests for Generic backend: profiles, preview tap, and power monitoring."""
from types import SimpleNamespace
from pathlib import Path
import uuid
import pytest
from PySide6.QtWidgets import QApplication

from src.ffmpeg import backend_capabilities as bc
from src.ffmpeg.encoder_profile import EncoderProfile
from src.ffmpeg.generic_d3d11 import (
    resolve_generic_dll_quality,
    resolve_generic_encoder_preset,
)
from src.ffmpeg.generic_d3d11_exporter import GenericPlan
from src.ffmpeg.cpu_preview import CpuPreviewTap
from src.monitoring.power_stats import PowerSnapshot, freeze_power_stats
from src.gui.export_queue import ExportQueue, ExportJob


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def test_generic_profile_slider_visibility_and_choices(qapp):
    from src.gui.qt.tabs.render_tab import RenderTab
    from src.gui.qt.widgets.discrete_slider import DiscreteSlider

    tab = RenderTab()
    assert hasattr(tab, "widget_generic_options")
    assert hasattr(tab, "cmb_generic_profile")
    slider: DiscreteSlider = tab.cmb_generic_profile
    assert slider.count() == 3
    assert [slider.itemText(i) for i in range(3)] == ["Szybki", "Zbalansowany", "Jakość"]
    assert [slider.itemData(i) for i in range(3)] == ["fast", "balanced", "quality"]

    # When encoder is generic, widget_generic_options should not be hidden
    tab.cmb_encoder.setCurrentText("generic")
    assert not tab.widget_generic_options.isHidden()

    # When encoder is changed to any available non-generic backend, generic options become hidden
    non_generic = [
        tab.cmb_encoder.itemText(i)
        for i in range(tab.cmb_encoder.count())
        if tab.cmb_encoder.itemText(i).strip().lower() != "generic"
    ]
    assert non_generic, "Expected at least one non-generic encoder option"
    tab.cmb_encoder.setCurrentText(non_generic[0])
    assert tab.widget_generic_options.isHidden()

    # Profile getter
    tab.cmb_encoder.setCurrentText("generic")
    slider.setCurrentIndex(0)
    assert tab.get_encoder_profile() == EncoderProfile.FAST
    slider.setCurrentIndex(1)
    assert tab.get_encoder_profile() == EncoderProfile.BALANCED
    slider.setCurrentIndex(2)
    assert tab.get_encoder_profile() == EncoderProfile.QUALITY


def test_generic_profile_mapping_to_dll_and_encoders():
    # DLL quality mapping
    assert resolve_generic_dll_quality(EncoderProfile.FAST) == "speed"
    assert resolve_generic_dll_quality(EncoderProfile.BALANCED) == "balanced"
    assert resolve_generic_dll_quality(EncoderProfile.QUALITY) == "quality"

    # QSV presets
    assert resolve_generic_encoder_preset("hevc_qsv", EncoderProfile.FAST) == "veryfast"
    assert resolve_generic_encoder_preset("hevc_qsv", EncoderProfile.BALANCED) == "medium"
    assert resolve_generic_encoder_preset("hevc_qsv", EncoderProfile.QUALITY) == "veryslow"

    # NVENC presets
    assert resolve_generic_encoder_preset("hevc_nvenc", EncoderProfile.FAST) == "p2"
    assert resolve_generic_encoder_preset("hevc_nvenc", EncoderProfile.BALANCED) == "p4"
    assert resolve_generic_encoder_preset("hevc_nvenc", EncoderProfile.QUALITY) == "p6"

    # AMF presets
    assert resolve_generic_encoder_preset("hevc_amf", EncoderProfile.FAST) == "speed"
    assert resolve_generic_encoder_preset("hevc_amf", EncoderProfile.BALANCED) == "balanced"
    assert resolve_generic_encoder_preset("hevc_amf", EncoderProfile.QUALITY) == "quality"

    # CPU (libx265) presets
    assert resolve_generic_encoder_preset("libx265", EncoderProfile.FAST) == "ultrafast"
    assert resolve_generic_encoder_preset("libx265", EncoderProfile.BALANCED) == "faster"
    assert resolve_generic_encoder_preset("libx265", EncoderProfile.QUALITY) == "medium"

    # GenericPlan preserves encoder_profile
    plan = GenericPlan(
        input_path=Path("dummy.mp4"),
        adapter_index=0,
        adapter_name="Intel(R) Iris(R) Xe Graphics",
        encoder="hevc_qsv",
        main10=True,
        full_range=False,
        out_w=3840,
        out_h=2160,
        fps_num=30000,
        fps_den=1001,
        target_kbps=40000,
        max_kbps=60000,
        buffer_kbits=80000,
        rotation=0,
        selection=None,
        encoder_profile="fast",
    )
    assert plan.encoder_profile == "fast"


def test_generic_profile_saved_in_queue_job(qapp):
    from src.gui.qt.tabs.render_tab import RenderTab

    tab = RenderTab()
    tab.cmb_encoder.setCurrentText("generic")
    tab.cmb_generic_profile.setCurrentIndex(2)  # Jakość / quality

    opts = tab._build_options_from_gui()
    assert opts.get("encoder") == "generic"
    assert opts.get("encoder_profile") == "quality"

    # Apply back from saved settings
    tab.apply_export_settings({"encoder": "generic", "encoder_profile": "fast"})
    assert tab.cmb_generic_profile.currentIndex() == 0
    assert tab.get_encoder_profile() == EncoderProfile.FAST


def test_generic_preview_on_off_and_rotation():
    delivered_frames = []

    def on_frame(raw, w, h):
        delivered_frames.append((len(raw), w, h))

    # CPU tap test
    tap = CpuPreviewTap(on_frame, width=320, target_fps=10.0, enabled=True)
    tap.configure(640, 360, rot180=True)
    assert tap._rot180 is True
    assert tap.enabled is True

    # Offer RGBA dummy frame (640*360*4)
    dummy_rgba = b"\x80\x40\x20\xFF" * (640 * 360)
    tap.offer(dummy_rgba)
    assert len(delivered_frames) == 1
    assert tap.stats["delivered"] == 1

    # Disable tap
    tap.set_enabled(False)
    assert tap.enabled is False
    tap.offer(dummy_rgba)
    assert len(delivered_frames) == 1  # No new frame when disabled

    tap.close()
    assert tap._closed is True


def test_generic_preview_stops_and_releases_resources(qapp):
    from src.gui.qt.tabs.render_tab import RenderTab

    tab = RenderTab()
    tab._cpu_preview_tap = CpuPreviewTap(lambda r, w, h: None, width=320, target_fps=2.0, enabled=True)
    assert tab._cpu_preview_tap.enabled is True

    tab._stop_export_preview("render_end", wait=True)
    assert tab._cpu_preview_tap is None
    assert tab._export_preview_gpu_tap is False


def test_generic_power_snapshot_freezing():
    class DummyMonitor:
        def __init__(self):
            self.active = True

        def stop(self):
            self.active = False
            return {
                "measurement": "Intel Level Zero Package (SoC/RAPL)",
                "current_w": 18.5,
                "avg_w": 20.1,
                "max_w": 25.3,
                "energy_wh": 1.45,
                "samples": 42,
            }

    mon = DummyMonitor()
    snap = freeze_power_stats(mon)
    assert isinstance(snap, PowerSnapshot)
    assert snap.source == "Intel Level Zero Package (SoC/RAPL)"
    assert snap.avg_w == 20.1
    assert snap.energy_wh == 1.45
    assert snap.samples == 42
    assert not snap.partial


def test_generic_queue_job_stores_power_snapshot():
    q = ExportQueue(signals=None)
    jid = f"test_job_{uuid.uuid4().hex}"
    job = ExportJob(job_id=jid, video_paths=["vid.mp4"])
    with q._lock:
        q._jobs.append(job)

    snap = PowerSnapshot(
        source="Intel Level Zero Package (SoC/RAPL)",
        current_w=14.19,
        avg_w=15.0,
        max_w=15.89,
        energy_wh=0.0809,
        samples=38,
    )
    q.notify_render_done(jid, success=True, power=snap)

    assert job.power_avg_w == 15.0
    assert job.power_max_w == 15.89
    assert job.power_energy_wh == 0.0809
    assert job.power_source == "Intel Level Zero Package (SoC/RAPL)"
    assert job.power_samples == 38
    assert job.power_partial is False


def test_generic_universal_availability(monkeypatch):
    for vendor, cpu in [('intel', True), ('amd', True), ('nv', True), ('unknown', True), ('none', False)]:
        caps = SimpleNamespace(
            amd_available=(vendor == 'amd'),
            nvidia_available=(vendor == 'nv'),
            intel_available=(vendor == 'intel'),
            cpu_available=cpu,
        )
        monkeypatch.setattr(bc, 'query_backend_capabilities', lambda: caps)
        backends = bc.get_available_backends(caps)
        assert 'generic' in backends
        ok, msg = bc.validate_backend_available('generic', caps)
        assert ok is True
