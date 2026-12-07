"""Intel Native D3D11: the selected export resolution must be the encoded resolution (never a silent 4K)."""
from types import SimpleNamespace

import pytest

from src.ffmpeg import intel_native_exporter as ix
from src.ffmpeg import resolution_route as rr

UHD, FHD = (3840, 2160), (1920, 1080)


@pytest.mark.parametrize("res,out", [("source", UHD), ("4k", UHD), ("1080p", FHD), ("720p", (1280, 720)),
                                     ("480p", (854, 480))])
def test_4k_source_stays_native_at_every_downscale(res, out):
    d = rr.decide("intel", "", [UHD], res)
    assert d.changed is False and d.encoder == "intel" and d.output_size == out


@pytest.mark.parametrize("sources,res", [([FHD], "source"), ([FHD], "1080p"), ([UHD], "8k"), ([UHD], "5.3k"),
                                         ([(2160, 3840)], "source"), ([UHD, FHD], "1080p")])
def test_unsupported_intel_native_routes_to_generic_qsv_never_cpu(sources, res):
    for codec in ("hevc", "hevc_qsv", ""):
        d = rr.decide("intel", "", sources, res, codec=codec)
        assert d.changed is True and d.encoder == "generic" and not d.error
        assert "Generic D3D11" in d.notice and "Intel QSV" in d.notice and "HEVC Main10" in d.notice


@pytest.mark.parametrize("codec,label", [("av1", "AV1"), ("h264", "H.264"), ("av1_qsv", "AV1")])
@pytest.mark.parametrize("sources,res", [([FHD], "source"), ([UHD], "8k")])
def test_routing_never_changes_av1_or_h264_codec(codec, label, sources, res):
    d = rr.decide("intel", "", sources, res, codec=codec)
    assert d.encoder == "intel" and d.changed is False          # never rerouted to HEVC-only Generic
    assert d.error and label in d.error and "nie zostanie zmieniony" in d.error


@pytest.mark.parametrize("codec", ["av1", "h264", "hevc", "hevc_sdr"])
@pytest.mark.parametrize("res", ["1080p", "720p", "4k", "source"])
def test_native_keeps_every_codec_for_4k_source(codec, res):
    d = rr.decide("intel", "", [UHD], res, codec=codec)
    assert d.encoder == "intel" and not d.changed and not d.error


def test_hevc_sdr_non_4k_routes_to_generic():
    d = rr.decide("intel", "", [FHD], "1080p", codec="hevc_sdr")
    assert d.encoder == "generic" and d.changed and not d.error
    assert "Generic D3D11" in d.notice and "HEVC 8-bit SDR" in d.notice


def _fake_dll(with_size_api: bool):
    attrs = {"intel_native_pipeline_init_multi_ex": object()}
    if with_size_api:
        attrs["intel_native_set_output_size"] = object()
    return SimpleNamespace(**attrs)


@pytest.mark.parametrize("out", [FHD, (1280, 720), UHD])
def test_validate_accepts_4k_source_with_size_api(monkeypatch, out):
    monkeypatch.setattr(ix, "_intel_coded_size", lambda ffprobe, p: UHD)
    monkeypatch.setattr(ix, "_load_native_intel_dll", lambda: _fake_dll(True))
    assert ix.validate_intel_native_resolution(["a.mp4"], *out, "ffmpeg.exe") == out


def test_old_dll_without_size_api_refuses_1080p_instead_of_encoding_4k(monkeypatch):
    monkeypatch.setattr(ix, "_intel_coded_size", lambda ffprobe, p: UHD)
    monkeypatch.setattr(ix, "_load_native_intel_dll", lambda: _fake_dll(False))
    with pytest.raises(RuntimeError, match="1920×1080"):
        ix.validate_intel_native_resolution(["a.mp4"], 1920, 1080, "ffmpeg.exe")
    assert ix.validate_intel_native_resolution(["a.mp4"], 3840, 2160, "ffmpeg.exe") == UHD


@pytest.mark.parametrize("src,out", [(FHD, FHD), (UHD, (7680, 4320)), (UHD, (1921, 1080)), (None, FHD)])
def test_validate_rejects_unsupported_before_encoding(monkeypatch, src, out):
    monkeypatch.setattr(ix, "_intel_coded_size", lambda ffprobe, p: src)
    monkeypatch.setattr(ix, "_load_native_intel_dll", lambda: _fake_dll(True))
    with pytest.raises(RuntimeError):
        ix.validate_intel_native_resolution(["a.mp4"], *out, "ffmpeg.exe")


class _SizeLib:
    def __init__(self, actual):
        self.actual = actual

    def intel_native_get_output_size(self, w, h):
        w._obj.value, h._obj.value = self.actual
        return 0


def test_verify_detects_encoder_size_mismatch():
    ix.verify_intel_native_output_size(_SizeLib(FHD), *FHD)
    with pytest.raises(RuntimeError, match="3840×2160"):
        ix.verify_intel_native_output_size(_SizeLib(UHD), *FHD)


def test_render_tab_refuses_av1_route_before_export(monkeypatch):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from src.gui.qt.tabs.render_tab import RenderTab
    tab = RenderTab()
    try:
        monkeypatch.setattr(rr, "visible_size", lambda ffprobe, p: FHD)
        tab._controller = SimpleNamespace(ffprobe_path="ffprobe", video_paths=[], video_path=None)
        o = {"encoder": "intel", "intel_codec": "av1", "resolution": "1080p", "video_paths": ["f.mp4"]}
        err = tab._apply_native_resolution_route(o, job=object())
        assert err and "AV1" in err and o["encoder"] == "intel"
        o = {"encoder": "intel", "intel_codec": "hevc", "resolution": "1080p", "video_paths": ["f.mp4"]}
        assert not tab._apply_native_resolution_route(o, job=object()) and o["encoder"] == "generic"
        o = {"encoder": "intel", "intel_codec": "av1", "resolution": "1080p", "video_paths": ["u.mp4"]}
        monkeypatch.setattr(rr, "visible_size", lambda ffprobe, p: UHD)
        assert not tab._apply_native_resolution_route(o, job=object()) and o["encoder"] == "intel"
    finally:
        tab.close()
