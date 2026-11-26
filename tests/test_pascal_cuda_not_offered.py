"""P10.48 release gate: NVIDIA CUDA is not offered when the driver cannot run the shipped FFmpeg's NVENC API.

The common runtime/common/ffmpeg/ffmpeg.exe needs NVENC API 13.1 (driver >= 610). On Pascal (Quadro P400,
driver 582.78, NVENC API 13.0) its hevc_nvenc open fails ("Driver does not support the required nvenc API
version"), so the real-encode probe fails and the GUI must list only NVIDIA Native (Pascal DLL) - Generic keeps
its own NVENC 13.0 FFmpeg (runtime/generic/bin_pascal).
"""
import subprocess
import types

import pytest


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def pascal_host(monkeypatch):
    import src.ffmpeg.detection as detection
    import src.ffmpeg.nvidia_config as nvidia_config
    import src.gui.qt.hardware_info as hardware_info

    monkeypatch.setattr(hardware_info, "_get_gpus", lambda: ["NVIDIA Quadro P400"])
    real_run = subprocess.run

    def fake_run(cmd, *a, **k):
        if cmd and str(cmd[0]).lower().startswith("nvidia-smi"):
            return types.SimpleNamespace(returncode=0, stdout="| NVIDIA-SMI 582.78   Driver Version: 582.78   CUDA Version: 13.0 |\n",
                                         stderr="")
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "run", fake_run)
    probed = []
    monkeypatch.setattr(detection, "_test_encoder", lambda name, exe="ffmpeg": probed.append(name) or False)
    monkeypatch.setattr(nvidia_config, "is_nvidia_native_available", lambda: (True, "Pascal DLL"))
    return probed


def test_cuda_probe_rejects_driver_without_required_nvenc_api(pascal_host):
    from src.ffmpeg.backend_capabilities import _probe_nvidia_environment

    res = _probe_nvidia_environment("ffmpeg.exe")
    gpu_present, driver_present, driver_version, h264, hevc, av1, legacy_cuda, native, codecs, _ = res
    assert (gpu_present, driver_present, driver_version) == (True, True, "582.78")
    assert {"h264_nvenc", "hevc_nvenc", "av1_nvenc"} <= set(pascal_host)   # a real encode is attempted
    assert (h264, hevc, av1, legacy_cuda) == (False, False, False, False)
    assert native is True and codecs == []


def test_render_tab_lists_only_native_on_pascal(qapp, qt_cleanup, monkeypatch):
    from src.ffmpeg.backend_capabilities import BackendCapabilities
    from src.gui.qt.tabs.render_tab import RenderTab

    caps = BackendCapabilities(nvidia_available=True, nvidia_reason="Pascal", nvidia_legacy_cuda=False,
                               nvidia_native_d3d11=True)
    monkeypatch.setattr("src.ffmpeg.backend_capabilities.query_backend_capabilities", lambda *a, **k: caps)
    tab = qt_cleanup(RenderTab())
    tab._populate_nvidia_backends()
    data = [tab.cmb_nvidia_backend.itemData(i) for i in range(tab.cmb_nvidia_backend.count())]
    assert "legacy_cuda" not in data
    assert "native_d3d11" in data
