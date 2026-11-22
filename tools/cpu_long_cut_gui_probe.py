"""P0 CPU live-SHM acceptance probe, fixed 480p / ABR 5M.

usage: cpu_long_cut_gui_probe.py <direct|queue|queue_retry> <encoder> <out.mp4> <result.json> '<original-axis cuts JSON>' video... [--fit FIT]
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
FFPROBE = str(ROOT / "runtime" / "common" / "ffmpeg" / "ffprobe.exe")


def probe(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type,codec_name,nb_frames,duration,r_frame_rate,nb_read_packets",
                          "-count_packets", "-show_entries", "format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True).stdout
    return json.loads(out)


def main():
    args = sys.argv[1:]
    mode, encoder, out_mp4, out_json, cuts_json = args[:5]
    out_mp4 = str(Path(out_mp4).resolve())
    out_json = str(Path(out_json).resolve())
    args = args[5:]
    fit = ""
    if "--fit" in args:
        i = args.index("--fit")
        fit = args[i + 1]
        del args[i:i + 2]
    profile = "balanced"
    if "--profile" in args:
        i = args.index("--profile")
        profile = args[i + 1]
        del args[i:i + 2]
    res_str = "480p"
    if "--resolution" in args:
        i = args.index("--resolution")
        res_str = args[i + 1]
        del args[i:i + 2]
    bitrate_str = "5M"
    if "--bitrate" in args:
        i = args.index("--bitrate")
        bitrate_str = args[i + 1]
        del args[i:i + 2]
    videos = args
    cuts = [tuple(c) for c in json.loads(cuts_json)]

    from src.config_paths import isolate_harness_config
    isolate_harness_config(["--cut-probe"], ROOT)
    private_appdata = tempfile.mkdtemp(prefix="cutprobe_appdata_")
    os.environ["APPDATA"] = private_appdata
    ctrl = None
    ret_code = 1
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        from src.gui.qt.application import AppController
        from src.gui.qt.main_window import MainWindow
        from src.gui.qt.signals import get_signals
    
        app = QApplication.instance() or QApplication(sys.argv)
        ctrl = AppController()
        ctrl._save_current_layout_to_default = lambda *a, **k: None
        window = MainWindow()
        window.set_controller(ctrl)
        window.resize(1600, 1000)
        window.show()
        app.processEvents()
        for name in ("critical", "warning", "information", "question"):
            setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Ok))
        load_tab, render_tab = window._load_tab, window._render_tab
        load_tab._prompt_activity_selection = lambda c: c[0][0]
        load_tab._dynamic_integrations_config["auto_activity_source"] = "none"
        signals = get_signals()
    
        def wait_until(cond, timeout=60.0):
            t = time.monotonic()
            while time.monotonic() - t < timeout:
                app.processEvents()
                if cond():
                    return True
                time.sleep(0.03)
            return bool(cond())
    
        signals.sig_files_selected.emit(videos, "", fit)
        assert wait_until(lambda: window.tabs.tabText(window.tabs.currentIndex()) == "Projekt" and ctrl.project_ready, 240), "load"
        assert wait_until(lambda: ctrl.export_readiness_state()[0] == "ready", 60), ctrl.export_readiness_state()
        duration = float(ctrl.video_duration_s)
        window.tabs.setCurrentWidget(render_tab)
        app.processEvents()
        for _ in range(10):
            app.processEvents()
            time.sleep(0.05)
        idx = render_tab.cmb_encoder.findText(encoder)
        if idx < 0:
            idx = render_tab.cmb_encoder.findData(encoder)
        if idx < 0:
            for i in range(render_tab.cmb_encoder.count()):
                if encoder.lower() in render_tab.cmb_encoder.itemText(i).lower():
                    idx = i
                    break
        assert idx >= 0, [render_tab.cmb_encoder.itemText(i) for i in range(render_tab.cmb_encoder.count())]
        render_tab.cmb_encoder.setCurrentIndex(idx)
        render_tab.cmb_resolution.setCurrentText(res_str)
        render_tab.edit_bitrate.setText(bitrate_str)
        if hasattr(render_tab, "cmb_cpu_profile"):
            p_idx = render_tab.cmb_cpu_profile.findData(profile)
            if p_idx < 0:
                p_idx = render_tab.cmb_cpu_profile.findText(profile)
            if p_idx >= 0:
                render_tab.cmb_cpu_profile.setCurrentIndex(p_idx)
        if hasattr(render_tab, "cmb_generic_profile"):
            gp_idx = render_tab.cmb_generic_profile.findData(profile)
            if gp_idx >= 0:
                render_tab.cmb_generic_profile.setCurrentIndex(gp_idx)
        render_tab.cmb_cpu_rate_mode.setCurrentIndex(0)
        render_tab.edit_output.setText(str(out_mp4))
        if os.path.exists(out_mp4):
            os.unlink(out_mp4)
    
        # Cuts go through the real GUI model: interior cuts + button logic.
        fps = float(ctrl.video_timeline.clips[0].fps)
        for (a, b) in cuts:
            render_tab._in_orig, render_tab._out_orig = float(a), float(b)
            render_tab._in_frame, render_tab._out_frame = int(round(a * fps)), int(round(b * fps))
            render_tab._on_cut_range()
        app.processEvents()
        vt = getattr(ctrl, "video_timeline", None)
        clips_info = [[str(c.path), c.global_start_s, c.global_end_s] for c in (vt.clips if vt else [])]
        result = dict(clips=clips_info, mode=mode, encoder=encoder, duration=duration, cuts_requested=cuts, ctrl_cuts=[list(c) for c in ctrl._cut_regions])
    
        from src.export_ranges import ExportRanges
        exp = ExportRanges.from_removed(ctrl._cut_regions, duration)
        result["expected_kept"] = [list(k) for k in exp.kept()]
        result["expected_duration"] = exp.kept_duration_s()
    
        t0 = time.monotonic()
        if mode == "direct":
            render_tab.btn_render.click()
            assert wait_until(lambda: render_tab._rendering, 30), "render start"
            ok = wait_until(lambda: not render_tab._rendering, 900)
        else:
            render_tab._init_export_queue()
            q = render_tab._export_queue
            render_tab.btn_queue_add.click()
            for _ in range(10):
                app.processEvents()
            assert len(q._jobs) == 1
            job = q._jobs[0]
            result["job_cuts"] = job.options.get("_export_ranges")
            # GUI edit AFTER queueing must not change the job.
            render_tab._on_clear_cuts()
            app.processEvents()
            result["gui_cuts_after_clear"] = [list(c) for c in ctrl._cut_regions]
            if mode == "queue_restart":
                # persisted JSON -> fresh ExportJob options (what a restart reloads)
                import json as _j
                blob = _j.loads(_j.dumps(job.options, default=str))
                from src.export_ranges import restore_from_options
                result["restored_from_json"] = [list(c) for c in restore_from_options(blob)]
            render_tab.btn_queue_start.click()
            ok = wait_until(lambda: job.render_status in ("done", "error", "cancelled") and not render_tab._rendering, 900)
            result["job_status"] = job.render_status
            result["job_error"] = getattr(job, "render_error", "")
            if mode == "queue_retry":
                assert job.render_status == "done", result
                result["first_attempt_probe"] = probe(out_mp4)
                q.requeue_jobs([job.job_id])
                render_tab.btn_queue_start.click()
                assert wait_until(lambda: render_tab._rendering or job.render_status == "rendering", 30)
                ok = wait_until(lambda: job.render_status in ("done", "error", "cancelled") and not render_tab._rendering, 900)
                result["retry_status"] = job.render_status
                out_mp4 = job.output_path
        result["export_wall_s"] = round(time.monotonic() - t0, 2)
        result["finished"] = bool(ok)
        result["output_file"] = str(out_mp4)
        import numpy as np
        provider = getattr(ctrl, "_prepared_hud_export_provider", None)
        if provider is not None and getattr(provider, "frame_index_map", None):
            indices = np.load(provider.frame_index_map)
            wanted = np.array([exp.original_frame(i, fps) for i in range(exp.effective_frame_count(fps))])
            result["hud_index_map_exact"] = bool(np.array_equal(indices, wanted))
            result["hud_source_boundary_indices"] = {str(i): int(indices[i]) for i in
                sorted({0, len(indices)-1} | {j for join in exp.joins() for j in (round(join*fps)-1, round(join*fps))}) if 0 <= i < len(indices)}
        if os.path.exists(out_mp4):
            info = probe(out_mp4)
            result["probe"] = info
            v = next((s for s in info.get("streams", []) if s["codec_type"] == "video"), {})
            a = next((s for s in info.get("streams", []) if s["codec_type"] == "audio"), {})
            result["video_frames"] = int(v.get("nb_read_packets") or 0)
            result["video_dur"] = float(v.get("duration") or 0)
            result["audio_dur"] = float(a.get("duration") or 0) if a else None
            result["format_dur"] = float(info.get("format", {}).get("duration") or 0)
            result["av_delta_s"] = (result["audio_dur"] - result["video_dur"]) if a else None
            Path(out_json).write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
            print("DONE", json.dumps({k: v for k, v in result.items() if k != "probe"}, default=str), flush=True)
            ret_code = 0 if result.get("video_frames") == exp.effective_frame_count(fps) else 1
    finally:
        if 'ctrl' in locals() and hasattr(ctrl, "cleanup_temporary_resources"):
            ctrl.cleanup_temporary_resources()
        try:
            from src.ffmpeg.intel_native_exporter import clear_hud_data_store
            clear_hud_data_store()
        except Exception:
            pass
        if 'private_appdata' in locals() and private_appdata is not None and os.path.isdir(private_appdata):
            try:
                import shutil
                shutil.rmtree(private_appdata)
            except Exception:
                pass
    sys.exit(ret_code)


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    main()
