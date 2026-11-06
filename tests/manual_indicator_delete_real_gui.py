"""Real MainWindow/controller smoke: indicator delete / reset / HUD readiness with missing data.

Run explicitly from the runtime root:

    python tests/manual_indicator_delete_real_gui.py [scenario]

Scenarios (each runs in its own child process with a hard timeout):

* ``synthetic`` - generated 10 s 1080p MP4 + GPX: no FIT, no IMU, Lean and FIT charts ENABLED.
* ``plain``     - generated MP4 only: no GPS, FIT or IMU, Lean and FIT charts ENABLED.
* ``gopro``     - F:/GoPro/2026-10-23/GX010398.MP4 + 2026-10-23_14-56-12.fit (pairing from the app's
                  video_index.json, entry first_video_name=GX010398.MP4); short range export.
* ``dji``       - D:/Comparator/DJI_20261006062240_0005_D.MP4 + garmin/24621925414.fit
                  (video_index.json entry first_video_name=DJI_20261006062240_0005_D.MP4).

The GUI runs on a private copy of def_layout.json (``isolate_harness_config``): the user's layouts,
presets and AppData session are never written.  Evidence: Raporty/INDICATOR_DELETE_BUG/<scenario>.json.
No performance measurement is made here.
"""
from __future__ import annotations

import copy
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
OUT = ROOT / "Raporty" / "INDICATOR_DELETE_BUG"
START = datetime(2026, 10, 1, 10, 0, 0, tzinfo=timezone.utc)
LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", ""))

SCENARIOS = {
    "synthetic": dict(kind="generated", gpx=True, encoders=("amd", "cpu"), range=None, timeout=1000),
    "plain": dict(kind="generated", gpx=False, encoders=("amd", "cpu"), range=None, timeout=1000),
    "gopro": dict(kind="real", video=r"F:\GoPro\2026-10-23\GX010398.MP4",
                  fit=r"F:\GoPro\2026-10-23\2026-10-23_14-56-12.fit",
                  encoders=("amd",), range=(5.0, 7.0), timeout=3000),
    "dji": dict(kind="real", video=r"D:\Comparator\DJI_20261006062240_0005_D.MP4",
                fit=str(LOCALAPPDATA / "SportCamHUD" / "remote_telemetry" / "garmin" / "24621925414.fit"),
                encoders=("amd",), range=(5.0, 7.0), timeout=3600),
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_inputs(tmp: Path, with_gpx: bool) -> tuple[Path, Path | None]:
    from src.runtime_paths import get_ffmpeg_exe
    video = tmp / "SMOKE0001.MP4"
    subprocess.run([
        str(get_ffmpeg_exe()), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=30", "-t", "10",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
        "-metadata", "creation_time=" + START.strftime("%Y-%m-%dT%H:%M:%S.000000Z"),
        str(video),
    ], check=True, timeout=120)
    if not with_gpx:
        return video, None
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


def _remove_own_media_cache(tmp: Path) -> list[str]:
    """Drop only the media-cache entries whose source is a generated MP4 of this harness."""
    if not LOCALAPPDATA:
        return []
    root = LOCALAPPDATA / "SportCamHUD" / "cache" / "media"
    removed = []
    for entry in root.glob("SMOKE0001_*"):
        try:
            meta = json.loads((entry / "metadata.json").read_text(encoding="utf-8"))
        except Exception:
            meta = {}
        src_parent = Path(str(meta.get("source_path", ""))).parent
        if src_parent == tmp or src_parent.name.startswith("telem-indicator-delete-"):
            shutil.rmtree(entry, ignore_errors=True)
            removed.append(entry.name)
    return removed


def inspect_export(mp4: Path, source: Path, huds: dict, boxes: dict, size: tuple, src_offset_s: float,
                   workdir: Path, label: str) -> dict:
    """Does the exported frame contain the HUD of each indicator?

    ``huds`` holds the preview HUD-only RGBA images rendered for the same instant: ``"no_map"`` (layout
    without the map) and, when a map exists, ``"with_map"``.  Inside every indicator box we look at the
    correlation between the (blurred) |export - source| image and the (blurred) HUD alpha mask.  A HUD that
    was composited into the export correlates strongly; a global colour/HDR difference does not.
    """
    from PIL import Image, ImageChops, ImageStat
    from src.runtime_paths import get_ffmpeg_exe
    frames = {}
    for name, f, ts in (("out", mp4, 1.0), ("src", source, src_offset_s + 1.0)):
        png = workdir / f"{name}_frame.png"
        subprocess.run([str(get_ffmpeg_exe()), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{ts:.3f}",
                        "-i", str(f), "-frames:v", "1", "-vf", "scale=1920:1080", str(png)], check=True, timeout=180)
        frames[name] = Image.open(png).convert("RGB")
    out_img, src_img = frames["out"], frames["src"]
    OUT.mkdir(parents=True, exist_ok=True)
    out_img.save(OUT / f"{label}_export_without_map_frame.png")

    def match(hud_rgba: "Image.Image", key: str) -> dict | None:
        import numpy as np
        from PIL import ImageFilter
        x, y, w, h = boxes[key]
        sx, sy = out_img.width / size[0], out_img.height / size[1]
        box = (max(0, int(x * sx)), max(0, int(y * sy)), min(out_img.width, int((x + w) * sx)),
               min(out_img.height, int((y + h) * sy)))
        if box[2] <= box[0] or box[3] <= box[1]:
            return None
        hud = hud_rgba.resize(out_img.size, Image.LANCZOS)
        alpha = hud.getchannel("A").crop(box)
        n = sum(1 for v in alpha.getdata() if v > 200)
        if n < 30:
            return None
        diff = ImageChops.difference(out_img.crop(box), src_img.crop(box)).convert("L")
        blur = ImageFilter.GaussianBlur(2)
        d = np.asarray(diff.filter(blur), dtype=np.float64).ravel()
        m = np.asarray(alpha.filter(blur), dtype=np.float64).ravel()
        corr = float(np.corrcoef(d, m)[0, 1]) if d.std() > 1e-6 and m.std() > 1e-6 else 0.0
        return {"opaque_px": n, "corr": round(corr, 3), "mean_diff": round(float(d.mean()), 2)}

    result = {"others": {}, "map": None}
    for key in boxes:
        if key == "track_map":
            if "with_map" in huds:
                result["map"] = match(huds["with_map"], key)
            continue
        result["others"][key] = match(huds["no_map"], key)
    return result


def run(scenario: str, tmp: Path, ev: dict) -> dict:
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from src.config_paths import isolate_harness_config
    cfg = SCENARIOS[scenario]
    cfg_dir = isolate_harness_config(["--test-indicator-delete"], ROOT)
    ev["private_config"] = str(cfg_dir)
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow

    real = cfg["kind"] == "real"
    fit_path = None
    if real:
        video, gpx = Path(cfg["video"]), None
        fit_path = Path(cfg["fit"])
        if not video.is_file() or not fit_path.is_file():
            raise FileNotFoundError(f"media missing: {video} / {fit_path}")
        ev["media_before"] = {"video_size": video.stat().st_size, "fit_sha": _sha(fit_path)}
    else:
        video, gpx = _make_inputs(tmp, cfg["gpx"])
    def_layout = ROOT / "def_layout.json"
    def_sha = _sha(def_layout)
    app = QApplication.instance() or QApplication(sys.argv)
    ctrl = AppController()
    ctrl._save_current_layout_to_default = lambda *a, **k: None
    window = MainWindow()
    window.set_controller(ctrl)
    window.show()
    tab = window._load_tab
    editor = window._project_tab.property_editor
    rt = window._render_tab
    for name in ("critical", "warning", "information", "question"):
        setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Ok))
    tab._prompt_activity_selection = lambda candidates: candidates[0][0]  # no modal dialog
    tab._dynamic_integrations_config["auto_activity_source"] = "none"
    ev.update({"scenario": scenario, "video": str(video), "fit": str(fit_path) if fit_path else None,
               "gpx": str(gpx) if gpx else None, "steps": []})

    frames: list = []
    ctrl.signals.sig_preview_frame_ready.connect(lambda q: frames.append(q))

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

    def inds() -> dict:
        return ctrl.layout.get("indicators", {})

    def rendered_keys() -> set:
        return set(ctrl.indicator_bboxes.keys())

    def render_now(timeout=40.0) -> bool:
        n = len(frames)
        ctrl._render_preview()
        return wait(lambda: len(frames) > n, timeout)

    def current_data_layout() -> dict:
        from src.ffmpeg.intel_native_exporter import intel_hud_data_layout
        return intel_hud_data_layout(dict(ctrl.layout, cut_regions=list(getattr(ctrl, "_cut_regions", []) or [])))

    def model_matches_layout() -> bool:
        prov = ctrl._prepared_hud_provider
        return prov is not None and getattr(prov, "data_layout", None) == current_data_layout()

    def readiness() -> str:
        return ctrl.export_readiness_state()[0]

    def settle(timeout=300.0) -> bool:
        """HUD model rebuilt for the current layout, then a fresh preview frame."""
        ok = wait(lambda: readiness() == "ready" and model_matches_layout()
                  and not (getattr(ctrl, "_hud_data_state", None) or {}).get("building"), timeout)
        render_now(30)
        wait(lambda: False, 0.4)
        render_now(30)
        return ok

    def wait_rendered(expected: set, timeout=300.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            settle(max(5.0, deadline - time.monotonic()))
            if rendered_keys() == expected:
                return True
        return rendered_keys() == expected

    def hud_pixels() -> int:
        from PIL import Image, ImageChops
        q = frames[-1]
        w, h = q.width(), q.height()
        img = Image.frombuffer("RGBA", (w, h), bytes(q.constBits())[: w * h * 4], "raw", "RGBA", 0, 1)
        base = ctrl.src_img.convert("RGBA")
        if base.size != img.size:
            base = base.resize(img.size)
        diff = ImageChops.difference(img, base).convert("L").point(lambda v: 255 if v else 0)
        return sum(1 for v in diff.getdata() if v)

    def delete_via_button(key: str) -> None:
        ctrl._on_stream_clicked(key)  # selects the indicator -> property editor shows it
        wait(lambda: editor._current_key == key, 10)
        editor.delete_btn.click()  # the real "Usuń" button
        app.processEvents()

    def others_unchanged(before: dict, removed: str) -> tuple[bool, list]:
        bad = [k for k, v in before.items() if k != removed and inds().get(k) != v]
        return (not bad and set(inds()) == set(before) - {removed}), bad

    def ready_for(generation):
        return (not getattr(ctrl, "_project_loading", True) and ctrl.project_ready
                and ctrl._project_load_generation > generation)

    def do_export(out_path: Path, encoder: str) -> tuple[bool, int, list]:
        idx = rt.cmb_encoder.findText(encoder)
        if idx < 0:
            return False, 0, [f"encoder {encoder} not available"]
        rt.cmb_encoder.setCurrentIndex(idx)
        rt.edit_output.setText(str(out_path))
        wait(lambda: readiness() == "ready", 300)  # the backend is a map-tile consumer too
        done: list = []
        errors: list = []
        h1 = lambda stats, output: done.append(output)  # noqa: E731
        h2 = lambda m: errors.append(str(m).splitlines()[0] if m else "")  # noqa: E731
        ctrl.signals.sig_render_finished.connect(h1)
        ctrl.signals.sig_error.connect(h2)
        try:
            settle()
            rt.btn_render.click()
            wait(lambda: bool(done) or bool(errors), 900)
            wait(lambda: not rt._rendering, 120)
        finally:
            ctrl.signals.sig_render_finished.disconnect(h1)
            ctrl.signals.sig_error.disconnect(h2)
        size = out_path.stat().st_size if out_path.exists() else 0
        return (bool(done) and size > 10_000 and not errors), size, errors[:2]

    def load_project() -> bool:
        gen = ctrl._project_load_generation
        tab.btn_load.click()
        return wait(lambda: ready_for(gen), 900)

    def availability_report() -> dict:
        avail = ctrl.layout.get("_indicator_availability", {})
        out = {}
        for k, c in inds().items():
            if c.get("form") == "lean" or k == "lean_indicator" or (c.get("form") == "chart" and k.startswith("fit_")):
                out[k] = dict(enabled=c.get("enabled", True), available=avail.get(k))
        return out

    orig_save, orig_open = QFileDialog.getSaveFileName, QFileDialog.getOpenFileName

    def preset_save(path: Path) -> dict:
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(path), ""))
        try:
            ctrl._on_save_preset()
        finally:
            QFileDialog.getSaveFileName = orig_save
        return json.loads(path.read_text(encoding="utf-8"))

    def preset_load(path: Path) -> None:
        QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(path), ""))
        try:
            ctrl._on_load_preset()
        finally:
            QFileDialog.getOpenFileName = orig_open

    try:
        # ── 1) Load ────────────────────────────────────────────────────────────────
        if real:
            tab.set_video_paths([str(video)], start_search=False)
            QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(fit_path), ""))
            try:
                tab._select_telemetry()
            finally:
                QFileDialog.getOpenFileName = orig_open
        else:
            tab.set_video_paths([str(video)], start_search=True)
            if gpx is not None:
                wait(lambda: tab._gpx_path == str(gpx), 30)
        loaded = load_project()
        step("project_loaded", loaded and bool(inds()), indicators=len(inds()),
             map_in_layout="track_map" in inds(), has_fit=bool(getattr(ctrl.telemetry, "fit_data", None)),
             has_imu=bool(ctrl.telemetry.has_imu_arrays()))

        # ── 2) Baseline: HUD drawn while missing-data indicators are ENABLED ──────────
        ok_ready = wait(lambda: readiness() == "ready" and ctrl._prepared_hud_provider is not None, 900)
        settle()
        base_rendered = rendered_keys()
        base_boxes = {k: tuple(v) for k, v in ctrl.indicator_bboxes.items()}
        base_size = ctrl.src_img.size
        base_px = hud_pixels() if frames else -1
        has_map = "track_map" in base_rendered
        avail_report = availability_report()
        ev["availability_report"] = avail_report
        unavailable_enabled = sorted(k for k, v in avail_report.items() if v["enabled"] and v["available"] is False)
        ev["enabled_but_unavailable"] = unavailable_enabled
        step("baseline_ready_and_hud_drawn",
             ok_ready and base_px > 0 and readiness() == "ready" and not (set(unavailable_enabled) & base_rendered),
             readiness=list(ctrl.export_readiness_state()), rendered=sorted(base_rendered), hud_pixels=base_px,
             enabled_but_unavailable=unavailable_enabled)
        ev["baseline_rendered"] = sorted(base_rendered)
        preset_full = tmp / "baseline_preset_copy.json"
        baseline_keys = set(preset_save(preset_full)["indicators"])

        t_probe = (cfg["range"][0] if cfg["range"] else 0.0) + 1.0  # global time shown by export frame @1 s

        def capture_hud(t: float):
            """HUD-only RGBA preview (mpv mode: the preview image is the bare HUD) at global time t."""
            from PIL import Image
            n = len(frames)
            ctrl._render_preview(t)
            wait(lambda: len(frames) > n, 60)
            wait(lambda: False, 0.5)
            n2 = len(frames)
            ctrl._render_preview(t)
            wait(lambda: len(frames) > n2, 60)
            q = frames[-1]
            w, h = q.width(), q.height()
            return Image.frombuffer("RGBA", (w, h), bytes(q.constBits())[: w * h * 4], "raw", "RGBA", 0, 1).copy()

        ev["preview_is_hud_only_mpv"] = bool(ctrl.is_using_mpv())
        hud_with_map = capture_hud(t_probe) if has_map else None

        # ── 3) Delete the map only (real button) ───────────────────────────────────
        if has_map:
            non_map_rendered = base_rendered - {"track_map"}
            before = copy.deepcopy(inds())
            delete_via_button("track_map")
            model_ok, bad = others_unchanged(before, "track_map")
            step("map_removed_from_model_only", model_ok, changed_others=bad)
            drawn = wait_rendered(non_map_rendered)
            step("preview_keeps_other_indicators", drawn, rendered=sorted(rendered_keys()),
                 missing=sorted(non_map_rendered - rendered_keys()), extra=sorted(rendered_keys() - non_map_rendered))
            step("hud_model_matches_layout_after_delete", model_matches_layout() and readiness() == "ready")
        else:
            non_map_rendered = set(base_rendered)
            step("no_map_in_this_scenario", True, note="track_map is not drawn (no GPS source)")
        after_delete = copy.deepcopy(inds())

        # ── 4) Tabs ─────────────────────────────────────────────────────────────────
        for idx in (1, 2, 0):
            window.tabs.setCurrentIndex(idx)
            wait(lambda: False, 0.4)
        settle()
        step("tab_switch_keeps_hud", rendered_keys() == non_map_rendered and inds() == after_delete,
             rendered=sorted(rendered_keys()))

        # ── 5) Preset round trip (temp file) + session save + reopen ───────────────
        preset_tmp = tmp / "preset_after_delete.json"
        saved = preset_save(preset_tmp)
        step("preset_saved", set(saved["indicators"]) == set(inds())
             and (not has_map or "track_map" not in saved["indicators"]), saved=len(saved["indicators"]))
        preset_load(preset_tmp)
        settle()
        step("preset_loaded_back", set(inds()) == set(after_delete) and rendered_keys() == non_map_rendered,
             rendered=sorted(rendered_keys()))
        ctrl._save_session_layout()
        sess = json.loads(ctrl.get_session_layout_path().read_text(encoding="utf-8"))
        step("session_saved", set(sess["indicators"]) == set(inds()), saved=len(sess["indicators"]))
        snapshot = copy.deepcopy(inds())
        reloaded = load_project()
        wait(lambda: readiness() == "ready", 900)
        settle()
        step("reopen_keeps_state", reloaded and set(inds()) == set(snapshot) and rendered_keys() == non_map_rendered,
             indicators=len(inds()), rendered=sorted(rendered_keys()))

        # ── 6) Short real export without the map ────────────────────────────────────
        out_mp4 = tmp / "export_without_map.mp4"
        huds = {"no_map": capture_hud(t_probe)}
        if hud_with_map is not None:
            huds["with_map"] = hud_with_map
        if cfg["range"]:
            rt._in_orig, rt._out_orig = cfg["range"]
            rt._ensure_range_applied()
            rt._update_inout_labels()
            settle()
        attempts = {}
        for enc in cfg["encoders"]:
            ok, size, errs = do_export(out_mp4, enc)
            attempts[enc] = dict(ok=ok, size=size, errors=errs)
            if ok:
                break
            out_mp4.unlink(missing_ok=True)
        ev["export_attempts"] = attempts
        used = next((e for e, a in attempts.items() if a["ok"]), None)
        step("export_finished", used is not None, used_encoder=used, attempts=attempts)
        if used:
            offset = cfg["range"][0] if cfg["range"] else 0.0
            res = inspect_export(out_mp4, video, huds, base_boxes, base_size, offset, tmp, scenario)
            ev["export_check"] = res
            judged = {k: v for k, v in res["others"].items() if v is not None}
            present = {k: v["corr"] > 0.35 for k, v in judged.items()}
            map_res = res["map"]
            map_absent = (map_res is None) or map_res["corr"] < 0.2
            step("export_has_other_indicators_no_map", bool(judged) and all(present.values()) and map_absent,
                 judged=len(judged), absent_from_export=sorted(k for k, ok in present.items() if not ok),
                 unjudged=sorted(k for k, v in res["others"].items() if v is None), others=res["others"], map=map_res)
        if cfg["range"]:
            rt._clear_range()
            settle()

        # ── 7) Reset after the map was deleted ──────────────────────────────────────
        ctrl._on_reset_layout()
        app.processEvents()
        ok = wait_rendered(set())
        step("reset_after_map_delete", ok and not inds() and model_matches_layout() and readiness() == "ready",
             indicators=len(inds()), rendered=sorted(rendered_keys()), model_matches=model_matches_layout(),
             readiness=list(ctrl.export_readiness_state()))
        ctrl._save_session_layout()
        sess = json.loads(ctrl.get_session_layout_path().read_text(encoding="utf-8"))
        reloaded = load_project()
        wait(lambda: readiness() == "ready", 900)
        settle()
        # Loading a project with a FIT re-registers its fields as DISABLED fit_*_text entries (by design);
        # anything else, or any enabled entry, would be a stale/resurrected indicator.
        stray = sorted(k for k, c in inds().items() if not (k.startswith("fit_") and c.get("enabled") is False))
        step("reset_session_saved_and_reopen", not sess["indicators"] and reloaded and not stray
             and rendered_keys() == set(), saved=len(sess["indicators"]), indicators_after_reopen=len(inds()),
             stray=stray, registered_disabled_fit_fields=len(inds()) - len(stray))

        # ── 8) Restore the baseline from the (temp) preset copy ────────────────────
        preset_load(preset_full)
        ok = wait_rendered(base_rendered)
        step("baseline_restored_from_preset", ok and set(inds()) == baseline_keys and model_matches_layout(),
             rendered=sorted(rendered_keys()), missing=sorted(base_rendered - rendered_keys()))

        # ── 9) Delete several, add some, then reset ────────────────────────────────
        victims = [k for k in sorted(base_rendered) if k != "track_map"][:3]
        for key in victims:
            before = copy.deepcopy(inds())
            expected = rendered_keys() - {key}
            delete_via_button(key)
            model_ok, bad = others_unchanged(before, key)
            drawn = wait_rendered(expected)
            step(f"delete_{key}", model_ok and drawn, changed_others=bad, rendered=sorted(rendered_keys()))
        for key in victims[:2]:  # add two back, delete one again
            ctrl._on_stream_clicked(key)
            app.processEvents()
        if victims:
            wait_rendered(set(base_rendered) - ({victims[2]} if len(victims) > 2 else set()))
            step("readded_some", all(k in inds() for k in victims[:2]), rendered=sorted(rendered_keys()))
            delete_via_button(victims[0])
        ctrl._on_reset_layout()
        ok = wait_rendered(set())
        step("reset_after_add_delete", ok and not inds() and model_matches_layout() and readiness() == "ready",
             indicators=len(inds()), rendered=sorted(rendered_keys()))

        # ── 10) Stale asynchronous preparation after a layout change ───────────────
        preset_load(preset_full)
        wait_rendered(base_rendered)
        target = "track_map" if has_map else (victims[0] if victims else None)
        if target:
            delete_via_button(target)
            app.processEvents()
            building = bool((getattr(ctrl, "_hud_data_state", None) or {}).get("building"))
            ctrl._on_reset_layout()  # layout changes again while the previous build may still run
            ok = wait_rendered(set())
            wait(lambda: False, 3.0)
            render_now(30)
            step("stale_prepare_dropped_after_reset", ok and rendered_keys() == set() and not inds()
                 and model_matches_layout(), building_seen=building, rendered=sorted(rendered_keys()),
                 indicators=len(inds()))
            preset_load(preset_full)
            wait_rendered(base_rendered)
            delete_via_button(target)
            app.processEvents()
            ctrl._on_stream_clicked(target)  # re-add while the delete's rebuild is running
            app.processEvents()
            ok = wait_rendered(base_rendered)
            step("delete_then_readd_during_prepare", ok and model_matches_layout(), rendered=sorted(rendered_keys()))

        step("def_layout_untouched", def_sha == _sha(def_layout))
        if real:
            step("media_untouched", ev["media_before"]["video_size"] == video.stat().st_size
                 and ev["media_before"]["fit_sha"] == _sha(fit_path))
    finally:
        # Default: no teardown (throwaway child, exits via os._exit).  HARNESS_TEARDOWN=1 exercises
        # clear_project/close, with faulthandler printing the stack of a native crash.
        if os.environ.get("HARNESS_TEARDOWN") == "1":
            try:
                ctrl.clear_project()
            except Exception as exc:
                ev["clear_error"] = str(exc)
            window.close()
            app.processEvents()
    return ev


def _child(scenario: str, tmp: Path) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ev: dict = {}
    import faulthandler
    faulthandler.dump_traceback_later(SCENARIOS[scenario]["timeout"] - 30, exit=False)
    try:
        run(scenario, tmp, ev)
        ev["result"] = "PASS" if ev.get("steps") and all(s["ok"] for s in ev["steps"]) else "FAIL"
    except BaseException as exc:  # noqa: BLE001
        import traceback
        ev["result"] = "FAIL"
        ev["error"] = f"{type(exc).__name__}: {exc}"
        ev["traceback"] = traceback.format_exc()
    (OUT / f"{scenario}.child.json").write_text(
        json.dumps(ev, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    sys.stdout.flush()
    os._exit(0 if ev["result"] == "PASS" else 1)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    OUT.mkdir(parents=True, exist_ok=True)
    if len(sys.argv) == 4 and sys.argv[1] == "--child":
        return _child(sys.argv[2], Path(sys.argv[3]))
    scenario = sys.argv[1] if len(sys.argv) > 1 else "synthetic"
    if scenario not in SCENARIOS:
        print(f"unknown scenario {scenario}; choose from {sorted(SCENARIOS)}")
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="telem-indicator-delete-"))
    child_json = OUT / f"{scenario}.child.json"
    child_json.unlink(missing_ok=True)
    ev: dict = {"tmp": str(tmp)}
    try:
        proc = subprocess.run([sys.executable, "-u", __file__, "--child", scenario, str(tmp)],
                              timeout=SCENARIOS[scenario]["timeout"])
        ev["child_exit_code"] = proc.returncode
    except subprocess.TimeoutExpired:
        ev["child_exit_code"] = "timeout"
    finally:
        if child_json.exists():
            ev.update(json.loads(child_json.read_text(encoding="utf-8")))
            child_json.unlink()
        # With hardware decode/encode DLLs loaded the throwaway child can die with an access violation
        # (0xC0000005) inside os._exit() AFTER it wrote its verdict; the verdict itself is authoritative.
        if ev.get("child_exit_code") == 3221225477 and ev.get("result") in ("PASS", "FAIL"):
            ev["exit_crash_after_verdict"] = True
        elif ev.get("child_exit_code") != 0:
            ev["result"] = "FAIL"
        if SCENARIOS[scenario]["kind"] == "generated":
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
        (OUT / f"{scenario}.json").write_text(
            json.dumps(ev, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        print(f"REAL_GUI[{scenario}]=" + str(ev.get("result")), "tmp_removed=" + str(ev["tmp_removed"]), flush=True)
    return 0 if ev.get("result") == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
