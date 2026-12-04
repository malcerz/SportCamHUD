"""P10.57D: HUD_PREPARING overlay reset after a queue, rejected queue dispatch, NVIDIA gauge needle style."""
from types import SimpleNamespace

from src.gui.qt.tabs.render_tab import RenderTab
from src.gui.qt.widgets.video_preview import VideoPreview


class _Stub:
    def __init__(self, active=False):
        self.calls = []
        self._active = active

    def __getattr__(self, name):
        def call(*a, **k):
            self.calls.append(name)
            if name == "isActive":
                return self._active
            return None
        return call


def _preview(state):
    return SimpleNamespace(_preparing_state=state, _preparing_overlay=_Stub(), _preparing_timer=_Stub(active=True),
                           stacked_widget=_Stub(), is_using_mpv=lambda: True, _hud_alive=lambda: False)


def test_explicit_reset_without_generation_clears_a_stuck_preparing_state():
    # Before P10.57D the controller's {"active": False} compared as generation 0 and was dropped.
    vp = _preview({"active": True, "generation": 4, "seq": 90, "stage_key": "map"})
    VideoPreview.set_preparing_state(vp, {"active": False})
    assert vp._preparing_state == {"active": False}
    assert "stop" in vp._preparing_timer.calls and "hide" in vp._preparing_overlay.calls
    assert not VideoPreview.is_hud_preparing(vp)


def test_stale_snapshots_of_older_generations_are_still_ignored():
    vp = _preview({"active": True, "generation": 4, "seq": 90})
    VideoPreview.set_preparing_state(vp, {"active": False, "generation": 3, "seq": 99})
    assert vp._preparing_state["generation"] == 4
    VideoPreview.set_preparing_state(vp, {"active": False, "generation": 4, "seq": 80})
    assert vp._preparing_state["seq"] == 90


def test_rejected_queue_dispatch_fails_the_job_instead_of_hanging():
    done = []
    rt = SimpleNamespace(
        _show_job_settings_in_gui=lambda job: None, _start_render=lambda options, job=None: False,
        _restore_gui_after_queue_job=lambda: None, _render_start_rejection="Render start rejected (busy)",
        _export_queue=SimpleNamespace(notify_render_done=lambda jid, success, error_message: done.append(
            (jid, success, error_message))))
    job = SimpleNamespace(job_id="j1", output_path="out.mp4", video_paths=["a.mp4"])
    RenderTab._launch_queue_job(rt, job, {})
    assert done == [("j1", False, "Render start rejected (busy)")]


def test_nvidia_speed_gauge_gets_the_pillow_needle_style():
    from src.ffmpeg.nvidia_native_exporter import build_canonical_indicators, upload_gauge_needle_styles_to_native
    cfg = {"form": "gauge", "enabled": True, "x": 50.0, "y": 85.0, "size": 15.0, "needle_width": 2,
           "needle_tip_width": 1, "show_marker": True, "marker_size": 7, "marker_color": "#FF0000"}
    layout = {"global": {}, "indicators": {"speed_text": cfg}}
    inds = build_canonical_indicators(layout, {"speed_text": (0.0, 50.0)})
    sent = []
    dll = SimpleNamespace(telem_nvenc_set_gauge_needle_style=lambda h, key, tip, mr, argb: sent.append(
        (key, tip, mr, argb)) or 1)
    assert upload_gauge_needle_styles_to_native(dll, object(), layout, inds) == 1
    key, tip, marker_r, argb = sent[0]
    assert key == b"speed_text"
    assert tip == 6.0            # needle_tip_width 1 * 1.5 * (2160 / 540): gauge.py on the 4K canvas
    assert marker_r == 7.0 and argb == 0xFFFF0000


def test_old_nvidia_dll_without_the_export_is_reported_not_crashed(capsys):
    from src.ffmpeg.nvidia_native_exporter import upload_gauge_needle_styles_to_native
    assert upload_gauge_needle_styles_to_native(SimpleNamespace(), object(), {"indicators": {}}, []) == 0
    assert "lacks telem_nvenc_set_gauge_needle_style" in capsys.readouterr().out
