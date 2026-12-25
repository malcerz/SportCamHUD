"""Real-window cut export probe.

usage: cut_export_probe.py <direct|queue|queue_restart> <encoder> <out.mp4> <result.json> '<cuts-json [[s,e],...] on project axis>' video... [--fit FIT]

optional (all default to the previous behaviour):
  --userdata DIR          isolate APPDATA and LOCALAPPDATA below DIR (session layout, queue, preferences)
  --combo WIDGET=DATA     select an item of a render-tab combo by its data, e.g. cmb_nvidia_backend=native_d3d11
  --start-frame N / --max-frames N   export a short range (frames of the exported, i.e. cut, timeline)
  --then-cuts JSON --then-out MP4    direct mode: afterwards replace the cuts and export again (re-export)
  --cancel-after-frames N queue modes: cancel on native encoded progress, then use --then-cuts/--then-out
  --cancel-in-segment K   queue mode, NVIDIA Native cut plan: cancel through the GUI once segment K (1-based)
                          has started encoding, then requeue the same job and export it again (P10.48)
  --timeout S             per-export time limit (default 900)
  --no-export             load project and render tab, then perform normal shutdown
"""
import faulthandler
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# libmpv's LuaJIT unwinds its script errors with SEH exceptions (0xE24C4Axx, first-chance, handled inside
# libmpv). faulthandler reports each one as "Windows fatal exception" and, in all-threads mode
# (python -X faulthandler), walks the frames of every Python thread from mpv's Lua thread while those threads
# keep running: measured 0xC0000005 inside that dump, killing an otherwise healthy run. Current-thread-only
# keeps the traceback of a real crash and never reads another thread's frames. Do not run this probe with
# -X faulthandler.
faulthandler.enable(all_threads=False)

ROOT = Path(os.environ.get("PROBE_ROOT") or Path(__file__).resolve().parents[1])  # PROBE_ROOT: an unpacked package
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
try:
    from src.ffmpeg.generic_d3d11 import load_generic_dll
    load_generic_dll()
except Exception as _preload_exc:
    print(f"[PROBE] load_generic_dll preload notice: {_preload_exc}", flush=True)
FFPROBE = str(ROOT / "runtime" / "common" / "ffmpeg" / "ffprobe.exe")


def probe(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type,codec_name,nb_frames,duration,r_frame_rate,nb_read_packets",
                          "-count_packets", "-show_entries", "format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True).stdout
    return json.loads(out)


def main():
    args = sys.argv[1:]
    mode, encoder, out_mp4, out_json, cuts_json = args[:5]
    args = args[5:]
    fit = ""
    if "--fit" in args:
        i = args.index("--fit")
        fit = args[i + 1]
        del args[i:i + 2]
    def take(flag, default=None, repeat=False):
        found = []
        while flag in args:
            i = args.index(flag)
            found.append(args[i + 1])
            del args[i:i + 2]
        return found if repeat else (found[-1] if found else default)

    userdata = take("--userdata")
    combos = [c.split("=", 1) for c in take("--combo", repeat=True)]
    start_frame, max_frames = take("--start-frame"), take("--max-frames")
    then_cuts, then_out = take("--then-cuts"), take("--then-out")
    timeout_s = float(take("--timeout", 900))
    cancel_after = take("--cancel-after-frames")
    if cancel_after is not None:
        cancel_after = int(cancel_after)
        assert mode in ("queue", "queue_restart") and then_cuts and then_out
        assert 15 <= cancel_after <= 30 and max_frames and int(max_frames) <= 120
        assert len(json.loads(then_cuts)) == 1, "lifecycle probe requires one A/B cut"
        for path in (out_mp4, then_out):
            assert not Path(path).exists(), f"refusing to overwrite lifecycle output: {path}"
        import threading

    cancel_segment = take("--cancel-in-segment")
    segment_starts = []                      # (segment number, monotonic time) of NVIDIA Native cut segments
    if cancel_segment is not None:
        cancel_segment = int(cancel_segment)
        assert mode == "queue" and cancel_segment >= 2 and cancel_after is None
        import src.ffmpeg.nvidia_native_exporter as _nv_exporter
        _real_loader = _nv_exporter.load_native_pipeline

        class _SegmentSpy:
            """Pass-through view of the NVIDIA DLL recording each set_video_sequence call: call 1 opens segment 1
            (before StartExport), call K opens segment K after segment K-1 was decoded."""

            def __init__(self, dll):
                self._dll = dll

            def __getattr__(self, name):
                attr = getattr(self._dll, name)
                if name != "sc_h_nvenc_set_video_sequence":
                    return attr

                def set_video_sequence(*a):
                    ok = attr(*a)
                    segment_starts.append((len(segment_starts) + 1, time.monotonic()))
                    return ok
                return set_video_sequence

        _nv_exporter.load_native_pipeline = lambda *a, **k: _SegmentSpy(_real_loader(*a, **k))

    no_export = "--no-export" in args
    if no_export:
        args.remove("--no-export")
    layout_file = take("--layout-file")
    layout_sets = take("--layout-set", repeat=True)
    videos = args
    cuts = [tuple(c) for c in json.loads(cuts_json)]

    from src.config_paths import isolate_harness_config
    isolate_harness_config(["--cut-probe"], ROOT)
    private_appdata = None
    if userdata:
        # The session layout lives in LOCALAPPDATA: keep the user's real one untouched.
        import shutil
        real_local = os.environ.get("LOCALAPPDATA", "")
        root = Path(userdata).resolve()
        for name in ("appdata", "localappdata"):
            (root / name).mkdir(parents=True, exist_ok=True)
        fonts_src = Path(real_local) / "Microsoft" / "Windows" / "Fonts"
        fonts_dst = root / "localappdata" / "Microsoft" / "Windows" / "Fonts"
        if fonts_src.is_dir() and not fonts_dst.exists():
            shutil.copytree(fonts_src, fonts_dst)
        os.environ.setdefault("TELEM_REAL_LOCALAPPDATA", real_local)
        os.environ["APPDATA"] = str(root / "appdata")
        os.environ["LOCALAPPDATA"] = str(root / "localappdata")
    else:
        private_appdata = tempfile.mkdtemp(prefix="cutprobe_appdata_")
        os.environ["APPDATA"] = private_appdata
    from PySide6.QtWidgets import QApplication, QMessageBox
    from src.gui.qt.application import AppController
    from src.gui.qt.main_window import MainWindow
    from src.gui.qt.signals import get_signals

    app = QApplication.instance() or QApplication(sys.argv)
    ctrl = AppController()
    ctrl._save_current_layout_to_default = lambda *a, **k: None
    window = MainWindow()
    window.set_controller(ctrl)
    try:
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
        if layout_file:
            ctrl.layout = json.loads(Path(layout_file).read_text(encoding="utf-8-sig"))
            ctrl.layout_mgr.layout = ctrl.layout
            ctrl._commit_indicator_set_change("cut_probe_layout_file")
            assert wait_until(lambda: ctrl.export_readiness_state()[0] == "ready", 300), ctrl.export_readiness_state()
        for spec in layout_sets:
            # --layout-set indicator.field=json : change one indicator property for this run only
            target, raw = spec.split("=", 1)
            ind, field = target.split(".", 1)
            try:
                ctrl.layout["indicators"][ind][field] = json.loads(raw)
            except ValueError:
                ctrl.layout["indicators"][ind][field] = raw
        if layout_sets:
            ctrl.layout_mgr.layout = ctrl.layout
            ctrl._commit_indicator_set_change("cut_probe_layout_set")
            assert wait_until(lambda: ctrl.export_readiness_state()[0] == "ready", 300), ctrl.export_readiness_state()
        duration = float(ctrl.video_duration_s)
        window.tabs.setCurrentWidget(render_tab)
        app.processEvents()
        for _ in range(10):
            app.processEvents()
            time.sleep(0.05)
        idx = render_tab.cmb_encoder.findText(encoder)
        assert idx >= 0, [render_tab.cmb_encoder.itemText(i) for i in range(render_tab.cmb_encoder.count())]
        render_tab.cmb_encoder.setCurrentIndex(idx)
        for widget, data in combos:
            combo = getattr(render_tab, widget)
            ci = combo.findData(data)
            assert ci >= 0, (widget, data, [combo.itemData(i) for i in range(combo.count())])
            combo.setCurrentIndex(ci)
            app.processEvents()
        if cancel_after is not None:
            render_tab.chk_qp_analysis.setChecked(False)
        render_tab.edit_output.setText(str(out_mp4))
        if os.path.exists(out_mp4):
            os.unlink(out_mp4)
        if start_frame is not None or max_frames is not None:
            _real_start_render = render_tab._start_render

            def _ranged_start_render(options, job=None):
                if start_frame is not None:
                    options["start_frame"] = int(start_frame)
                if max_frames is not None:
                    options["max_frames"] = int(max_frames)
                    # Intel/AMD Native exporters read the frame limit from SC_H_MAX_FRAMES (fallback TELEM_MAX_FRAMES).
                    os.environ["SC_H_MAX_FRAMES"] = str(int(max_frames))
                return _real_start_render(options, job)

            render_tab._start_render = _ranged_start_render
        finished = []
        signals.sig_render_finished.connect(lambda stats, output: finished.append((dict(stats) if isinstance(stats, dict) else stats, str(output))))
        errors = []
        signals.sig_error.connect(lambda msg: errors.append(str(msg)))

        def hud_view_info():
            base = getattr(ctrl, "_prepared_hud_provider", None)
            view = getattr(ctrl, "_prepared_hud_export_provider", None) or base
            return dict(provider_frames=int(getattr(base, "frames", 0) or 0), export_frames=int(getattr(view, "frames", 0) or 0),
                        is_cut_view=bool(getattr(view, "frame_index_map", None)),
                        export_cut_regions=[list(c) for c in (getattr(view, "export_cut_regions", None) or [])],
                        native_states_path=str(getattr(view, "native_states_path", "")))

        def hud_mapping_evidence():
            """Read the actual prepared export view, not a reconstructed timeline."""
            import numpy as np
            from src.prepared_native_hud import native_states
            base = ctrl._prepared_hud_provider
            view = getattr(ctrl, "_prepared_hud_export_provider", None) or base
            count = min(int(max_frames or 120), view.frames)
            mapping = (np.load(view.frame_index_map)[:count].tolist()
                       if getattr(view, "frame_index_map", None) else list(range(count)))
            samples = []
            for i in range(count):
                source = int(mapping[i])
                actual, original = native_states(view, i, 1)[0], native_states(base, source, 1)[0]
                fields = ("speed_kmh", "heart_rate_bpm", "cadence_rpm", "power_w", "garmin_battery_pct",
                          "map_latitude", "map_longitude", "time_display_time", "elapsed_sec")
                values = {k: getattr(actual, k) for k in fields}
                expected = {k: getattr(original, k) for k in fields}
                assert values == expected, (i, source, values, expected)
                samples.append(dict(output_frame=i, source_frame=source, values=values,
                                    target_dt=str(view.frame(i)["target_dt"]),
                                    source_target_dt=str(base.frame(source)["target_dt"])))
                assert samples[-1]["target_dt"] == samples[-1]["source_target_dt"]
            return dict(source_indices=mapping, native_state_samples=samples, matched=True)

        def pipeline_end_evidence(process, writers):
            for writer in writers:
                writer.join(timeout=2.0)
            worker = getattr(ctrl, "render_worker_thread", None)
            if worker is not None:
                worker.join(timeout=2.0)
            return dict(native_closed=process._closed, mux_pid=process.pid,
                        mux_returncode=process._mux.poll(),
                        writer_threads=[dict(name=w.name, ident=w.ident, alive=w.is_alive()) for w in writers],
                        render_worker_alive=bool(worker and worker.is_alive()), frames_in=process.frames_in)

        def probe_into(target, path):
            if not os.path.exists(path):
                return
            info = probe(path)
            target["probe"] = info
            v = next((s for s in info.get("streams", []) if s["codec_type"] == "video"), {})
            a = next((s for s in info.get("streams", []) if s["codec_type"] == "audio"), {})
            target["video_frames"] = int(v.get("nb_read_packets") or 0)
            target["video_dur"] = float(v.get("duration") or 0)
            target["audio_dur"] = float(a.get("duration") or 0) if a else None
            target["format_dur"] = float(info["format"]["duration"])
            target["av_delta_s"] = (target["audio_dur"] - target["video_dur"]) if a else None

        # Cuts go through the real GUI model: interior cuts + button logic.
        fps = float(getattr(ctrl, "video_fps", 0) or 30.0)
        for (a, b) in cuts:
            render_tab._in_orig, render_tab._out_orig = float(a), float(b)
            render_tab._in_frame, render_tab._out_frame = int(round(a * fps)), int(round(b * fps))
            render_tab._on_cut_range()
        app.processEvents()
        vt = getattr(ctrl, "video_timeline", None)
        clips_info = [[str(c.path), c.global_start_s, c.global_end_s] for c in (vt.clips if vt else [])]
        result = dict(clips=clips_info, mode=mode, encoder=encoder, duration=duration, cuts_requested=cuts, ctrl_cuts=[list(c) for c in ctrl._cut_regions])

        import hashlib
        result["effective_layout_sha256"] = hashlib.sha256(
            json.dumps(ctrl.layout, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        from src.export_ranges import ExportRanges
        exp = ExportRanges.from_removed(ctrl._cut_regions, duration)
        result["expected_kept"] = [list(k) for k in exp.kept()]
        result["expected_duration"] = exp.kept_duration_s()

        t0 = time.monotonic()
        if no_export:
            print("NO_EXPORT render tab ready", flush=True)
            return
        if mode == "direct":
            render_tab.btn_render.click()
            assert wait_until(lambda: render_tab._rendering, 30), "render start"
            ok = wait_until(lambda: not render_tab._rendering, timeout_s)
            result["hud_view"] = hud_view_info()
            if then_cuts and then_out:
                # Re-export after the cuts changed: the HUD view of the first export must not be reused.
                for _ in range(20):
                    app.processEvents()
                    time.sleep(0.02)
                result["first"] = dict(finished=bool(ok), wall_s=round(time.monotonic() - t0, 2),
                                       render_stats=[f[0] for f in finished], errors=list(errors))
                probe_into(result["first"], out_mp4)
                render_tab._on_clear_cuts()
                app.processEvents()
                for (a, b) in [tuple(c) for c in json.loads(then_cuts)]:
                    render_tab._in_orig, render_tab._out_orig = float(a), float(b)
                    render_tab._in_frame, render_tab._out_frame = int(round(a * fps)), int(round(b * fps))
                    render_tab._on_cut_range()
                app.processEvents()
                result["then_ctrl_cuts"] = [list(c) for c in ctrl._cut_regions]
                then_exp = ExportRanges.from_removed(ctrl._cut_regions, duration)
                result["then_expected_kept"] = [list(k) for k in then_exp.kept()]
                result["then_expected_duration"] = then_exp.kept_duration_s()
                if os.path.exists(then_out):
                    os.unlink(then_out)
                render_tab.edit_output.setText(str(then_out))
                del finished[:]
                del errors[:]
                t0 = time.monotonic()
                render_tab.btn_render.click()
                assert wait_until(lambda: render_tab._rendering, 30), "re-export start"
                ok = wait_until(lambda: not render_tab._rendering, timeout_s)
                result["then_hud_view"] = hud_view_info()
                result["then"] = dict(finished=bool(ok), wall_s=round(time.monotonic() - t0, 2))
                probe_into(result["then"], then_out)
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
            for _ in range(5):
                app.processEvents()
            # P10.53A: starting the queue keeps the user on the Rendering tab.
            result["tab_after_queue_start"] = window.tabs.tabText(window.tabs.currentIndex())
            if cancel_segment is not None:
                out_dir = Path(job.output_path).parent
                before = {p.name for p in out_dir.iterdir()}
                assert wait_until(lambda: any(s >= cancel_segment for s, _ in segment_starts)
                                  or job.render_status in ("done", "error", "cancelled"), timeout_s), "segment start"
                assert any(s >= cancel_segment for s, _ in segment_starts), \
                    f"job ended ({job.render_status}) before segment {cancel_segment} started: {segment_starts}"
                wait_until(lambda: False, 0.12)          # let segment K encode a few frames before cancelling
                render_tab.btn_cancel.click()
                t_cancel = time.monotonic()
                assert wait_until(lambda: job.render_status in ("cancelled", "error", "done")
                                  and not render_tab._rendering, timeout_s), "cancel did not finish"
                for _ in range(20):
                    app.processEvents()
                    time.sleep(0.02)
                result["cancel"] = dict(
                    segment=cancel_segment, segments_started=[s for s, _ in segment_starts],
                    segment_started_before_cancel_s=round(t_cancel - max(t for s, t in segment_starts
                                                                         if s == cancel_segment), 3),
                    status=job.render_status, error=getattr(job, "render_error", ""),
                    finished_signals=len(finished), output_exists=Path(job.output_path).exists(),
                    new_files_in_output_dir=sorted({p.name for p in out_dir.iterdir()} - before),
                    errors=list(errors))
                assert job.render_status == "cancelled", result["cancel"]
                assert not finished and not result["cancel"]["output_exists"], result["cancel"]
                del errors[:]
                segment_starts.clear()
                # Retry: the same queued job (same immutable cut snapshot), same application and queue.
                assert q.requeue_job(job.job_id), "requeue refused"
                t0 = time.monotonic()
                if job.render_status == "queued" and not render_tab._rendering:
                    render_tab.btn_queue_start.click()
                ok = wait_until(lambda: job.render_status in ("done", "error", "cancelled")
                                and not render_tab._rendering and bool(finished), timeout_s)
                result["retry"] = dict(status=job.render_status, error=getattr(job, "render_error", ""),
                                       segments_started=[s for s, _ in segment_starts],
                                       finished_signals=len(finished), wall_s=round(time.monotonic() - t0, 2))
                result["same_application_pid"] = os.getpid()
                result["queue_statuses"] = [j.render_status for j in q._jobs]
                result["output_path"] = job.output_path
            elif cancel_after is not None:
                assert wait_until(lambda: getattr((getattr(ctrl, "render_process_holder", None) or {}).get("process"), "frames_in", 0)
                                  >= cancel_after, timeout_s), "no native encoding progress before cancel"
                process_a = ctrl.render_process_holder["process"]
                writers_a = [t for t in threading.enumerate() if "_pipe_writer_thread" in t.name]
                assert writers_a, "pipe writer thread not observed"
                result["attempt_A"] = dict(job_id=job.job_id, queue_identity=id(q),
                                           encoded_at_cancel=process_a.frames_in,
                                           hud=hud_mapping_evidence())
                assert 15 <= process_a.frames_in <= 30
                # Real GUI cancellation, generation-tagged through AppController.
                render_tab.btn_cancel.click()
                assert wait_until(lambda: job.render_status in ("cancelled", "error", "done")
                                  and not render_tab._rendering, timeout_s), "cancel did not finish"
                first = result["attempt_A"]
                first.update(status=job.render_status, error=job.render_error,
                             end=pipeline_end_evidence(process_a, writers_a),
                             finished_signals=len(finished), output_exists=Path(job.output_path).exists(),
                             wall_s=round(time.monotonic()-t0, 2))
                assert job.render_status == "cancelled", first
                assert not finished and not first["output_exists"], first
                assert first["end"]["native_closed"] and first["end"]["mux_returncode"] is not None
                assert not first["end"]["render_worker_alive"]
                assert all(not t["alive"] for t in first["end"]["writer_threads"])
                q.pause()
                # Same application and queue, a new immutable snapshot with one cut.
                render_tab._on_clear_cuts()
                app.processEvents()
                for a, b in json.loads(then_cuts):
                    render_tab._in_orig, render_tab._out_orig = float(a), float(b)
                    render_tab._in_frame, render_tab._out_frame = round(a*fps), round(b*fps)
                    render_tab._on_cut_range()
                app.processEvents()
                result["then_ctrl_cuts"] = [list(c) for c in ctrl._cut_regions]
                render_tab.edit_output.setText(str(then_out))
                # Keep per-attempt native finish evidence instead of overwriting A.
                stats_path = os.environ.get("SC_H_GENERIC_STATS_JSON") or os.environ.get("TELEM_GENERIC_STATS_JSON")
                if stats_path:
                    os.environ["SC_H_GENERIC_STATS_JSON"] = str(Path(stats_path).with_name("attempt_B_generic_stats.json"))
                del finished[:]
                assert not errors, errors
                render_tab.btn_queue_add.click()
                app.processEvents()
                assert render_tab._export_queue is q and len(q._jobs) == 2
                job_b = q._jobs[1]
                from src.export_ranges import restore_from_options
                restored = restore_from_options(json.loads(json.dumps(job_b.options, default=str)))
                assert len(restored) == 1
                result["then_job_cuts"] = [list(c) for c in restored]
                t0 = time.monotonic()
                render_tab.btn_queue_start.click()
                assert wait_until(lambda: getattr((getattr(ctrl, "render_process_holder", None) or {}).get("process"), "frames_in", 0) >= 1,
                                  timeout_s), "retry did not encode"
                process_b = ctrl.render_process_holder["process"]
                assert process_b is not process_a
                writers_b = [t for t in threading.enumerate() if "_pipe_writer_thread" in t.name]
                result["attempt_B"] = dict(job_id=job_b.job_id, queue_identity=id(q), hud=hud_mapping_evidence())
                ok = wait_until(lambda: job_b.render_status in ("done", "error", "cancelled")
                                and not render_tab._rendering, timeout_s)
                second = result["attempt_B"]
                second.update(status=job_b.render_status, error=job_b.render_error,
                              end=pipeline_end_evidence(process_b, writers_b),
                              finished_signals=len(finished))
                assert job_b.render_status == "done", second
                assert second["end"]["native_closed"] and second["end"]["mux_returncode"] == 0
                assert not second["end"]["render_worker_alive"]
                assert all(not t["alive"] for t in second["end"]["writer_threads"])
                assert len(finished) == 1 and job.render_status == "cancelled"
                result["same_application_pid"] = os.getpid()
                result["queue_statuses"] = [j.render_status for j in q._jobs]
                probe_into(second, job_b.output_path)
                result["output_path"] = job_b.output_path
            else:
                ok = wait_until(lambda: job.render_status in ("done", "error", "cancelled") and not render_tab._rendering, timeout_s)
            # P10.53B: per-job queue statistics as the queue card shows them.
            result["queue_jobs"] = [dict(job_id=j.job_id, status=j.render_status,
                                         average_fps=getattr(j, "average_fps", None),
                                         effective_fps=getattr(j, "effective_fps", None),
                                         elapsed_s=getattr(j, "elapsed_s", None))
                                    for j in q._jobs]
            result["hud_view"] = hud_view_info()
            result["job_status"] = job.render_status
            result["job_error"] = getattr(job, "render_error", "")
        result["export_wall_s"] = round(time.monotonic() - t0, 2)
        result["finished"] = bool(ok)
        for _ in range(20):  # let the queued finish/error signals arrive
            app.processEvents()
            time.sleep(0.02)
        result["render_stats"] = [f[0] for f in finished]
        result["errors"] = list(errors)
        result["start_frame"], result["max_frames"] = start_frame, max_frames
        if not (then_cuts and then_out):
            probe_into(result, out_mp4)
        Path(out_json).write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
        print("DONE", json.dumps({k: v for k, v in result.items() if k != "probe"}, default=str), flush=True)
        if not ok or errors:
            raise RuntimeError(f"Export did not complete cleanly: finished={ok}, errors={errors}")
    finally:
        # Keep QApplication alive until workers, MPV and all widgets are gone.
        from PySide6.QtCore import QCoreApplication, QEvent, QTimer
        import shiboken6
        if "result" in locals():
            # Preserve partial lifecycle evidence even if an assertion fails.
            result["errors"] = list(errors)
            Path(out_json).write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
        print("[PROBE] shutdown begin", flush=True)
        if not window.close():
            raise RuntimeError("GUI shutdown refused: a worker is still active")
        if hasattr(ctrl, "cleanup_temporary_resources"):
            ctrl.cleanup_temporary_resources()
        from src.ffmpeg.intel_native_exporter import clear_hud_data_store
        clear_hud_data_store()
        shiboken6.delete(window)
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QTimer.singleShot(0, app.quit)
        app.exec()
        if private_appdata is not None and os.path.isdir(private_appdata):
            try:
                import shutil
                shutil.rmtree(private_appdata)
                print(f"[PROBE] cleaned up private appdata: {private_appdata}", flush=True)
            except Exception as _app_exc:
                print(f"[PROBE] cleanup of private appdata failed: {_app_exc}", flush=True)
        print("[PROBE] shutdown complete", flush=True)


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    main()
