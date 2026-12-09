"""Real-window check: one Loading screen, the preview appears only once the HUD is ready.

Runs tools/hud_load_probe.py in a subprocess (own QApplication, isolated config).
Skipped when the development GoPro clip is not on this machine.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
from tests import media_paths  # noqa: E402

_MEDIA = media_paths.hlg()
VIDEO, FIT = _MEDIA.video, _MEDIA.fit

def _run_bounded(command, log_path, env, timeout):
    """Keep output outside a pipe and terminate the whole process tree on timeout."""
    with log_path.open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                               stdout=log, stderr=subprocess.STDOUT, timeout=10, check=False)
            else:
                proc.kill()
            proc.wait(timeout=10)
            raise


@pytest.mark.skipif(not media_paths.available(_MEDIA), reason=_MEDIA.reason or "development clip not available")
def test_project_tab_opens_only_after_hud_ready(tmp_path):
    out = tmp_path / "probe.json"
    log = tmp_path / "probe.log"
    command = [sys.executable, str(ROOT / "tools" / "hud_load_probe.py"), str(out), str(VIDEO), "--fit", str(FIT)]
    try:
        probe_env = dict(os.environ, PROBE_DEADLINE="25", PROBE_LOCAL_MAP_TILES="1", PYTHONUNBUFFERED="1")
        rc = _run_bounded(command, log, probe_env, 45)
    except subprocess.TimeoutExpired:
        pytest.fail(f"HUD probe exceeded 45 seconds; log: {log}")
    assert rc == 0, f"HUD probe exited {rc:#x}; log: {log}"
    res = json.loads(out.read_text(encoding="utf-8"))
    assert res["t_switch"] is not None, "project never became visible"
    # The Project tab is shown only after the HUD preparation settled ...
    assert res["t_hud_inactive"] is not None and res["t_switch"] >= res["t_hud_inactive"] - 1e-3
    # ... with no second 'Przygotowywanie wskaźników' phase on the preview.
    assert res["first_projekt_tab"]["preparing"] is False
    assert res["first_projekt_tab"]["has_frame"] is True
    assert res["frame_at_end"] is True
    assert res["active_prep_snapshots_after_switch"] == 0
    assert res["preview_preparing_at_end"] is False and res["overlay_visible_at_end"] is False
    # Loading progress never claims 100% before readiness.
    prog = [e["pct"] for e in res["events"] if e["kind"] == "progress"]
    ready_t = next(e["t"] for e in res["events"] if e["kind"] == "load_state" and e["state"] == "ready")
    assert all(e["pct"] < 100 for e in res["events"] if e["kind"] == "progress" and e["t"] < ready_t)
    # Frame was composed at the size the preview really has (no re-render after switch).
    assert res["target_at_end"] == res["phys_rect_at_end"]


def test_probe_timeout_stops_child(tmp_path):
    command = [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(30)"]
    log = tmp_path / "timeout.log"
    with pytest.raises(subprocess.TimeoutExpired):
        _run_bounded(command, log, dict(os.environ), 1)
    assert "started" in log.read_text(encoding="utf-8")
