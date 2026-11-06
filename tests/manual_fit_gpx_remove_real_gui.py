"""Real MainWindow/controller smoke of the FIT/GPX remove button ("×").

Run explicitly from the runtime root:  python tests/manual_fit_gpx_remove_real_gui.py

Generates its own 10 s synthetic MP4 (no GPMF) and a matching GPX in a fresh
temporary directory.  The GUI runs in a child process (hard timeout); the parent
removes the directory and the smoke's own media-cache entry after the child
exits, also on failure or timeout.  No
export is started; the user's caches, layouts and def_layout.json are not
written.  Evidence: Raporty/FIT_GPX_REMOVE_BUTTON/real_gui_smoke.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "Raporty" / "FIT_GPX_REMOVE_BUTTON"
MIN_FREE_BYTES = 15 * 1024 ** 3
START = datetime(2026, 10, 1, 10, 0, 0, tzinfo=timezone.utc)


def _remove_own_media_cache(tmp: Path) -> list[str]:
    """Drop only the media-cache entries whose source is the smoke's own MP4."""
    from src.telemetry_cache_manager import get_gpmf_json_path
    root = get_gpmf_json_path(tmp / "SMOKE0001.MP4").parent.parent
    removed = []
    for entry in root.glob("SMOKE0001_*"):
        try:
            meta = json.loads((entry / "metadata.json").read_text(encoding="utf-8"))
        except Exception:
            continue
        if Path(str(meta.get("source_path", ""))).parent == tmp:
            shutil.rmtree(entry, ignore_errors=True)
            removed.append(entry.name)
    return removed


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_inputs(tmp: Path) -> tuple[Path, Path]:
    from src.runtime_paths import get_ffmpeg_exe
    video = tmp / "SMOKE0001.MP4"
    subprocess.run([
        str(get_ffmpeg_exe()), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30", "-t", "10",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
        "-metadata", "creation_time=" + START.strftime("%Y-%m-%dT%H:%M:%S.000000Z"),
        str(video),
    ], check=True, timeout=120)
    points = []
    for i in range(-20, 41):
        t = START + timedelta(seconds=i)
        points.append(
            f'<trkpt lat="{52.2297 + i * 0.0001:.6f}" lon="{21.0122 + i * 0.00015:.6f}">'
            f"<ele>{100 + i * 0.2:.1f}</ele><time>{t.strftime('%Y-%m-%dT%H:%M:%SZ')}</time></trkpt>"
        )
    gpx = tmp / "SMOKE0001.gpx"
    gpx.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="TeleM smoke" xmlns="http://www.topografix.com/GPX/1/1">'
        "<trk><name>smoke</name><trkseg>" + "".join(points) + "</trkseg></trk></gpx>",
        encoding="utf-8",
    )
    return video, gpx


def run(tmp: Path, ev: dict) -> dict:
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    import src.integrations.auto_telemetry_preflight as preflight_module
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow

    video, gpx = _make_inputs(tmp)
    before = {"mp4_sha": _sha(video), "gpx_sha": _sha(gpx)}
    calls = []
    original_preflight = preflight_module.run_auto_telemetry_preflight

    def counted(*args, **kwargs):
        calls.append(time.monotonic())
        return original_preflight(*args, **kwargs)

    preflight_module.run_auto_telemetry_preflight = counted
    app = QApplication.instance() or QApplication(sys.argv)
    def_layout = ROOT / "def_layout.json"
    def_layout_sha = _sha(def_layout) if def_layout.exists() else None
    ctrl = AppController()
    # The smoke never persists layouts (def_layout.json / <video>.layout.json).
    ctrl._save_current_layout_to_default = lambda *a, **k: None
    ctrl._save_project_layout = lambda *a, **k: None
    window = MainWindow()
    window.set_controller(ctrl)
    window.show()
    tab = window._load_tab
    # No modal dialog may block the unattended smoke: pick the best candidate.
    tab._prompt_activity_selection = lambda candidates: (
        ev.setdefault("selection_prompts", []).append(len(candidates)) or candidates[0][0])
    for name in ("critical", "warning", "information", "question"):
        setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Ok))
    # Local search only: never contact Strava/Garmin from a smoke test.
    tab._dynamic_integrations_config["auto_activity_source"] = "none"
    ev.update({"video": str(video), "gpx": str(gpx), "steps": []})

    def wait(cond, timeout=60.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.02)
        app.processEvents()
        return bool(cond())

    def step(name, ok, **data):
        ev["steps"].append(dict(step=name, ok=bool(ok), **data))
        print(f"[SMOKE] {name}: {'PASS' if ok else 'FAIL'} {data}", flush=True)

    def ready_for(generation):
        return (not getattr(ctrl, "_project_loading", True) and ctrl.project_ready
                and ctrl._project_load_generation > generation)

    try:
        # 1) AutoFIT finds the GPX next to the MP4 before "Wczytaj".
        tab.set_video_paths([str(video)], start_search=True)
        found = wait(lambda: tab._gpx_path == str(gpx), 30)
        step("autofit_found_gpx", found and tab.btn_telemetry_remove.isEnabled(),
             field=tab.btn_telemetry.text(), preflight_calls=len(calls))

        # 2) Load: the project uses the GPX.
        gen0 = ctrl._project_load_generation
        tab.btn_load.click()
        loaded = wait(lambda: ready_for(gen0) and ctrl.gpx_path is not None, 90)
        gpx_samples = len(ctrl.telemetry.gpx_gps_track)
        step("project_loaded_with_gpx", loaded and gpx_samples > 0,
             gpx_path=str(ctrl.gpx_path), gpx_track_points=gpx_samples,
             readiness=list(ctrl.export_readiness_state()))

        # 3) "×": field empty, project reloaded without the activity.
        gen1 = ctrl._project_load_generation
        calls_before = len(calls)
        tab.btn_telemetry_remove.click()
        reloaded = wait(lambda: ready_for(gen1), 90)
        wait(lambda: False, 2.0)  # give a late AutoFIT/worker the chance to misbehave
        step("remove_clears_field", tab.btn_telemetry.text() == "Wybierz FIT/GPX (opcjonalnie)..."
             and not tab._gpx_path and not tab.btn_telemetry_remove.isEnabled(),
             field=tab.btn_telemetry.text(), status=tab.lbl_remote_status.text())
        step("project_reloaded_without_activity",
             reloaded and ctrl.gpx_path is None and ctrl.fit_path is None
             and not ctrl.telemetry.gpx_gps_track and not ctrl.telemetry.fit_data,
             generation=ctrl._project_load_generation, gpx_path=str(ctrl.gpx_path),
             readiness=list(ctrl.export_readiness_state()),
             availability=dict(ctrl.layout.get("_indicator_availability", {})))
        step("no_auto_rematch_after_remove", len(calls) == calls_before and not tab._gpx_path,
             preflight_calls_after=len(calls) - calls_before)

        # 4) Same MP4 selected again: still no AutoFIT.
        tab.set_video_paths([str(video)], start_search=True)
        wait(lambda: False, 1.5)
        step("same_mp4_no_autofit", len(calls) == calls_before and not tab._gpx_path)

        # 5) Manual re-selection works.
        orig_dialog = QFileDialog.getOpenFileName
        QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(gpx), ""))
        try:
            tab._select_telemetry()
        finally:
            QFileDialog.getOpenFileName = orig_dialog
        gen2 = ctrl._project_load_generation
        tab.btn_load.click()
        relinked = wait(lambda: ready_for(gen2) and ctrl.gpx_path is not None, 90)
        step("manual_reselect_reloads_gpx", relinked and len(ctrl.telemetry.gpx_gps_track) > 0,
             gpx_path=str(ctrl.gpx_path))
        window.grab().save(str(OUT / "real_gui_after_reselect.png"))

        # 6) Inputs untouched on disk.
        after = {"mp4_sha": _sha(video), "gpx_sha": _sha(gpx) if gpx.exists() else None}
        step("files_untouched", before == after, before=before, after=after)
        step("def_layout_untouched", def_layout_sha == (_sha(def_layout) if def_layout.exists() else None))
    finally:
        preflight_module.run_auto_telemetry_preflight = original_preflight
        try:
            ctrl.clear_project()
        except Exception as exc:
            ev["clear_error"] = str(exc)
        window.close()
        app.processEvents()
    return ev


CHILD_TIMEOUT_S = 240


def _child(tmp: Path) -> int:
    """GUI part; runs in its own process so every file handle dies with it."""
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ev: dict = {}
    try:
        run(tmp, ev)
        ev["result"] = "PASS" if ev.get("steps") and all(s["ok"] for s in ev["steps"]) else "FAIL"
    except BaseException as exc:  # noqa: BLE001 - evidence must be written on any failure
        ev["result"] = "FAIL"
        ev["error"] = f"{type(exc).__name__}: {exc}"
    (OUT / "real_gui_smoke.child.json").write_text(
        json.dumps(ev, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    sys.stdout.flush()
    os._exit(0 if ev["result"] == "PASS" else 1)  # skip Qt/mpv teardown in this throwaway process


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    OUT.mkdir(parents=True, exist_ok=True)
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        return _child(Path(sys.argv[2]))
    free = shutil.disk_usage(tempfile.gettempdir()).free
    if free < MIN_FREE_BYTES:
        print(f"REAL_GUI=BLOCKED free={free} < 15 GiB", flush=True)
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="telem-fitgpx-remove-"))
    child_json = OUT / "real_gui_smoke.child.json"
    child_json.unlink(missing_ok=True)
    ev: dict = {"tmp": str(tmp), "free_bytes_before": free}
    try:
        proc = subprocess.run([sys.executable, "-u", __file__, "--child", str(tmp)], timeout=CHILD_TIMEOUT_S)
        ev["child_exit_code"] = proc.returncode
    except subprocess.TimeoutExpired:
        ev["child_exit_code"] = "timeout"  # subprocess.run already killed the child
    except BaseException as exc:  # noqa: BLE001 - cleanup below must always run
        ev["child_exit_code"] = f"{type(exc).__name__}: {exc}"
    finally:
        if child_json.exists():
            ev.update(json.loads(child_json.read_text(encoding="utf-8")))
            child_json.unlink()
        if ev.get("child_exit_code") != 0:
            ev["result"] = "FAIL"
        _finish(ev, tmp)
    return 0 if ev.get("result") == "PASS" else 1


def _finish(ev: dict, tmp: Path) -> None:
    try:
        ev["media_cache_removed"] = _remove_own_media_cache(tmp)
    except Exception as exc:
        ev["media_cache_cleanup_error"] = str(exc)
    for _ in range(25):
        shutil.rmtree(tmp, ignore_errors=True)
        if not tmp.exists():
            break
        time.sleep(0.2)
    ev["tmp_removed"] = not tmp.exists()
    (OUT / "real_gui_smoke.json").write_text(json.dumps(ev, indent=2, ensure_ascii=False, default=str),
                                             encoding="utf-8")
    print("REAL_GUI=" + str(ev.get("result")), "tmp_removed=" + str(ev["tmp_removed"]), flush=True)


if __name__ == "__main__":
    sys.exit(main())
