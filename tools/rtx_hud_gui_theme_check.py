"""Real-GUI check of the Jasny / Ciemny theme system (production main(), real NVIDIA export on the RTX 5070 Ti).

Every scenario is a separate child process running the production `application.main()` with an ISOLATED profile
(APPDATA / LOCALAPPDATA / TELEM_CONFIG_DIR under THEME_TMP) so the user's preferences, queue and preset are never touched.
Readability = WCAG contrast measured on PIXELS of the rendered window (text colour vs. background), never on QSS text.
Screenshots of every tab / dialog / menu / combo popup / expanded queue are written to <out>/shots.

    python tools/rtx_hud_gui_theme_check.py parent [--scenarios a,b,...]

Scenarios
  baseline_light   original behaviour (no ThemeManager, Qt scheme forced Light)  -> pixel reference for "Jasny unchanged"
  startup_light    A: saved theme Jasny: start, load, all tabs, widget audit
  startup_dark     B: saved theme Ciemny: start, load, all tabs, full real export, queue, expanded queue, dialogs/menus
  live_switch      C/D/F/G: Jasny -> Ciemny -> Jasny -> Ciemny while a REAL export runs; simulated Windows/Qt scheme flips
  persist_save     E (1/2): legacy 'Fusion' migrates to Jasny; choose Ciemny; click "Zapisz ustawienia"
  persist_restart  E (2/2): restart -> Ciemny applied from the saved file
  default_new      new profile (no preferences) -> Jasny
"""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import json, os, re, shutil, subprocess, time

VIDEO = r"K:\GoPro\2026-11-01\GX010414.mp4"          # non-canonical (BENCHMARKS.md media absent on this machine)
FIT = r"K:\GoPro\2026-11-01\2026-11-01_12-56-20.fit"
MIN = 4.5
TMP = Path(os.environ.get("THEME_TMP", r"A:\sportcamhud_tmp")) / "gui_theme"      # temp/outputs on A:, never on C:
SCENARIOS = ["baseline_light", "startup_light", "startup_dark", "live_switch", "persist_save", "persist_restart", "default_new",
             "fps_baseline", "fps_light", "fps_dark"]


def prefs_for(scenario):
    return {"baseline_light": None, "startup_light": "Jasny", "startup_dark": "Ciemny", "live_switch": "Jasny",
            "persist_save": "Fusion", "persist_restart": None, "default_new": None,
            "fps_baseline": None, "fps_light": "Jasny", "fps_dark": "Ciemny"}[scenario]


def child(scenario, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    shots = out / "shots"; shots.mkdir(exist_ok=True)
    os.environ["TELEM_CONFIG_DIR"] = str(out / "config"); (out / "config").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "def_layout.json", out / "config" / "def_layout.json")
    sys.argv = [sys.argv[0]]
    import numpy as np
    from PySide6.QtCore import QEvent, Qt, QTimer
    from PySide6.QtGui import QColor, QGuiApplication, QImage, QPalette
    from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QGroupBox, QLabel, QMenu, QMessageBox,
                                   QPushButton, QRadioButton)
    import src.gui.qt.application as appmod
    import src.gui.qt.theme_manager as tm
    results = []

    def say(msg):
        print(f"[THEME-CHECK] {msg}".encode("ascii", "replace").decode("ascii"), flush=True)

    def check(label, ok, **extra):
        results.append(dict(check=label, ok=bool(ok), **extra)); say(f"{label}: {'OK' if ok else 'FAIL'} {extra if extra else ''}")

    if scenario in ("baseline_light", "fps_baseline"):    # ORIGINAL behaviour: no ThemeManager, Qt follows the (forced Light) scheme
        tm.ThemeManager.install = classmethod(lambda cls, app=None, name=None: None)
        QGuiApplication.styleHints().setColorScheme(Qt.ColorScheme.Light)

    def contrast_of_crop(a):
        flat = a.reshape(-1, 3)
        vals, counts = np.unique(flat, axis=0, return_counts=True)
        bg = vals[counts.argmax()]
        dist = np.abs(flat - bg).sum(axis=1)
        if dist.max() == 0:
            return None
        far = flat[dist >= dist.max() * 0.85].mean(axis=0)
        return round(tm.contrast_ratio(QColor(*[int(v) for v in far]), QColor(*[int(v) for v in bg])), 2)

    def to_array(img):
        img = img.convertToFormat(QImage.Format_RGB888)
        w, h = img.width(), img.height()
        return np.frombuffer(bytes(img.constBits()), dtype=np.uint8).reshape(h, img.bytesPerLine())[:, :w * 3].reshape(h, w, 3).astype(int)

    def measure(widget, region=None):
        a = to_array(widget.grab().toImage())
        if region:
            w = a.shape[1]; a = a[:, int(w * region[0]):int(w * region[1])]
        r = contrast_of_crop(a)
        return r

    def record(label, widget, region=None):
        r = measure(widget, region)
        check(label, r is not None and r >= MIN, ratio=r)

    def shot(window, name, widget=None):
        (widget or window).grab().save(str(shots / f"{name}.png"))

    def audit(window, tag, strict=True):
        """Contrast of every visible text widget of the current tab, measured on the composed window pixels.
        Labels / check boxes / radio buttons / group titles are enforced (strict); push buttons (colour-coded export
        buttons keep their characteristic colours) are reported separately and never fail the run. strict=False
        (Jasny: the previous look must stay as it was) only records the numbers."""
        full = to_array(window.grab().toImage())
        bad, n, btn_bad = [], 0, []
        for cls in (QLabel, QCheckBox, QRadioButton, QPushButton, QGroupBox):
            for w in window.findChildren(cls):
                if not w.isVisible() or w.width() < 8 or w.height() < 8:
                    continue
                txt = getattr(w, "text", lambda: "")() if cls is not QGroupBox else w.title()
                if not txt or not txt.strip() or not w.isEnabled():
                    continue
                if cls is QLabel and (w.pixmap() is not None and not w.pixmap().isNull()):
                    continue
                if "video_preview" in str(w.parent().__class__).lower() or w.window() is not window:
                    continue
                p = w.mapTo(window, w.rect().topLeft())
                crop = full[max(0, p.y()):p.y() + w.height(), max(0, p.x()):p.x() + w.width()]
                if crop.size == 0:
                    continue
                if cls is QGroupBox:
                    crop = crop[:max(14, w.fontMetrics().height() + 4)]
                n += 1
                r = contrast_of_crop(crop)
                if r is not None and r < MIN:
                    row = dict(widget=f"{cls.__name__}:{w.objectName() or txt.strip()[:40]}", ratio=r)
                    (btn_bad if cls is QPushButton else bad).append(row)
        check(f"audit {tag}: labels/checkboxes/groups >= {MIN}:1 (checked {n})", (not bad) or not strict,
              enforced=strict, below=bad[:25], count_below=len(bad), checked=n)
        check(f"audit {tag}: push buttons (informational, colour-coded buttons keep their colours)", True,
              count_below=len(btn_bad), below=btn_bad[:8])

    def palette_ok(expected):
        """The application palette/scheme/stylesheet are those of `expected` theme."""
        pal = QApplication.instance().palette()
        t = tm.PALETTES[expected]
        scheme_ok = QGuiApplication.styleHints().colorScheme() == (Qt.ColorScheme.Dark if t.is_dark else Qt.ColorScheme.Light)
        if t.is_dark:
            pal_ok = pal.color(QPalette.Window).name() == t.bg and pal.color(QPalette.Base).name() == t.panel
        else:
            pal_ok = pal.color(QPalette.Window).name() == "#f3f3f3" and pal.color(QPalette.Base).name() == "#ffffff"
        ss_ok = bool(QApplication.instance().styleSheet()) == t.is_dark
        return scheme_ok and pal_ok and ss_ok and tm.ThemeManager.instance().name == expected

    original = appmod.MainWindow.showMaximized

    def patched(self):
        original(self)
        app = QApplication.instance()
        hints = QGuiApplication.styleHints()
        ctrl = self._controller
        tab = self._render_tab
        settings = self._settings_tab
        mgr = tm.ThemeManager.instance()

        def finish(why):
            say(f"closing ({why})")
            (out / "theme_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
            self.close()

        def poll(pred, then, timeout, what):
            end = time.monotonic() + timeout

            def tick():
                if pred():
                    try:
                        then()
                    except Exception as exc:                  # a callback error must fail the scenario, never hang it
                        import traceback; traceback.print_exc()
                        check(f"EXCEPTION in step after {what}: {exc!r}", False); finish("exception")
                elif time.monotonic() > end:
                    check(f"TIMEOUT {what}", False); finish("timeout")
                else:
                    QTimer.singleShot(100, tick)
            tick()

        def worker_alive():
            w = getattr(ctrl, "render_worker_thread", None)
            return w is not None and w.is_alive()

        def frame_no():
            m = re.search(r":\s*(\d+)\s*/\s*(\d+)", tab.lbl_stats.text())
            return int(m.group(1)) if m else -1

        def load_then(nxt):
            ctrl._on_files_selected([VIDEO], "", FIT)
            poll(lambda: ctrl.export_readiness_state()[0] == "ready", nxt, 240, "project ready")

        def load_card():
            """Real MP4 info card (production VideoFileCardWidget fed by inspect_mp4) in the Load tab."""
            from src.gui.qt.mp4_inspector import inspect_mp4
            lt = self._load_tab
            lt._rebuild_cards([VIDEO])
            card = lt._card_widgets[0]
            card.update_info(inspect_mp4(VIDEO), Path(FIT).name)
            card.set_qp_result(dict(ok=True, avg=31.25, median=31, minimum=22, maximum=41, frames=1200, elapsed_s=12.4))
            app.processEvents()
            return card

        def tab_shots(tag, with_audit=True):
            load_card()
            for idx, label in ((0, "load"), (1, "project"), (2, "render"), (3, "settings")):
                self.tabs.setCurrentIndex(idx); app.processEvents(); time.sleep(0.4); app.processEvents()
                shot(self, f"{tag}_{label}")
                if with_audit:
                    audit(self, f"{tag}/{label}", strict=(tm.ThemeManager.instance() is not None and tm.ThemeManager.instance().palette.is_dark))
            self.tabs.setCurrentIndex(2); app.processEvents()

        def card_checks(tag):
            lt = self._load_tab
            card = lt._card_widgets[0]
            full = to_array(self.grab().toImage())
            for name in ("lbl_res", "lbl_codec", "lbl_gpmf", "lbl_telem", "lbl_qp_info", "lbl_badges", "lbl_filename"):
                w = getattr(card, name)
                p = w.mapTo(self, w.rect().topLeft())
                crop = full[max(0, p.y()):p.y() + w.height(), max(0, p.x()):p.x() + w.width()]
                r = contrast_of_crop(crop) if crop.size else None
                check(f"{tag}: card {name}", r is not None and r >= MIN, ratio=r)
            card.set_qp_error("brak danych QP"); app.processEvents()
            full = to_array(self.grab().toImage()); w = card.lbl_qp_info; p = w.mapTo(self, w.rect().topLeft())
            r = contrast_of_crop(full[p.y():p.y() + w.height(), p.x():p.x() + w.width()])
            check(f"{tag}: card QP error label", r is not None and r >= MIN, ratio=r)
            card.set_qp_result(dict(ok=True, avg=31.25, median=31, minimum=22, maximum=41, frames=1200, elapsed_s=12.4))

        def measure_stats(tag):
            record(f"{tag}: lbl_stats", tab.lbl_stats)
            record(f"{tag}: lbl_queue_status", tab.lbl_queue_status)
            if tab.progress.isVisible():
                record(f"{tag}: progress text over bar", tab.progress, region=(0.40, 0.60))

        def queue_item_contrast(tag):
            from src.gui.qt.theme_contrast import contrast_ratio
            for i in range(tab.queue_list.count()):
                item = tab.queue_list.item(i)
                base = tab.palette().color(QPalette.Base)
                r = round(contrast_ratio(item.foreground().color(), base), 2) if item.data(tab._QUEUE_ROLE) else None
                if r is not None:
                    check(f"{tag}: queue item {i} foreground", r >= MIN, ratio=r)
            if tab.queue_list.count():
                r = measure(tab.queue_list)
                check(f"{tag}: queue list pixels", r is not None and r >= MIN, ratio=r)

        def popups(tag):
            """Dialog / menu / combo popup, real pixels."""
            self.tabs.setCurrentIndex(3); app.processEvents()
            combo = settings.cmb_theme
            combo.showPopup(); app.processEvents(); time.sleep(0.3); app.processEvents()
            view = combo.view().window()
            shot(self, f"{tag}_combo_popup", view)
            r = measure(view); check(f"{tag}: combo popup text", r is not None and r >= MIN, ratio=r)
            combo.hidePopup(); app.processEvents()
            menu = QMenu(self); menu.addAction("Dodaj do kolejki"); menu.addAction("Usuń").setEnabled(False); menu.addSeparator(); menu.addAction("Rozwiń szczegóły")
            menu.popup(self.mapToGlobal(self.rect().center())); app.processEvents(); time.sleep(0.3); app.processEvents()
            shot(self, f"{tag}_context_menu", menu)
            r = measure(menu); check(f"{tag}: context menu text", r is not None and r >= MIN, ratio=r)
            menu.close()
            box = QMessageBox(QMessageBox.Question, "Czyść cache", "Czy wyczyścić cache SportCamHUD?", QMessageBox.Yes | QMessageBox.No, self)
            box.setDefaultButton(QMessageBox.No); box.show(); app.processEvents(); time.sleep(0.3); app.processEvents()
            shot(self, f"{tag}_message_box", box)
            r = measure(box); check(f"{tag}: message box text", r is not None and r >= MIN, ratio=r)
            box.close(); app.processEvents()
            self.tabs.setCurrentIndex(2); app.processEvents()

        def worker_log_mark():
            sys.stdout.flush()
            return (out / "run.log").stat().st_size if (out / "run.log").exists() else 0

        # ------------------------------------------------------------------------------------------------ scenarios
        if scenario == "baseline_light":
            def go():
                tab_shots("baseline", with_audit=False); check("baseline screenshots captured (4 tabs)", len(list(shots.glob("baseline_*.png"))) == 4); finish("done")
            QTimer.singleShot(1000, lambda: load_then(go))

        elif scenario == "startup_light":
            check("A: startup theme is Jasny", palette_ok("Jasny"))
            check("A: settings combo shows Jasny", settings.cmb_theme.currentText() == "Jasny")
            check("A: combo lists only Jasny/Ciemny", [settings.cmb_theme.itemText(i) for i in range(settings.cmb_theme.count())] == ["Jasny", "Ciemny"])
            def go():
                tab_shots("light"); self.tabs.setCurrentIndex(0); app.processEvents(); time.sleep(0.3); app.processEvents()
                shot(self, "light_load_card"); self.tabs.setCurrentIndex(2); app.processEvents()
                measure_stats("idle LIGHT"); popups("light"); finish("done")
            QTimer.singleShot(1000, lambda: load_then(go))

        elif scenario == "startup_dark":
            check("B: startup theme is Ciemny", palette_ok("Ciemny"))
            check("B: settings combo shows Ciemny", settings.cmb_theme.currentText() == "Ciemny")
            finished = {}

            def go():
                tab_shots("dark"); self.tabs.setCurrentIndex(0); app.processEvents(); time.sleep(0.3); app.processEvents()
                card_checks("dark load"); shot(self, "dark_load_card"); self.tabs.setCurrentIndex(2); app.processEvents()
                measure_stats("idle DARK"); popups("dark")
                ctrl.add_cut_region(10.0, max(11.0, ctrl.video_duration_s))
                tab.cmb_encoder.setCurrentText("nv")
                tab.edit_output.setText(str(out / "theme_export_dark.mp4"))
                ctrl.signals.sig_render_finished.connect(lambda info, path: finished.update(info=info, path=path))
                tab.btn_render.click()
                poll(lambda: worker_alive() and frame_no() > 20, running, 120, "export running")

            def running():
                measure_stats("export running DARK"); shot(self, "dark_render_running")
                audit(self, "dark/render running")
                poll(lambda: bool(finished), done, 300, "export finished")

            def done():
                QTimer.singleShot(1500, after)

            def after():
                measure_stats("after export DARK (summary)"); shot(self, "dark_render_finished")
                tab.edit_output.setText(str(out / "theme_queue_dark.mp4"))
                tab._on_add_to_queue(); QTimer.singleShot(600, queued)

            def queued():
                measure_stats("queue DARK"); queue_item_contrast("queue pending DARK"); shot(self, "dark_queue_pending")
                # The queue itself is NOT run (the NVIDIA queue has no trim snapshot -> it would render the whole 30 min
                # clip). The queued job is marked 'done' with the statistics of the REAL export that just finished, so the
                # expanded 'done' row (the one with the details) is rendered by the production code path.
                job = tab._export_queue.get_jobs()[-1]
                m = re.search(r"FPS:\s*([\d.]+)", tab.lbl_stats.text())
                job.render_status = "done"; job.average_fps = float(m.group(1)) if m else 100.0
                job.effective_fps = job.average_fps * 0.9; job.frame_render_elapsed_s = 2.5; job.finalization_elapsed_s = 0.8
                job.render_elapsed_s = 3.3; job.power_avg_w = 22.0; job.power_max_w = 29.0; job.power_energy_wh = 0.012; job.power_source = "NVML"
                tab._refresh_queue_ui(); QTimer.singleShot(500, expand)

            def expand():
                job = tab._export_queue.get_jobs()[-1]
                tab._toggle_job_expansion(job.job_id); app.processEvents()
                check("H: queue job is expanded in the real list text", "Lokalizacja" in tab.queue_list.item(tab.queue_list.count() - 1).text())
                QTimer.singleShot(500, expanded)

            def expanded():
                measure_stats("queue expanded DARK"); queue_item_contrast("queue expanded DARK"); shot(self, "dark_queue_expanded")
                shot(self, "dark_queue_expanded_list", tab.queue_list)
                finish("done")
            QTimer.singleShot(1000, lambda: load_then(go))

        elif scenario == "live_switch":
            state = {}

            def switch(name, then, delay=900):
                t0 = time.monotonic()
                mgr.apply(name); app.processEvents()
                state.setdefault("apply_ms", []).append(round((time.monotonic() - t0) * 1000, 1))
                QTimer.singleShot(delay, then)

            def start():
                check("C0: starts Jasny", palette_ok("Jasny")); shot(self, "switch_00_light_idle"); measure_stats("idle LIGHT")
                switch("Ciemny", after_dark_idle)

            def after_dark_idle():
                check("C: Jasny -> Ciemny applied live", palette_ok("Ciemny")); measure_stats("idle DARK"); shot(self, "switch_01_dark_idle")
                tab_shots("switch_dark", with_audit=True)
                switch("Jasny", after_light_idle)

            def after_light_idle():
                check("D: Ciemny -> Jasny applied live", palette_ok("Jasny")); shot(self, "switch_02_light_idle_again")
                export()

            def export():
                ctrl.add_cut_region(200.0, max(201.0, ctrl.video_duration_s))
                tab.cmb_encoder.setCurrentText("nv")
                tab.edit_bitrate.setText("5M")
                tab.edit_output.setText(str(out / "theme_export.mp4"))
                tab.btn_render.click()
                poll(lambda: worker_alive() and frame_no() > 50, running, 120, "export running")

            def running():
                state["f0"] = frame_no(); state["tab_id"] = id(tab); state["log0"] = worker_log_mark()
                measure_stats("export LIGHT"); shot(self, "switch_03_export_light")
                state["stub_hud_before"] = hud_marker_count()
                switch("Ciemny", g1, 1500)

            def hud_marker_count():
                txt = (out / "run.log").read_text(encoding="utf-8", errors="replace") if (out / "run.log").exists() else ""
                return len(re.findall(r"(?i)d3d11 (?:device )?(?:init|create)|CreateDevice|nvenc.*(?:init|open)|hud cache (?:clear|reset)", txt))

            def g1():
                f1 = frame_no(); measure_stats("export -> DARK (live)"); shot(self, "switch_04_export_dark")
                check("G1: theme Ciemny live during export, worker alive, frames advance, same tab",
                      palette_ok("Ciemny") and worker_alive() and f1 > state["f0"] and id(tab) == state["tab_id"], f0=state["f0"], f1=f1)
                # F: simulate Windows/Qt flipping the system scheme under the running app (scheme + palette + ThemeChange events)
                hints.setColorScheme(Qt.ColorScheme.Light); app.processEvents()
                QApplication.sendEvent(self, QEvent(QEvent.ThemeChange)); QApplication.sendEvent(self._render_tab, QEvent(QEvent.ThemeChange)); app.processEvents()
                QTimer.singleShot(1200, f_check)

            def f_check():
                f2 = frame_no()
                check("F1: simulated OS flip to Light does not change chosen Ciemny", palette_ok("Ciemny"), scheme=str(hints.colorScheme()))
                measure_stats("export after OS flip (DARK kept)"); shot(self, "switch_05_export_dark_after_os_flip")
                check("F1: export keeps running during OS flip", worker_alive() and f2 > state["f0"], f2=f2)
                switch("Jasny", g2, 1200)

            def g2():
                check("G2: Ciemny -> Jasny live during export", palette_ok("Jasny"))
                hints.setColorScheme(Qt.ColorScheme.Dark); app.processEvents()
                QApplication.sendEvent(self, QEvent(QEvent.ThemeChange)); app.processEvents()
                QTimer.singleShot(1200, g3)

            def g3():
                f3 = frame_no()
                check("F2: simulated OS flip to Dark does not change chosen Jasny", palette_ok("Jasny"), scheme=str(hints.colorScheme()))
                measure_stats("export LIGHT after OS flip"); shot(self, "switch_06_export_light_after_os_flip")
                check("G3: frames still advance after 4 switches + 2 OS flips", worker_alive() and f3 > state["f0"] + 10, f3=f3)
                state["hud_after"] = hud_marker_count()
                check("G4: no D3D11/NVENC/HUD re-initialisation logged during the switches", state["hud_after"] == state["stub_hud_before"],
                      before=state["stub_hud_before"], after=state["hud_after"])
                check("G5: apply() cost (ms) < 1000", max(state["apply_ms"]) < 1000, apply_ms=state["apply_ms"])
                QTimer.singleShot(500, cancel)

            def cancel():
                tab.btn_cancel.click()
                poll(lambda: not worker_alive(), finish_ok, 90, "cancel")

            def finish_ok():
                check("G6: cancel completed normally after theme switches", True); finish("done")
            QTimer.singleShot(1000, lambda: load_then(start))

        elif scenario.startswith("fps_"):
            # Same real export (first 20 s = 600 frames, 5M) under each theme: the final FPS must be comparable.
            finished = {}

            def go():
                ctrl.add_cut_region(20.0, max(21.0, ctrl.video_duration_s))
                tab.cmb_encoder.setCurrentText("nv"); tab.edit_bitrate.setText("5M")
                tab.edit_output.setText(str(out / "fps_export.mp4"))
                ctrl.signals.sig_render_finished.connect(lambda info, path: finished.update(info=info, path=path))
                state_t0 = time.monotonic(); finished["t0"] = state_t0
                tab.btn_render.click()
                poll(lambda: "path" in finished, done, 300, "export finished")

            def done():
                wall = time.monotonic() - finished["t0"]
                QTimer.singleShot(1500, lambda: fin(wall))

            def fin(wall):
                txt = tab.lbl_stats.text()
                m = re.search(r"FPS:\s*([\d.]+)", txt)
                fps = float(m.group(1)) if m else None
                check("FPS export finished", fps is not None, fps=fps, wall_s=round(wall, 2), stats=txt[:160])
                finish("done")
            QTimer.singleShot(1000, lambda: load_then(go))

        elif scenario == "persist_save":
            from src.export_paths import load_app_preferences
            check("E0: legacy stored 'Fusion' migrated to Jasny in preferences file", load_app_preferences().get("ui_theme") == "Jasny")
            check("E0: legacy value starts as Jasny", palette_ok("Jasny") and settings.cmb_theme.currentText() == "Jasny")
            settings.cmb_theme.setCurrentText("Ciemny"); app.processEvents()
            check("E1: choosing Ciemny applies immediately", palette_ok("Ciemny"))
            check("E1: not persisted before 'Zapisz ustawienia'", load_app_preferences().get("ui_theme") == "Jasny")
            self.tabs.setCurrentIndex(3); app.processEvents()
            settings.btn_save_settings.click(); app.processEvents()
            check("E2: 'Zapisz ustawienia' persisted Ciemny", load_app_preferences().get("ui_theme") == "Ciemny")
            QTimer.singleShot(500, lambda: finish("done"))

        elif scenario == "persist_restart":
            from src.export_paths import load_app_preferences
            check("E3: restart applies saved Ciemny", palette_ok("Ciemny") and settings.cmb_theme.currentText() == "Ciemny", saved=load_app_preferences().get("ui_theme"))
            self.tabs.setCurrentIndex(3); app.processEvents(); shot(self, "restart_dark_settings")
            QTimer.singleShot(300, lambda: finish("done"))

        elif scenario == "default_new":
            from src.export_paths import load_app_preferences
            check("N1: new profile -> Jasny", palette_ok("Jasny") and settings.cmb_theme.currentText() == "Jasny")
            check("N1: no preferences file created by startup", "ui_theme" not in load_app_preferences())
            QTimer.singleShot(300, lambda: finish("done"))

    appmod.MainWindow.showMaximized = patched
    try:
        appmod.main()
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise
    print("MAIN_RETURNED", flush=True)


def run_child(sc, out, prefs_value, env_extra=None):
    out = Path(out)
    appdata = out / "appdata"
    appdata.mkdir(parents=True, exist_ok=True)
    prefs = appdata / "SportCamHUD" / "app_preferences.json"
    if prefs_value is not None and not prefs.exists():
        prefs.parent.mkdir(parents=True, exist_ok=True)
        prefs.write_text(json.dumps({"ui_theme": prefs_value}), encoding="utf-8")
    env = dict(os.environ, APPDATA=str(appdata), LOCALAPPDATA=str(TMP / "localappdata"))
    log = out / "run.log"
    proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "child", sc, str(out)], env=env,
                            stdout=open(log, "w", encoding="utf-8", errors="replace"), stderr=subprocess.STDOUT)
    try:
        rc = proc.wait(timeout=600)
    except subprocess.TimeoutExpired:
        proc.kill(); rc = "TIMEOUT"
    return rc, log


def compare_light_to_baseline():
    """Pixel comparison of the Jasny tabs against the original (pre-ThemeManager) look: max_diff / MAE / different_pixels."""
    import numpy as np
    from PIL import Image
    rows = {}
    for tabname in ("load", "project", "render", "settings"):
        a_path, b_path = TMP / "baseline_light" / "shots" / f"baseline_{tabname}.png", TMP / "startup_light" / "shots" / f"light_{tabname}.png"
        if not (a_path.exists() and b_path.exists()):
            rows[tabname] = "MISSING"; continue
        a = np.asarray(Image.open(a_path).convert("RGB")).astype(int); b = np.asarray(Image.open(b_path).convert("RGB")).astype(int)
        if a.shape != b.shape:
            rows[tabname] = dict(shape_a=a.shape, shape_b=b.shape, equal_shape=False); continue
        d = np.abs(a - b).max(axis=2)
        ys, xs = np.nonzero(d)
        rows[tabname] = dict(equal_shape=True, max_diff=int(d.max()), MAE=round(float(np.abs(a - b).mean()), 5), different_pixels=int((d > 0).sum()),
                             total_pixels=int(d.size), bbox=[int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if len(xs) else None)
    (TMP / "light_vs_baseline.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print("LIGHT_VS_BASELINE", json.dumps(rows), flush=True)
    return rows


def parent(scenarios):
    report = []
    for sc in scenarios:
        out = TMP / sc
        if out.exists():
            shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True, exist_ok=True)
        if sc == "persist_restart":                       # must reuse the profile written by persist_save
            src_profile = TMP / "persist_save" / "appdata"
            if src_profile.exists():
                shutil.copytree(src_profile, out / "appdata")
        rc, log = run_child(sc, out, prefs_for(sc))
        try:
            res = json.loads((out / "theme_results.json").read_text(encoding="utf-8"))
        except Exception:
            res = []
        txt = log.read_text(encoding="utf-8", errors="replace")
        row = dict(scenario=sc, exit_code=rc, main_returned="MAIN_RETURNED" in txt, checks=len(res), failed=[r["check"] for r in res if not r.get("ok")],
                   traceback="Traceback (most recent call last)" in txt,
                   min_ratio=min([r["ratio"] for r in res if r.get("ratio") is not None] or [None]))
        row["ok"] = rc == 0 and row["main_returned"] and not row["failed"] and row["checks"] > 0
        report.append(row)
        print("THEME", json.dumps(row), flush=True)
    (TMP / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    fps = {}
    for sc in scenarios:
        if sc.startswith("fps_"):
            try:
                row = [r for r in json.loads((TMP / sc / "theme_results.json").read_text(encoding="utf-8")) if r["check"] == "FPS export finished"][0]
                fps[sc] = dict(fps=row.get("fps"), wall_s=row.get("wall_s"))
            except Exception:
                fps[sc] = None
    if fps:
        (TMP / "fps_ab.json").write_text(json.dumps(fps, indent=2), encoding="utf-8"); print("FPS_AB", json.dumps(fps), flush=True)
    if "baseline_light" in scenarios and "startup_light" in scenarios:
        compare_light_to_baseline()
    ok = all(r["ok"] for r in report)
    print("THEME_" + ("PASS" if ok else "FAIL"), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1] == "child":
        child(sys.argv[2], sys.argv[3])
    else:
        names = ",".join(SCENARIOS)
        if "--scenarios" in sys.argv:
            names = sys.argv[sys.argv.index("--scenarios") + 1]
        sys.exit(parent(names.split(",")))
