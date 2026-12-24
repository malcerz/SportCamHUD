"""HUD preparation is part of project loading: 'ready' only after the HUD settled."""
import threading
from types import SimpleNamespace

from src.gui.qt._mixins.project_mixin import ProjectMixin


class _Sig:
    def __init__(self):
        self.items = []

    def emit(self, *a):
        self.items.append(a)


def _ctrl(generation=3, pending=True):
    c = SimpleNamespace(
        _project_load_generation=generation, _hud_load_pending=pending,
        signals=SimpleNamespace(sig_hud_preparation=_Sig(), sig_progress=_Sig(), sig_project_load_state=_Sig()),
        project_ready=True, video_paths=[], _hud_finalize_lock=threading.Lock())
    c._hud_load_finalize = lambda g: ProjectMixin._hud_load_finalize(c, g)
    c._publish_project_load_state = lambda s, g: ProjectMixin._publish_project_load_state(c, s, g)
    return c


def _snap(active, generation=3, cancelled=False, done=0, total=5):
    stages = [{"state": "done" if i < done else "active"} for i in range(total)]
    return {"active": active, "cancelled": cancelled, "generation": generation, "stages": stages,
            "stage_label": "Budowanie wykresów i podglądu HUD"}


def _states(c):
    return [a[0]["state"] for a in c.signals.sig_project_load_state.items]


def test_ready_not_published_while_hud_active_and_progress_stays_below_100():
    c = _ctrl()
    for done in range(5):
        ProjectMixin._hud_prep_emit(c, _snap(True, done=done))
    assert _states(c) == []
    pcts = [a[0] for a in c.signals.sig_progress.items]
    assert pcts == sorted(pcts) and max(pcts) < 100 and min(pcts) >= 95


def test_ready_published_once_when_hud_settles_and_progress_reaches_100():
    c = _ctrl()
    ProjectMixin._hud_prep_emit(c, _snap(False, done=5))
    ProjectMixin._hud_prep_emit(c, _snap(False, done=5))
    assert _states(c) == ["ready"]
    assert c.signals.sig_progress.items[-1][0] == 100
    assert c._hud_load_pending is False


def test_ready_payload_is_not_ready_while_pending():
    c = _ctrl()
    ProjectMixin._publish_project_load_state(c, "hud_preparing", 3)
    assert c.signals.sig_project_load_state.items[-1][0]["ready"] is False


def test_cancelled_or_stale_generation_never_finalizes():
    c = _ctrl()
    ProjectMixin._hud_prep_emit(c, _snap(False, cancelled=True))
    ProjectMixin._hud_prep_emit(c, _snap(False, generation=2))
    assert _states(c) == [] and c._hud_load_pending is True


def test_after_ready_late_snapshots_do_not_touch_loading_state():
    c = _ctrl(pending=False)
    ProjectMixin._hud_prep_emit(c, _snap(True))
    ProjectMixin._hud_prep_emit(c, _snap(False))
    assert _states(c) == [] and c.signals.sig_progress.items == []


def test_concurrent_finalize_publishes_exactly_once():
    c = _ctrl()
    ts = [threading.Thread(target=ProjectMixin._hud_prep_emit, args=(c, _snap(False, done=5))) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert _states(c).count("ready") == 1


def test_prep_current_stays_valid_while_pending():
    c = _ctrl()
    prep = SimpleNamespace(generation=3)
    c._hud_prep = prep
    c._project_loading = False
    assert ProjectMixin._hud_prep_current(c) is prep
    c._hud_load_pending = False
    assert ProjectMixin._hud_prep_current(c) is None


def test_hud_prep_on_frame_waits_for_map_and_emits_clean_inactive():
    from src.gui.hud_preparation import HudPreparation

    c = _ctrl()
    prep = HudPreparation(3, lambda s: ProjectMixin._hud_prep_emit(c, s))
    c._hud_prep = prep
    c._preview_target_w = 1116
    c._preview_target_h = 628
    prep.add("hud_frame")
    prep.start("hud_frame")
    prep.add("map")
    prep.start("map")

    # First frame arrives while map is still preparing: must NOT finalize or emit cancelled=True.
    ProjectMixin._hud_prep_on_frame(c, (1116, 628))
    assert _states(c) == []
    assert c._hud_load_pending is True
    assert c._hud_prep is prep
    assert not any(a[0].get("cancelled") for a in c.signals.sig_hud_preparation.items)

    # Once map finishes and next frame arrives: active=False, cancelled=False precedes ready.
    prep.finish("map")
    ProjectMixin._hud_prep_on_frame(c, (1116, 628))
    assert _states(c) == ["ready"]
    assert c._hud_load_pending is False
    assert c._hud_prep is None
    snaps = [a[0] for a in c.signals.sig_hud_preparation.items]
    inactive = [s for s in snaps if not s.get("active") and not s.get("cancelled")]
    assert len(inactive) == 1
    assert not any(s.get("cancelled") for s in snaps)


def test_interactive_opening_does_not_wait_for_map_tiles(monkeypatch):
    """P10.61F2: tiles download behind the open editor; only the export waits for them."""
    from src.gui.hud_preparation import HudPreparation
    from src.project_preparation import ProjectMapPreparation
    monkeypatch.setattr(ProjectMapPreparation, "instance", classmethod(lambda cls: SimpleNamespace(
        snapshot=lambda: {"state": "preparing", "prepared": 3, "required": 74, "error": ""}, signature="x")))
    for interactive, expected in ((True, None), (False, "active")):
        prep = HudPreparation(1, lambda _snapshot: None)
        prep.add("hud_frame")
        owner = SimpleNamespace(_interactive_ui_ready_mode=interactive, _project_map_enabled=lambda: True,
                                _project_map_signature=lambda: "x")
        ProjectMixin._hud_prep_watch_map(owner, prep)
        assert prep.state_of("map") == expected
