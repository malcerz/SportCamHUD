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
VIDEO = Path(r"EXAMPLE/sample.mp4")
FIT = Path(r"EXAMPLE/sample.fit")

pytestmark = pytest.mark.skipif(not (VIDEO.exists() and FIT.exists()), reason="development clip not available")


def test_project_tab_opens_only_after_hud_ready(tmp_path):
    out = tmp_path / "probe.json"
    subprocess.run([sys.executable, str(ROOT / "tools" / "hud_load_probe.py"), str(out), str(VIDEO), "--fit", str(FIT)],
                   cwd=ROOT, env=dict(os.environ, PROBE_DEADLINE="180"), timeout=300, capture_output=True)
    res = json.loads(out.read_text(encoding="utf-8"))
    assert res["t_switch"] is not None, "project never became visible"
    # The Project tab is shown only after the HUD preparation settled ...
    assert res["t_hud_inactive"] is not None and res["t_switch"] >= res["t_hud_inactive"] - 1e-3
    # ... with no second 'Przygotowywanie wskaźników' phase on the preview.
    assert res["first_projekt_tab"]["preparing"] is False
    assert res["active_prep_snapshots_after_switch"] == 0
    assert res["preview_preparing_at_end"] is False and res["overlay_visible_at_end"] is False
    # Loading progress never claims 100% before readiness.
    prog = [e["pct"] for e in res["events"] if e["kind"] == "progress"]
    ready_t = next(e["t"] for e in res["events"] if e["kind"] == "load_state" and e["state"] == "ready")
    assert all(e["pct"] < 100 for e in res["events"] if e["kind"] == "progress" and e["t"] < ready_t)
    # Frame was composed at the size the preview really has (no re-render after switch).
    assert res["target_at_end"] == res["phys_rect_at_end"]
