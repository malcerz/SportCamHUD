"""FIT/GPX remove button ("×") in the Load tab and user detach of the activity.

Covers (RAPORT_FIT_GPX_REMOVE_BUTTON.md):
1. manual FIT -> "×" -> empty field;
2. auto-found FIT -> "×" -> no automatic re-match for the same video;
3. "×" while the FIT is searched / read -> no late restore (GUI and project);
4. manual re-selection works;
5. another MP4 re-enables AutoFIT;
6. MP4 / GPMF streams are untouched;
7. no stale FIT/GPX streams after the detach;
8. READY is computed again for the remaining sources.

Synthetic files and stubs only: no export, no MP4 is generated.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog

_real_thread = threading.Thread
# LoadTab workers are daemon threads that may still emit after a test ends;
# keep every tab alive for the module so no signal targets a deleted QObject.
_KEEP_ALIVE: list = []


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def isolated_signals(monkeypatch, qapp):
    import src.gui.qt.signals as signals
    monkeypatch.setattr(signals, "_signals", signals.AppSignals())
    yield
    qapp.processEvents()


def _pump(qapp, cond, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline and not cond():
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    return cond()


def _videos(tmp_path, *names):
    paths = []
    for name in names:
        p = tmp_path / name
        p.write_bytes(b"synthetic mp4")
        paths.append(str(p.resolve()))
    return paths


class _Preflight:
    """Replaces run_auto_telemetry_preflight; counts calls, optionally blocks."""

    def __init__(self, result=None, block=False):
        self.result = result
        self.calls = 0
        self.started = threading.Event()
        self.release = threading.Event()
        if not block:
            self.release.set()

    def __call__(self, video_paths, config, on_status, on_needs_selection, cancel_event):
        self.calls += 1
        self.started.set()
        self.release.wait(5.0)
        on_status("Odczytywanie FIT...", "Odczytywanie FIT...", None)
        return self.result


def _tab(monkeypatch, preflight):
    import src.integrations.auto_telemetry_preflight as module
    from src.gui.qt.tabs.load_tab import LoadTab
    monkeypatch.setattr(module, "run_auto_telemetry_preflight", preflight)
    tab = LoadTab()
    _KEEP_ALIVE.append(tab)
    emitted = []
    tab.signals.sig_activity_detached.connect(lambda paths: emitted.append(list(paths)))
    late = []
    tab.signals.sig_late_telemetry_matched.connect(late.append)
    return tab, emitted, late


# ── Load tab (GUI) ───────────────────────────────────────────────────────


def test_remove_button_geometry_tooltip_and_disabled_without_activity(monkeypatch, qapp, tmp_path):
    tab, _, _ = _tab(monkeypatch, _Preflight())
    btn = tab.btn_telemetry_remove
    tab.resize(1200, 800)
    tab.show()
    qapp.processEvents()
    assert btn.toolTip() == "Usuń FIT/GPX z projektu"
    assert btn.text() == "×"
    assert 24 <= btn.width() <= 28 and 24 <= btn.height() <= 28
    assert not btn.isEnabled()
    # Inside the field, right-aligned, the row keeps the MP4 field height.
    assert btn.parent() is tab.btn_telemetry
    field = tab.btn_telemetry
    assert field.height() == tab.btn_mp4.height()
    assert btn.geometry().right() <= field.width() - 1
    assert field.width() - btn.geometry().right() <= 8
    assert btn.geometry().top() >= 0 and btn.geometry().bottom() < field.height()
    # The field keeps the shared look; only its right padding makes room for "×".
    assert "padding: 4px 36px 4px 12px;" in field.styleSheet()
    assert tab.btn_mp4.styleSheet() == tab._placeholder_style
    tab.close()


def test_manual_fit_remove_clears_field_and_emits_detach(monkeypatch, qapp, tmp_path):
    preflight = _Preflight()
    tab, emitted, _ = _tab(monkeypatch, preflight)
    videos = _videos(tmp_path, "GX010001.MP4")
    fit = tmp_path / "ride.fit"
    fit.write_bytes(b"synthetic fit")
    tab.set_video_paths(videos, start_search=False)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(fit), ""))
    tab._select_telemetry()
    assert tab._fit_path == str(fit) and tab.btn_telemetry_remove.isEnabled()

    tab.btn_telemetry_remove.click()

    assert tab._fit_path == "" and tab._gpx_path == "" and tab._manual_fit_path == ""
    assert tab.btn_telemetry.text() == "Wybierz FIT/GPX (opcjonalnie)..."
    assert tab.btn_telemetry.toolTip() == ""
    assert "Wczytano" not in tab.lbl_remote_status.text()
    assert "odłączono" in tab.lbl_remote_status.text()
    assert not tab.btn_telemetry_remove.isEnabled()
    assert tab._card_widgets and "Brak" in tab._card_widgets[0].lbl_telem.text()
    assert emitted == [videos]
    assert fit.exists(), "the FIT file on disk must never be deleted"
    for v in videos:
        assert Path(v).exists()


def test_auto_found_fit_remove_blocks_rematch_for_same_video(monkeypatch, qapp, tmp_path):
    fit = tmp_path / "GX010001.fit"
    fit.write_bytes(b"synthetic fit")
    preflight = _Preflight(result=fit)
    tab, emitted, late = _tab(monkeypatch, preflight)
    videos = _videos(tmp_path, "GX010001.MP4")
    tab.set_video_paths(videos, start_search=True)
    assert _pump(qapp, lambda: tab._fit_path == str(fit))
    assert tab.btn_telemetry_remove.isEnabled()
    old_gen = tab._autofit_gen

    tab._on_remove_telemetry()
    calls = preflight.calls

    # Same video again, a settings change and a direct preflight: no search.
    tab.set_video_paths(videos, start_search=True)
    tab._on_settings_changed("auto_activity_source", "local")
    tab._start_auto_telemetry_preflight(videos)
    qapp.processEvents()
    assert preflight.calls == calls
    assert not tab._autofit_in_progress
    # Late results of the old and of the current generation are both refused.
    tab._on_autofit_matched(str(fit), old_gen)
    tab._on_autofit_matched(str(fit), tab._autofit_gen)
    tab._on_autofit_status("GX010001.fit ✓", "Wczytano automatycznie FIT", tab._autofit_gen, "")
    tab._on_remote_telemetry_status({"video_paths": videos, "message": "Wczytano automatycznie FIT"})
    assert tab._fit_path == "" and tab.btn_telemetry.text() == "Wybierz FIT/GPX (opcjonalnie)..."
    assert "odłączono" in tab.lbl_remote_status.text()
    assert late == []
    assert emitted == [videos]


def test_remove_during_search_and_read_has_no_late_restore(monkeypatch, qapp, tmp_path):
    fit = tmp_path / "GX010001.fit"
    fit.write_bytes(b"synthetic fit")
    preflight = _Preflight(result=fit, block=True)
    tab, _, late = _tab(monkeypatch, preflight)
    videos = _videos(tmp_path, "GX010001.MP4")
    tab.set_video_paths(videos, start_search=True)
    assert preflight.started.wait(2.0)
    assert tab._autofit_in_progress and tab.btn_telemetry_remove.isEnabled()

    tab._on_remove_telemetry()
    preflight.release.set()
    tab._autofit_thread.join(3.0)
    _pump(qapp, lambda: False, timeout=0.3)

    assert tab._fit_path == "" and tab._auto_fit_path == ""
    assert tab.btn_telemetry.text() == "Wybierz FIT/GPX (opcjonalnie)..."
    assert "odłączono" in tab.lbl_remote_status.text()
    assert not tab.btn_telemetry_remove.isEnabled()
    assert late == []


def test_pending_late_fit_is_dropped_after_remove(monkeypatch, qapp, tmp_path):
    tab, _, late = _tab(monkeypatch, _Preflight())
    videos = _videos(tmp_path, "GX010001.MP4")
    tab.set_video_paths(videos, start_search=False)
    tab._loading = True
    tab._pending_late_fit = str(tmp_path / "late.fit")
    tab._on_remove_telemetry()
    tab._finish_loading_success()
    assert late == []


def test_manual_reselect_after_remove_works(monkeypatch, qapp, tmp_path):
    fit = tmp_path / "GX010001.fit"
    fit.write_bytes(b"synthetic fit")
    tab, _, _ = _tab(monkeypatch, _Preflight(result=fit))
    videos = _videos(tmp_path, "GX010001.MP4")
    tab.set_video_paths(videos, start_search=True)
    assert _pump(qapp, lambda: tab._fit_path == str(fit))
    tab._on_remove_telemetry()
    gpx = tmp_path / "other.gpx"
    gpx.write_bytes(b"synthetic gpx")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(gpx), ""))
    tab._select_telemetry()
    assert tab._gpx_path == str(gpx) and tab._fit_path == ""
    assert not tab._activity_detached
    assert tab.btn_telemetry.text() == "other.gpx"
    assert tab.btn_telemetry_remove.isEnabled()
    selected = []
    tab.signals.sig_files_selected.connect(lambda v, g, f: selected.append((v, g, f)))
    tab._on_load()
    assert selected == [(videos, str(gpx), "")]


def test_new_mp4_and_new_project_reenable_autofit(monkeypatch, qapp, tmp_path):
    fit = tmp_path / "GX010001.fit"
    fit.write_bytes(b"synthetic fit")
    preflight = _Preflight(result=fit)
    tab, _, _ = _tab(monkeypatch, preflight)
    first = _videos(tmp_path, "GX010001.MP4")
    second = _videos(tmp_path, "GX010002.MP4")
    tab.set_video_paths(first, start_search=True)
    assert _pump(qapp, lambda: tab._fit_path == str(fit))
    tab._on_remove_telemetry()
    calls = preflight.calls

    tab.set_video_paths(second, start_search=True)
    assert not tab._activity_detached
    assert _pump(qapp, lambda: tab._fit_path == str(fit))
    assert preflight.calls == calls + 1

    tab._on_remove_telemetry()
    assert tab._activity_detached
    tab._on_clear()  # new project
    assert not tab._activity_detached and not tab.btn_telemetry_remove.isEnabled()
    tab.set_video_paths(first, start_search=True)
    assert _pump(qapp, lambda: tab._fit_path == str(fit))
    assert preflight.calls == calls + 2


# ── Telemetry manager ────────────────────────────────────────────────────


def _manager_with_sources():
    from src.gui.telemetry_manager import TelemetryDataManager
    tm = TelemetryDataManager()
    t0 = datetime(2026, 10, 1, 10, 0, 0)
    gpmf_speed = [(t0 + timedelta(seconds=i), float(i)) for i in range(5)]
    gpmf_track = [(t0 + timedelta(seconds=i), 52.0 + i * 1e-4, 21.0) for i in range(5)]
    tm.speed_samples = gpmf_speed
    tm.gps_track = gpmf_track
    tm.records = [{"timestamp": t0}]
    tm.fit_data = {"heart_rate": [(t0, 120.0)]}
    tm.available_fit_fields = frozenset({"heart_rate"})
    tm.fit_gps_track = list(gpmf_track)
    tm.fit_path = Path("ride.fit")
    tm._fit_base = {"records": [{"timestamp": t0}]}
    tm.gpx_speed_samples = [(t0, 5.0)]
    tm.gpx_gps_track = list(gpmf_track)
    tm.gpx_path = Path("ride.gpx")
    tm._gpx_base = {"points": []}
    tm.start_dt_utc = t0
    tm._lean_roll_cache["y_0.00"] = [1]
    return tm, gpmf_speed, gpmf_track


def test_detach_activity_drops_activity_keeps_camera_streams():
    tm, gpmf_speed, gpmf_track = _manager_with_sources()
    old_fit = tm.fit_data
    epoch = tm.activity_epoch
    compass_gen = tm._compass_generation
    lean_gen = getattr(tm._lean_roll_cache, "generation", None)

    assert tm.detach_activity() == epoch + 1

    assert tm.fit_data == {} and tm.fit_data is not old_fit
    assert old_fit == {"heart_rate": [(datetime(2026, 10, 1, 10), 120.0)]}, "readers keep a complete old snapshot"
    assert tm.available_fit_fields == frozenset() and tm.fit_gps_track == []
    assert tm.fit_path is None and tm._fit_base is None
    assert tm.gpx_speed_samples == [] and tm.gpx_gps_track == [] and tm.gpx_path is None and tm._gpx_base is None
    assert tm.activity_motion_arrays() is None
    assert tm._compass_generation == compass_gen + 1
    assert not tm._lean_roll_cache
    if lean_gen is not None:  # generation-guarded cache: late Lean results are dropped
        assert tm._lean_roll_cache.generation == lean_gen + 1
    assert tm.start_dt_utc is None
    # Camera telemetry untouched.
    assert tm.speed_samples is gpmf_speed and tm.gps_track is gpmf_track and tm.records


def test_stale_epoch_load_never_commits(monkeypatch, tmp_path):
    import src.gui.telemetry_manager as module
    from src.gui.telemetry_manager import TelemetryDataManager
    fit = tmp_path / "ride.fit"
    fit.write_bytes(b"synthetic fit")
    t0 = datetime(2026, 10, 1, 10, 0, 0)
    tm = TelemetryDataManager()
    monkeypatch.setattr(module, "_FIT_AVAILABLE", True)
    monkeypatch.setattr(module, "_compute_smart_time_offset", lambda *a, **k: timedelta(0))
    monkeypatch.setattr(tm, "_derive_fit_state", lambda base: {
        "path": base["path"], "fit_data": SimpleNamespace(available_fit_fields=frozenset({"hr"}), get=lambda k, d=None: d,
                                                         keys=lambda: []),
        "gps_track": []})
    monkeypatch.setattr(tm, "_finish_fit_commit", lambda records: None)

    def parse_while_user_detaches(path):
        tm.detach_activity()  # "×" clicked while the file is being read
        return [{"timestamp": t0}]

    monkeypatch.setattr(module, "parse_fit", parse_while_user_detaches)
    assert tm.load_fit("v.mp4", None, manual_path=fit, epoch=tm.activity_epoch) is False
    assert tm.fit_data == {} and tm.fit_path is None

    # Control: the same load commits when nothing detached it.
    monkeypatch.setattr(module, "parse_fit", lambda path: [{"timestamp": t0}])
    assert tm.load_fit("v.mp4", None, manual_path=fit, epoch=tm.activity_epoch) is True
    assert tm.fit_path == fit


# ── Project (controller) ─────────────────────────────────────────────────


class _DeferredThread:
    """Defers only the project loader (bg_load); other threads run for real."""

    jobs: list = []

    def __new__(cls, *args, target=None, **kwargs):
        if getattr(target, "__name__", "") != "bg_load":
            return _real_thread(*args, target=target, **kwargs)
        return super().__new__(cls)

    def __init__(self, *args, target=None, **kwargs):
        self.target = target

    def start(self):
        _DeferredThread.jobs.append(self.target)


def _owner(monkeypatch, tmp_path, videos):
    import src.gui.qt._mixins.project_mixin as module
    from src.gui.qt._mixins.project_mixin import ProjectMixin
    from src.gui.qt.signals import get_signals
    from src.gui.telemetry_manager import TelemetryDataManager

    class Owner(ProjectMixin):
        pass

    owner = Owner()
    owner.signals = get_signals()
    owner.base_dir = tmp_path
    owner.ffprobe_path = "ffprobe"
    owner.video_paths = []
    owner.video_path = None
    owner.project_ready = False
    owner._project_load_generation = 0
    owner.telemetry = TelemetryDataManager()
    owner.layout = {"indicators": {}}
    owner._working_layout_active = True
    owner._startup_preset_path = ""
    owner._project_video_time_range = lambda *a, **k: (None, None)
    owner._probe_candidate_video_state = lambda *a, **k: {
        "width": 1920, "height": 1080, "video_info": {}, "rotation": 0, "fps": 30.0}
    owner._load_or_generate_telemetry = lambda: None
    owner._clear_caches = lambda clear_telemetry=False: None
    owner.is_using_mpv = lambda: False
    owner._discover_data_streams = lambda: []
    owner.refresh_preview_geometry_and_hud = lambda: None
    owner._hud_prep_request_frame = lambda: None
    owner._notify_readiness_changed = lambda: None
    owner._current_source_key = lambda: ("synthetic",)
    owner._on_playback_stop = lambda: None
    monkeypatch.setattr(module, "find_executable", lambda *a, **k: "tool")
    monkeypatch.setattr(module, "ffprobe_stream_info", lambda *a, **k: {"format": {"duration": 10.0}})
    monkeypatch.setattr(module, "build_timeline_from_paths",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("synthetic: no timeline")))
    monkeypatch.setattr(module, "_FIT_AVAILABLE", True)
    monkeypatch.setattr(module, "extract_frame", lambda *a, **k: None)
    monkeypatch.setattr(module, "clear_capture_cache", lambda: None)
    # Only the project mixin sees the deferred Thread; Timer & co. stay real.
    proxy = SimpleNamespace(**{k: getattr(threading, k) for k in dir(threading) if not k.startswith("__")})
    proxy.Thread = _DeferredThread
    monkeypatch.setattr(module, "threading", proxy)
    _DeferredThread.jobs = []
    states = []
    owner.signals.sig_project_load_state.connect(lambda payload: states.append(dict(payload)))
    return owner, states


def test_detach_during_fit_read_rejects_late_worker_and_recomputes_ready(monkeypatch, qapp, tmp_path):
    import src.gui.telemetry_manager as tm_module
    videos = _videos(tmp_path, "GX010001.MP4")
    fit = tmp_path / "GX010001.fit"
    fit.write_bytes(b"synthetic fit")
    owner, states = _owner(monkeypatch, tmp_path, videos)
    t0 = datetime(2026, 10, 1, 10, 0, 0)
    gpmf_speed = [(t0, 1.0)]
    owner.telemetry.speed_samples = gpmf_speed

    reading = threading.Event()
    release = threading.Event()

    def slow_parse(path):
        reading.set()
        release.wait(5.0)
        return [{"timestamp": t0}]

    monkeypatch.setattr(tm_module, "_FIT_AVAILABLE", True)
    monkeypatch.setattr(tm_module, "parse_fit", slow_parse)
    monkeypatch.setattr(tm_module, "_compute_smart_time_offset", lambda *a, **k: timedelta(0))
    monkeypatch.setattr(owner.telemetry, "_derive_fit_state", lambda base: {
        "path": base["path"], "fit_data": {"heart_rate": [(t0, 140.0)]}, "gps_track": []})
    owner.telemetry._commit_fit_state = lambda state: (
        setattr(owner.telemetry, "fit_path", state["path"]),
        setattr(owner.telemetry, "fit_data", state["fit_data"]))
    monkeypatch.setattr(owner.telemetry, "_finish_fit_commit", lambda records: None)

    owner._on_files_selected(videos, "", str(fit))
    first_generation = owner._project_load_generation
    worker = _real_thread(target=_DeferredThread.jobs.pop(), daemon=True)
    worker.start()
    assert reading.wait(3.0)
    assert owner._project_loading

    # "×" while the FIT is being read (project still loading).
    owner.detach_activity_telemetry(videos)
    assert len(_DeferredThread.jobs) == 1, "the detach re-runs LOAD -> PREPARE"
    release.set()
    worker.join(5.0)
    qapp.processEvents()

    assert owner.fit_path is None
    assert owner.telemetry.fit_data == {} and owner.telemetry.fit_path is None
    assert not any(s["state"] == "ready" and s["generation"] == first_generation for s in states)

    # The detach reload prepares the project from the remaining sources only.
    _DeferredThread.jobs.pop()()
    qapp.processEvents()
    assert owner.project_ready
    assert states[-1]["state"] == "ready" and states[-1]["generation"] == owner._project_load_generation
    assert owner._project_load_generation > first_generation
    assert owner.fit_path is None and owner.telemetry.fit_data == {}
    assert owner.telemetry.speed_samples is gpmf_speed
    assert owner._activity_detached_paths == videos

    # A late auto-match for the detached video is refused by the project too.
    owner.telemetry.load_fit = lambda *a, **k: pytest.fail("late attach must not read the FIT")
    owner.late_attach_telemetry(str(fit))
    assert owner.fit_path is None


def test_detach_of_loaded_project_reloads_without_activity(monkeypatch, qapp, tmp_path):
    videos = _videos(tmp_path, "GX010001.MP4")
    owner, states = _owner(monkeypatch, tmp_path, videos)
    owner.video_paths = [Path(v) for v in videos]
    owner.video_path = owner.video_paths[0]
    owner.project_ready = True
    owner.fit_path = Path(tmp_path / "ride.fit")
    owner.fit_ext_fields = ["fit_power_text"]
    owner.telemetry.fit_data = {"power": [(datetime(2026, 10, 1), 200.0)]}
    calls = []
    owner._on_files_selected = lambda v, g, f: calls.append((list(v), g, f))

    owner.detach_activity_telemetry(videos)

    assert calls == [(videos, "", "")]
    assert owner.fit_path is None and owner.fit_ext_fields == [] and owner.telemetry.fit_data == {}
    # Other videos than the project's: nothing to detach.
    owner.detach_activity_telemetry(_videos(tmp_path, "OTHER.MP4"))
    assert len(calls) == 1


def test_detached_state_lasts_until_activity_or_other_video(monkeypatch, qapp, tmp_path):
    videos = _videos(tmp_path, "GX010001.MP4")
    other = _videos(tmp_path, "GX010002.MP4")
    owner, states = _owner(monkeypatch, tmp_path, videos)
    owner._activity_detached_paths = list(videos)
    epoch = owner.telemetry.activity_epoch

    owner._on_files_selected(videos, "", "")
    assert owner._activity_detached_paths == videos
    assert owner.telemetry.activity_epoch == epoch + 1
    assert states[-1]["state"] == "loading" and not owner.project_ready  # READY recomputed

    owner._on_files_selected(videos, "", str(tmp_path / "manual.fit"))
    assert owner._activity_detached_paths == []

    owner._activity_detached_paths = list(videos)
    owner._on_files_selected(other, "", "")
    assert owner._activity_detached_paths == []

    owner._activity_detached_paths = list(videos)
    owner.media_player = None
    owner.clear_project()
    assert owner._activity_detached_paths == []
