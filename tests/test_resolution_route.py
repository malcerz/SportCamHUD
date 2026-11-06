"""NVIDIA Native D3D11 is a fixed 4K pipeline; every other size must run on Generic D3D11 (never silently, never on CPU)."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from src.ffmpeg import resolution_route as rr

UHD, FHD = (3840, 2160), (1920, 1080)


@pytest.mark.parametrize("sources,res,expect_changed", [
    ([UHD], "source", False), ([UHD], "4k", False),          # C: 4K -> 4K stays Native
    ([UHD], "1080p", True),                                  # B: 4K -> 1080p
    ([FHD], "1080p", True), ([FHD], "source", True),         # A: 1080p -> 1080p
    ([FHD], "4k", True),                                     # D: 1080p -> 4K (upscale on Generic)
    ([UHD, FHD], "4k", True),                                # mixed multi-file project
    ([(2160, 3840)], "source", True),                        # portrait 4K is not the native canvas
    ([UHD], "8k", True),
])
def test_native_only_for_4k_to_4k(sources, res, expect_changed):
    d = rr.decide("nv", "native_d3d11", sources, res)
    assert d.changed is expect_changed
    assert d.encoder == ("generic" if expect_changed else "nv")
    assert d.encoder != "cpu"
    if expect_changed:
        assert d.notice and "Generic D3D11" in d.notice and "NVENC" in d.notice


@pytest.mark.parametrize("encoder,backend", [("amd", ""), ("intel", ""), ("cpu", ""), ("generic", ""), ("nv", "cuda")])
def test_other_backends_are_never_rerouted(encoder, backend):
    assert rr.decide(encoder, backend, [FHD], "4k").changed is False


def _fake_probe(monkeypatch, stream):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=json.dumps({"streams": [stream]}), returncode=0))
    rr._CACHE.clear()


def test_visible_size_is_display_size_not_coded_1088(tmp_path, monkeypatch):
    clip = tmp_path / "a.mp4"; clip.write_bytes(b"x")
    _fake_probe(monkeypatch, {"width": 1920, "height": 1080, "coded_height": 1088})
    assert rr.visible_size("ffprobe", clip) == (1920, 1080)


@pytest.mark.parametrize("rotation,expected", [(0, (3840, 2160)), (-180, (3840, 2160)), (90, (2160, 3840)), (-90, (2160, 3840))])
def test_visible_size_applies_container_rotation(tmp_path, monkeypatch, rotation, expected):
    clip = tmp_path / "b.mp4"; clip.write_bytes(b"x")
    _fake_probe(monkeypatch, {"width": 3840, "height": 2160, "side_data_list": [{"rotation": rotation}]})
    assert rr.visible_size("ffprobe", clip) == expected


def test_render_tab_routes_without_changing_4k_native(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from src.gui.qt.tabs.render_tab import RenderTab
    tab = RenderTab()
    try:
        sizes = {"u.mp4": UHD, "f.mp4": FHD}
        monkeypatch.setattr(rr, "visible_size", lambda ffprobe, p: sizes[str(p).split("\\")[-1].split("/")[-1]])
        tab._controller = SimpleNamespace(ffprobe_path="ffprobe", video_paths=[], video_path=None)
        o = {"encoder": "nv", "nvidia_backend": "native_d3d11", "resolution": "source", "video_paths": ["u.mp4"]}
        tab._apply_native_resolution_route(o, job=object())
        assert o["encoder"] == "nv" and "_resolution_route_notice" not in o            # 4K -> 4K unchanged
        o = {"encoder": "nv", "nvidia_backend": "native_d3d11", "resolution": "1080p", "video_paths": ["f.mp4"]}
        tab._apply_native_resolution_route(o, job=object())                            # queue job: no dialog, still routed
        assert o["encoder"] == "generic" and "Generic D3D11" in o["_resolution_route_notice"]
        assert "Generic D3D11" in tab.lbl_stats.text()                                  # user is told which backend really runs
        o = {"encoder": "amd", "resolution": "4k", "video_paths": ["f.mp4"]}
        tab._apply_native_resolution_route(o, job=object())
        assert o["encoder"] == "amd"
    finally:
        tab.close()
