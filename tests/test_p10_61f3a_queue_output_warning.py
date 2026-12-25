"""P10.61F3A: "Add to queue" tells the user when neither the export folder nor the source folder is writable."""
from types import SimpleNamespace

from src.gui.qt.tabs import render_tab


def test_add_to_queue_reports_an_unusable_output_folder(monkeypatch):
    shown, jobs = [], []
    monkeypatch.setattr(render_tab.QMessageBox, "warning", lambda *a: shown.append(a[2]))

    def unusable(*_a):
        raise RuntimeError("no writable export folder")

    tab = SimpleNamespace(
        _init_export_queue=lambda: None, _export_queue=SimpleNamespace(add_job=jobs.append),
        _controller=SimpleNamespace(video_paths=["ride.mp4"], video_duration_s=10.0, layout={}, _cut_regions=[]),
        _build_options_from_gui=lambda: {"encoder": "cpu"}, _ensure_range_applied=lambda: None,
        edit_output=SimpleNamespace(text=lambda: "out.mp4"), _resolve_gui_export_path=unusable)
    render_tab.RenderTab._on_add_to_queue(tab)
    assert shown == ["no writable export folder"] and jobs == []
