"""P10.57E: Pascal gauge needle export parity and MainWindow.closeEvent queue resume on cancelled close."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from PySide6.QtGui import QCloseEvent


def test_pascal_header_declares_gauge_needle_style_and_keeps_648_abi():
    header = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "native"
        / "nvidia"
        / "d3d11_nvenc_pascal"
        / "include"
        / "telem_nvenc_api.h"
    ).read_text(encoding="utf-8")
    assert "telem_nvenc_set_gauge_needle_style" in header
    assert "telem_nvenc_get_stream_caps" not in header


def test_pascal_dll_exports_gauge_needle_style_without_stream_caps():
    from src.ffmpeg import nvidia_config as nc

    pascal_dll = Path(__file__).resolve().parents[1] / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400.dll"
    if not pascal_dll.is_file():
        return
    dll = nc.load_native_pipeline(pascal_dll)
    assert hasattr(dll, "telem_nvenc_set_gauge_needle_style")
    assert not hasattr(dll, "telem_nvenc_get_stream_caps")
    assert dll.telem_nvenc_get_color_caps() == 0xDF


def _make_fake_window(queue):
    return SimpleNamespace(
        _controller=None,
        _render_tab=SimpleNamespace(
            _export_queue=queue,
            _stop_export_preview=lambda *a, **kw: None,
            _preview_worker_thread=None,
        ),
        _settings_tab=SimpleNamespace(shutdown=lambda: None),
    )


def test_close_event_resumes_running_queue_when_close_is_deferred(monkeypatch):
    from src.gui.qt.main_window import MainWindow
    import src.project_preparation as pp

    class FakeQueue:
        def __init__(self, running: bool):
            self._paused = not running
            self._stopped = False
            self.calls: list[str] = []

        @property
        def is_running(self) -> bool:
            return not self._paused and not self._stopped

        def pause(self) -> None:
            self._paused = True
            self.calls.append("pause")

        def start(self) -> None:
            if not self._stopped:
                self._paused = False
            self.calls.append("start")

        def stop(self) -> None:
            self._stopped = True
            self._paused = True
            self.calls.append("stop")

        def wait_qp_idle(self, timeout: float = 3.0) -> bool:
            return True

    monkeypatch.setattr(
        pp.ProjectMapPreparation,
        "instance",
        staticmethod(lambda: SimpleNamespace(cancel=lambda: None, wait=lambda timeout=5.0: None, is_busy=lambda: True)),
    )

    q_running = FakeQueue(running=True)
    ev = QCloseEvent()
    MainWindow.closeEvent(_make_fake_window(q_running), ev)
    assert not ev.isAccepted()
    assert q_running.calls == ["pause", "start"]
    assert q_running.is_running is True

    q_paused = FakeQueue(running=False)
    ev2 = QCloseEvent()
    MainWindow.closeEvent(_make_fake_window(q_paused), ev2)
    assert not ev2.isAccepted()
    assert q_paused.calls == ["pause"]
    assert q_paused.is_running is False
