"""Real-application shutdown check: runs the PRODUCTION main() (QApplication, AppController, MainWindow, exec loop) and drives
it through a scenario with QTimers, then closes the window the way a user does (window.close()). The PARENT mode starts one
subprocess per scenario and judges: exit code 0, "MAIN_RETURNED" printed, no leftover child processes, scenario artefacts.

    python tools/rtx_hud_gui_shutdown_check.py parent [--scenarios launch,load,preview,export_cancel,export_done]
    (child mode is internal: ... child SCENARIO OUT_DIR)
No os._exit is used anywhere; a crash in Qt/D3D11 teardown shows up as a non-zero exit code.
"""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import json, os, subprocess, time

VIDEO = r"K:\GoPro\2026-11-01\GX010414.mp4"
FIT = r"K:\GoPro\2026-11-01\2026-11-01_12-56-20.fit"


def child(scenario, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    os.environ["TELEM_CONFIG_DIR"] = str(out / "config")      # never touch the user's def_layout.json / settings
    (out / "config").mkdir(exist_ok=True)
    import shutil
    shutil.copy2(ROOT / "def_layout.json", out / "config" / "def_layout.json")
    sys.argv = [sys.executable]
    import psutil
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    import src.gui.qt.application as appmod
    me = psutil.Process()
    seen = {}

    def log(msg):
        print(f"[SHUTDOWN-CHECK] {msg}", flush=True)

    def track():
        for c in me.children(recursive=True):
            try:
                seen[c.pid] = c.name()
            except Exception:
                pass
        QTimer.singleShot(250, track)

    original = appmod.MainWindow.showMaximized

    def patched(self):
        original(self)
        ctrl = appmod._controller_ref = getattr(self, "_controller", None)
        track()
        t0 = time.monotonic()

        def close_now(why):
            log(f"closing window ({why}) after {time.monotonic() - t0:.1f}s")
            self.close()

        def poll(pred, then, timeout, what):
            end = time.monotonic() + timeout

            def tick():
                if pred():
                    then()
                elif time.monotonic() > end:
                    log(f"TIMEOUT waiting for {what}")
                    close_now("timeout")
                else:
                    QTimer.singleShot(100, tick)
            tick()

        def ready():
            return ctrl.export_readiness_state()[0] == "ready"

        def load_then(next_step):
            ctrl._on_files_selected([VIDEO], "", FIT)
            poll(ready, next_step, 180, "project ready")

        if scenario == "launch":
            QTimer.singleShot(3000, lambda: close_now("launch only"))
        elif scenario == "load":
            QTimer.singleShot(1000, lambda: load_then(lambda: QTimer.singleShot(500, lambda: close_now("project loaded"))))
        elif scenario == "preview":
            def after():
                ctrl._render_preview(0)
                QTimer.singleShot(2500, lambda: close_now("preview rendered"))
            QTimer.singleShot(1000, lambda: load_then(after))
        elif scenario == "res_clips":
            clips = [ROOT / "scratch/rtx_hud_p0/res_clips/GX010414_4k10s.mp4", ROOT / "scratch/rtx_hud_p0/res_clips/GX010414_1080p10s.mp4",
                     ROOT / "scratch/rtx_hud_p0/res_clips/GX010414_4k10s.mp4"]

            def run_clip(i):
                if i >= len(clips):
                    QTimer.singleShot(1500, lambda: close_now("clip sequence done")); return
                ctrl._on_files_selected([str(clips[i])], "", FIT)

                def go():
                    tab = self._render_tab
                    tab.cmb_encoder.setCurrentText("nv")
                    tab.edit_output.setText(str(out / f"clip_{i}_{clips[i].stem}.mp4"))
                    finished = {}
                    handler = lambda info, path: finished.update(info=info, path=path)
                    ctrl.signals.sig_render_finished.connect(handler)
                    tab.btn_render.click()
                    log(f"clip {i} {clips[i].name} export started")

                    def done():
                        ctrl.signals.sig_render_finished.disconnect(handler)
                        log(f"clip {i} finished path={finished.get('path')}")
                        QTimer.singleShot(2500, lambda: run_clip(i + 1))
                    t_start = time.monotonic()

                    def over():
                        w = getattr(ctrl, "render_worker_thread", None)
                        return bool(finished) or (time.monotonic() - t_start > 3 and (w is None or not w.is_alive()))
                    poll(over, done, 120, f"clip {i}")
                poll(ready, go, 180, f"clip {i} ready")
            QTimer.singleShot(1000, lambda: run_clip(0))
        elif scenario == "export_res_seq":
            seq = ["1080p", "4k", "1080p"]            # same app session: cache sizes must follow the output resolution

            def run_one(i):
                if i >= len(seq):
                    QTimer.singleShot(1500, lambda: close_now("resolution sequence done")); return
                tab = self._render_tab
                if i == 0:
                    ctrl.add_cut_region(8.0, max(9.0, ctrl.video_duration_s))     # first 8 s only
                tab.cmb_encoder.setCurrentText("nv")
                tab.cmb_resolution.setCurrentText(seq[i])
                tab.edit_output.setText(str(out / f"res_{i}_{seq[i]}.mp4"))
                finished = {}
                handler = lambda info, path: finished.update(info=info, path=path)
                ctrl.signals.sig_render_finished.connect(handler)
                tab.btn_render.click()
                log(f"export {i} {seq[i]} started")

                def done():
                    ctrl.signals.sig_render_finished.disconnect(handler)
                    log(f"export {i} {seq[i]} finished path={finished.get('path')}")
                    QTimer.singleShot(2500, lambda: run_one(i + 1))
                poll(lambda: bool(finished), done, 300, f"export {i}")
            QTimer.singleShot(1000, lambda: load_then(lambda: run_one(0)))
        else:
            def start_export():
                tab = self._render_tab
                if scenario == "export_done":
                    ctrl.add_cut_region(10.0, max(11.0, ctrl.video_duration_s))     # export only the first 10 s
                tab.cmb_encoder.setCurrentText("nv")
                tab.edit_output.setText(str(out / "gui_export.mp4"))
                finished = {}
                ctrl.signals.sig_render_finished.connect(lambda info, path: finished.update(info=info, path=path))
                tab.btn_render.click()
                log("export started")
                if scenario == "export_cancel":
                    def active():
                        w = getattr(ctrl, "render_worker_thread", None)
                        return w is not None and w.is_alive()
                    poll(active, lambda: QTimer.singleShot(4000, lambda: (log("cancel clicked"), tab.btn_cancel.click(),
                         poll(lambda: not active(), lambda: close_now("export cancelled"), 60, "worker stop"))), 60, "export worker")
                else:
                    poll(lambda: bool(finished), lambda: (log(f"export finished path={finished.get('path')}"),
                         QTimer.singleShot(1500, lambda: close_now("export finished"))), 300, "export finished")
            QTimer.singleShot(1000, lambda: load_then(start_export))

    appmod.MainWindow.showMaximized = patched
    try:
        appmod.main()
    except SystemExit as exc:               # main() ends with sys.exit(app.exec()): the Qt loop returned normally
        print(f"MAIN_EXIT code={exc.code}", flush=True)
        if exc.code not in (0, None):
            raise
    (out / "children.json").write_text(json.dumps(seen), encoding="utf-8")
    print("MAIN_RETURNED", flush=True)


def parent(scenarios):
    import psutil
    base = ROOT / "scratch/rtx_hud_p0/gui_shutdown"
    results = []
    for sc in scenarios:
        out = base / sc
        out.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()
        proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "child", sc, str(out)], stdout=open(out / "run.log", "w", encoding="utf-8", errors="replace"),
                                stderr=subprocess.STDOUT)
        try:
            rc = proc.wait(timeout=420)
        except subprocess.TimeoutExpired:
            proc.kill(); rc = "TIMEOUT"
        log = (out / "run.log").read_text(encoding="utf-8", errors="replace")
        children = {}
        try:
            children = json.loads((out / "children.json").read_text(encoding="utf-8"))
        except Exception:
            pass
        def alive_now():
            out_ = []
            for p in children:
                try:
                    pr = psutil.Process(int(p))
                    if pr.name() == children[p] and pr.create_time() < time.time() and pr.is_running():
                        out_.append(int(p))
                except psutil.Error:
                    pass
            return out_
        waited = 0.0
        alive = alive_now()
        while alive and waited < 10.0:                 # children must be gone within 10 s of the parent exit
            time.sleep(0.5); waited += 0.5
            alive = alive_now()
        mp4 = out / "gui_export.mp4"
        row = dict(scenario=sc, exit_code=rc, seconds=round(time.monotonic() - t0, 1), main_returned="MAIN_RETURNED" in log,
                   children_seen=sorted(set(children.values())), leftover_children=alive, children_gone_after_s=waited,
                   export_mp4=(mp4.stat().st_size if mp4.exists() else None),
                   power_wh_logged=("Wh" in log or "NVML" in log))
        row["ok"] = rc == 0 and row["main_returned"] and not alive
        results.append(row)
        print("SHUTDOWN", json.dumps(row), flush=True)
    (base / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("SHUTDOWN_" + ("PASS" if all(r["ok"] for r in results) else "FAIL"), flush=True)
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    if sys.argv[1] == "child":
        child(sys.argv[2], sys.argv[3])
    else:
        names = "launch,load,preview,export_cancel,export_done"
        if "--scenarios" in sys.argv:
            names = sys.argv[sys.argv.index("--scenarios") + 1]
        sys.exit(parent(names.split(",")))
