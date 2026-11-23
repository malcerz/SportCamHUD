"""Real-window loading probe: when does the preview/Project tab appear vs HUD readiness?

usage: load_probe.py <json-out> <video> [<video2> ...] [--fit FIT]
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(os.environ.get("PROBE_ROOT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

_probe_app = None
_probe_window = None
_probe_appdata = None


def _install_local_map_tile_stub():
    """Serve deterministic in-memory map tiles/metadata so the gate probe never depends on internet."""
    import io
    import urllib.request
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (256, 256), (90, 120, 140)).save(buf, "PNG")
    tile_png = buf.getvalue()
    meta_json = json.dumps({
        "tileInfo": {"rows": 256, "cols": 256, "spatialReference": {"latestWkid": 3857}},
        "copyrightText": "Local Probe Test Attribution",
    }).encode("utf-8")
    style_json = json.dumps({
        "sources": {"esri": {"attribution": "Local Probe Test Attribution"}},
    }).encode("utf-8")

    class _LocalResp:
        def __init__(self, body: bytes, content_type: str, cache_control: str = "max-age=3600"):
            self._body = body
            self.headers = {"Content-Type": content_type, "Cache-Control": cache_control}
            self.status = 200
        def read(self):
            return self._body
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def _local_open(req, orig_open, *args, **kwargs):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "ibasemaps-api.arcgis.com" in url:
            if "/tile/" in url:
                return _LocalResp(tile_png, "image/png")
            return _LocalResp(meta_json, "application/json")
        if "basemaps-api.arcgis.com" in url:
            return _LocalResp(style_json, "application/json")
        if "tile.openstreetmap.org" in url or "basemaps.cartocdn.com" in url:
            return _LocalResp(tile_png, "image/png")
        return orig_open(req, *args, **kwargs)

    orig_urlopen = urllib.request.urlopen
    orig_director_open = urllib.request.OpenerDirector.open
    urllib.request.urlopen = lambda req, *a, **kw: _local_open(req, orig_urlopen, *a, **kw)
    urllib.request.OpenerDirector.open = lambda self_op, req, *a, **kw: _local_open(
        req, lambda r, *aa, **kk: orig_director_open(self_op, r, *aa, **kk), *a, **kw
    )


def _run():
    global _probe_app, _probe_window
    args = sys.argv[1:]
    out_json = args.pop(0)
    fit = ""
    if "--fit" in args:
        i = args.index("--fit")
        fit = args[i + 1]
        del args[i:i + 2]
    videos = args

    from src.config_paths import isolate_harness_config
    isolate_harness_config(["--load-probe"], ROOT)
    global _probe_appdata
    _probe_appdata = tempfile.mkdtemp(prefix="probe_appdata_")
    os.environ["APPDATA"] = _probe_appdata
    from src.export_paths import save_map_tile_cache_dir
    save_map_tile_cache_dir(Path(_probe_appdata) / "map_tiles")
    if os.environ.get("PROBE_LOCAL_MAP_TILES") == "1":
        _install_local_map_tile_stub()

    from PySide6.QtWidgets import QApplication, QMessageBox
    from src.gui.qt.application import AppController
    from src.gui.qt.main_window import MainWindow
    from src.gui.qt.signals import get_signals

    app = QApplication.instance() or QApplication(sys.argv)
    _probe_app = app
    ctrl = AppController()
    ctrl._save_current_layout_to_default = lambda *a, **k: None
    window = MainWindow()
    _probe_window = window
    window.set_controller(ctrl)
    window.resize(1600, 1000)
    window.show()
    app.processEvents()
    for name in ("critical", "warning", "information", "question"):
        setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Ok))
    window._load_tab._prompt_activity_selection = lambda c: c[0][0]
    window._load_tab._dynamic_integrations_config["auto_activity_source"] = "none"
    signals = get_signals()

    t0 = [None]
    ev = []


    def now():
        return round(time.perf_counter() - t0[0], 3) if t0[0] else 0.0


    def log(kind, **kw):
        ev.append(dict(t=now(), kind=kind, **kw))


    tab_names = {}
    for i in range(window.tabs.count()):
        tab_names[i] = window.tabs.tabText(i)


    def on_tab(i):
        pv = window.preview
        if tab_names.get(i) == "Projekt" and not first_proj:
            first_proj.update(t=now(), preparing=pv.is_hud_preparing(), has_frame=_has_frame(), tw=getattr(ctrl, "_preview_target_w", None),
                              th=getattr(ctrl, "_preview_target_h", None))
        log("tab_changed", tab=tab_names.get(i), preview_preparing=pv.is_hud_preparing(),
            preview_has_pixmap=_has_frame(), hud_load_pending=bool(getattr(ctrl, "_hud_load_pending", False)),
            project_ready=bool(ctrl.project_ready))


    def _has_frame():
        pv = window.preview
        try:
            pm = pv.hud_overlay.hud_pixmap if pv.is_using_mpv() else pv.image_label.pixmap()
            return bool(pm is not None and not pm.isNull())
        except Exception:
            return False


    window.tabs.currentChanged.connect(on_tab)
    active_after_switch = [0]
    t_inactive = [None]
    first_proj = {}
    switched = [False]


    def on_prep(state):
        if isinstance(state, dict):
            log("hud_prep", active=state.get("active"), cancelled=state.get("cancelled"),
                stage=state.get("stage_key"), idx=state.get("stage_index"), n=state.get("stage_count"))
            if switched[0] and state.get("active"):
                active_after_switch[0] += 1
            if not state.get("active") and not state.get("cancelled") and t_inactive[0] is None:
                t_inactive[0] = now()


    signals.sig_hud_preparation.connect(on_prep)
    signals.sig_project_load_state.connect(lambda p: log("load_state", state=p.get("state"), ready=p.get("ready")))
    prog = []


    def on_progress(p, t):
        prog.append(p)
        log("progress", pct=p, text=t)


    signals.sig_progress.connect(on_progress)

    # PROBE_FRAME_OUT: save the HUD frame shown when the Project tab opens (render parity checks).
    frame_out = os.environ.get("PROBE_FRAME_OUT")
    last_frame = [None]
    if frame_out:
        def on_frame(img):
            last_frame[0] = img
            log("preview_frame", w=img.width(), h=img.height())
        signals.sig_preview_frame_ready.connect(on_frame)

    t0[0] = time.perf_counter()
    signals.sig_files_selected.emit(videos, "", fit)
    scenario = os.environ.get("PROBE_SCENARIO", "")
    reopen_video = os.environ.get("PROBE_VIDEO2")
    if scenario == "reopen" and reopen_video:
        end = time.monotonic() + float(os.environ.get("PROBE_REOPEN_AFTER", "0.4"))
        while time.monotonic() < end:
            app.processEvents(); time.sleep(0.01)
        ev.append(dict(t=now(), kind="reopen"))
        videos = [reopen_video]
        signals.sig_files_selected.emit(videos, "", "")

    if scenario == "cancel":
        # Cancel the load while it runs: no "ready", no Project tab, no leftover model process.
        end = time.monotonic() + float(os.environ.get("PROBE_REOPEN_AFTER", "0.4"))
        while time.monotonic() < end:
            app.processEvents(); time.sleep(0.01)
        ev.append(dict(t=now(), kind="cancel"))
        window.clear_project()
        end = time.monotonic() + 6.0
        while time.monotonic() < end:
            app.processEvents(); time.sleep(0.01)
        import multiprocessing
        from src import prepared_hud_process
        res = dict(
            scenario="cancel", cancel_after_s=float(os.environ.get("PROBE_REOPEN_AFTER", "0.4")),
            ready_states=sum(1 for e in ev if e["kind"] == "load_state" and e["state"] == "ready"),
            load_states=[e["state"] for e in ev if e["kind"] == "load_state"],
            projekt_tab_changes=sum(1 for e in ev if e["kind"] == "tab_changed" and e["tab"] == "Projekt"),
            current_tab=window.tabs.tabText(window.tabs.currentIndex()),
            project_ready=bool(ctrl.project_ready), hud_load_pending=bool(getattr(ctrl, "_hud_load_pending", False)),
            video_paths=[str(p) for p in ctrl.video_paths],
            warm_model_process=prepared_hud_process._WARM is not None,
            child_processes=[p.name for p in multiprocessing.active_children()],
            hud_data_building=bool((getattr(ctrl, "_hud_data_state", None) or {}).get("building")),
            preview_preparing=window.preview.is_hud_preparing(),
        )
        Path(out_json).write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
        print("DONE", json.dumps(res, default=str), flush=True)
        return

    deadline = time.monotonic() + float(os.environ.get("PROBE_DEADLINE", "240"))
    t_switch = None
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
        cur = window.tabs.tabText(window.tabs.currentIndex())
        if cur == "Projekt" and t_switch is None:
            t_switch = now()
            switched[0] = True
            if frame_out and last_frame[0] is not None:
                # The frame composed during loading = the first one the user sees.
                last_frame[0].save(frame_out)
            while t_inactive[0] is None and time.monotonic() < deadline:
                app.processEvents(); time.sleep(0.01)
            # let the first frame settle, then observe a further window for late overlays
            end = time.monotonic() + 4.0
            while time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
            break

    extra = {}
    if scenario == "tabs" and t_switch is not None:
        prov0 = id(getattr(ctrl, "_prepared_hud_provider", None))
        a0 = active_after_switch[0]
        for _ in range(3):
            for name in ("Rendering", "Projekt"):
                for i in range(window.tabs.count()):
                    if window.tabs.tabText(i) == name:
                        window.tabs.setCurrentIndex(i)
                end = time.monotonic() + 0.8
                while time.monotonic() < end:
                    app.processEvents(); time.sleep(0.01)
        inds = ctrl.layout.get("indicators", {})
        k = next((k for k, v in inds.items() if isinstance(v, dict) and v.get("form") == "compass"), None)
        if k:
            inds[k]["enabled"] = False
            ctrl._render_preview()
            end = time.monotonic() + 1.5
            while time.monotonic() < end:
                app.processEvents(); time.sleep(0.01)
            inds[k]["enabled"] = True
            ctrl._render_preview()
            end = time.monotonic() + 1.5
            while time.monotonic() < end:
                app.processEvents(); time.sleep(0.01)
        extra = dict(provider_same=(prov0 == id(getattr(ctrl, "_prepared_hud_provider", None))),
                     active_snapshots_during_tab_and_indicator_cycles=active_after_switch[0] - a0,
                     compass_key=k)
    if scenario == "reopen":
        extra = dict(final_video_paths=[str(p) for p in ctrl.video_paths],
                     projekt_tab_changes=sum(1 for e in ev if e["kind"] == "tab_changed" and e["tab"] == "Projekt"),
                     ready_states=sum(1 for e in ev if e["kind"] == "load_state" and e["state"] == "ready"))
    res = dict(
        extra=extra, videos=videos, fit=fit, t_switch=t_switch, t_hud_inactive=t_inactive[0], first_projekt_tab=first_proj, target_at_end=[getattr(ctrl,'_preview_target_w',None),getattr(ctrl,'_preview_target_h',None)], phys_rect_at_end=[window.preview.get_physical_video_rect().width(), window.preview.get_physical_video_rect().height()], mpv=bool(window.preview.is_using_mpv()), active_prep_snapshots_after_switch=active_after_switch[0],
        progress_monotonic=all(b >= a for a, b in zip(prog, prog[1:])), progress_max=max(prog) if prog else None,
        overlay_visible_at_end=bool(window.preview._preparing_overlay.isVisible()),
        preview_preparing_at_end=window.preview.is_hud_preparing(),
        frame_at_end=_has_frame(), events=ev,
    )
    Path(out_json).write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    print("DONE", json.dumps({k: v for k, v in res.items() if k != "events"}, default=str), flush=True)
    if t_switch is None or t_inactive[0] is None:
        raise TimeoutError("HUD did not become ready before PROBE_DEADLINE")


def main():
    try:
        _run()
    finally:
        if _probe_window is not None:
            from PySide6.QtCore import QCoreApplication, QEvent, QTimer
            import shiboken6
            print("[HUD PROBE] shutdown begin", flush=True)
            if not _probe_window.close():
                raise RuntimeError("GUI shutdown refused: a worker is still active")
            shiboken6.delete(_probe_window)
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            QTimer.singleShot(0, _probe_app.quit)
            _probe_app.exec()
            print("[HUD PROBE] shutdown complete", flush=True)
        if _probe_appdata:  # the probe's own private AppData (created above), nothing else
            import shutil
            shutil.rmtree(_probe_appdata, ignore_errors=True)


if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    main()
