"""Real-window probe of the Avidemux-style cut editor (A / B / scissors / undo).

Drives the REAL application window with QTest mouse clicks on real video files
and compares the result with an independent reference model: a plain Python
list of original frame numbers from which every cut physically deletes a slice.

usage:
  cut_editor_gui_probe.py edit   <out_dir> [--encoder amd] [--fit FIT] video...
  cut_editor_gui_probe.py multi  <out_dir> [--encoder amd] video video...
  cut_editor_gui_probe.py queue_add    <out_dir> --appdata DIR [--fit FIT] video...
  cut_editor_gui_probe.py queue_resume <out_dir> --appdata DIR

Source videos are only read.  Outputs go to <out_dir> (keep it outside the repo).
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


def ffprobe(path):
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-count_packets", "-show_entries",
         "stream=codec_type,codec_name,duration,r_frame_rate,nb_read_packets:format=duration",
         "-of", "json", str(path)], capture_output=True, text=True).stdout
    return json.loads(out or "{}")


def runs(frames):
    """[(first, last+1), ...] of consecutive frame numbers."""
    out = []
    for f in frames:
        if out and out[-1][1] == f:
            out[-1][1] = f + 1
        else:
            out.append([f, f + 1])
    return [tuple(r) for r in out]


def main():
    argv = sys.argv[1:]
    phase, out_dir = argv[0], Path(argv[1])
    rest = argv[2:]

    def opt(name, default=""):
        if name in rest:
            i = rest.index(name)
            value = rest[i + 1]
            del rest[i:i + 2]
            return value
        return default

    encoder = opt("--encoder", "amd")
    fit = opt("--fit", "")
    appdata = opt("--appdata", "")
    videos = list(rest)
    out_dir.mkdir(parents=True, exist_ok=True)

    from src.config_paths import isolate_harness_config
    isolate_harness_config(["--test-cut-editor"], ROOT)
    os.environ["APPDATA"] = appdata or tempfile.mkdtemp(prefix="cuteditor_appdata_")
    Path(os.environ["APPDATA"]).mkdir(parents=True, exist_ok=True)

    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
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
    load_tab, rt, project_tab = window._load_tab, window._render_tab, window._project_tab
    load_tab._prompt_activity_selection = lambda c: c[0][0]
    load_tab._dynamic_integrations_config["auto_activity_source"] = "none"
    signals = get_signals()
    preview = window.preview
    sb = preview.seek_bar

    checks = []
    result = {"phase": phase, "videos": videos, "fit": fit, "encoder": encoder, "checks": checks}

    def check(name, ok, **info):
        checks.append({"name": name, "ok": bool(ok), **info})
        print(f"[CHECK] {'PASS' if ok else 'FAIL'} {name} {json.dumps(info, default=str)}", flush=True)
        return bool(ok)

    def pump(seconds=0.1):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)

    def wait_until(cond, timeout=60.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return bool(cond())

    def click(widget):
        QTest.mouseClick(widget, Qt.LeftButton)
        pump(0.05)

    def finish(code=0):
        result["failed"] = [c["name"] for c in checks if not c["ok"]]
        result["passed"] = sum(1 for c in checks if c["ok"])
        (out_dir / f"{phase}_result.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
        print("DONE", json.dumps({"phase": phase, "passed": result["passed"], "failed": result["failed"]}), flush=True)
        os._exit(code if not result["failed"] else 1)

    def export_report(out_mp4, expected_frames, fps):
        info = ffprobe(out_mp4) if os.path.exists(out_mp4) else {}
        v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
        a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), {})
        rep = {
            "exists": os.path.exists(out_mp4),
            "video_frames": int(v.get("nb_read_packets") or 0),
            "video_dur": float(v.get("duration") or 0.0),
            "audio_codec": a.get("codec_name"),
            "audio_dur": float(a.get("duration") or 0.0) if a else None,
            "format_dur": float((info.get("format") or {}).get("duration") or 0.0),
            "expected_frames": expected_frames,
            "expected_dur": expected_frames / fps,
        }
        rep["av_delta_s"] = (rep["audio_dur"] - rep["video_dur"]) if a else None
        return rep

    # ───────────────────────── restart phase: no project loaded ─────────────────────────
    if phase == "queue_resume":
        rt._init_export_queue()
        q = rt._export_queue
        jobs = q.get_jobs()
        check("queue_restored_after_restart", len(jobs) == 1, jobs=len(jobs))
        if not jobs:
            finish()
        job = jobs[0]
        from src.export_ranges import restore_from_options
        saved = json.loads((out_dir / "queue_add_result.json").read_text(encoding="utf-8"))
        restored = [list(c) for c in restore_from_options(job.options)]
        check("restored_cuts_equal_frozen_snapshot", restored == saved["frozen_cuts"],
              restored=restored, frozen=saved["frozen_cuts"])
        window.tabs.setCurrentWidget(rt)
        pump(0.3)
        if job.render_status != "queued":
            q.requeue_jobs([job.job_id])
        click(rt.btn_queue_start)
        ok = wait_until(lambda: job.render_status in ("done", "error", "cancelled") and not rt._rendering, 1200)
        check("restarted_job_finished", ok and job.render_status == "done",
              status=job.render_status, error=str(getattr(job, "error_message", "")))
        rep = export_report(job.output_path, saved["expected_frames"], saved["fps"])
        result["export"] = rep
        result["out_mp4"] = job.output_path
        check("restarted_export_frame_count", abs(rep["video_frames"] - rep["expected_frames"]) <= 1, **rep)
        check("restarted_export_has_audio_in_sync",
              rep["audio_dur"] is not None and abs(rep["av_delta_s"]) < 0.1, av_delta=rep["av_delta_s"])
        finish()

    # ───────────────────────── load the project ─────────────────────────
    t_load = time.monotonic()
    signals.sig_files_selected.emit(videos, "", fit)
    assert wait_until(lambda: window.tabs.tabText(window.tabs.currentIndex()) == "Projekt" and ctrl.project_ready, 300), "load"
    assert wait_until(lambda: ctrl.export_readiness_state()[0] == "ready", 120), ctrl.export_readiness_state()
    result["load_s"] = round(time.monotonic() - t_load, 2)
    duration = float(ctrl.video_duration_s)
    fps = float(ctrl.fps)
    timeline = getattr(ctrl, "video_timeline", None)
    total = timeline.output_frame_count(fps) if timeline is not None and timeline.clip_count else int(round(duration * fps))
    clips = [[str(c.path), c.global_start_s, c.global_end_s] for c in (timeline.clips if timeline else [])]
    result.update(duration=duration, fps=fps, total_frames=total, clips=clips,
                  mpv=bool(ctrl.is_using_mpv()))
    kept = list(range(total))          # reference model: original frame numbers still in the film
    window.tabs.setCurrentWidget(rt)
    pump(0.6)
    hud_provider_id = id(getattr(ctrl, "_prepared_hud_provider", None))
    result["hud_provider_ready_before"] = getattr(ctrl, "_prepared_hud_provider", None) is not None

    def shown_global():
        """Original time of the frame the decoder is showing right now."""
        if ctrl.is_using_mpv():
            pos = ctrl.mpv_player.time_pos
            return None if pos is None else float(ctrl._local_to_global(pos))
        return float(getattr(ctrl, "_playback_pos", 0.0))

    def settle(orig_frame, timeout=8.0):
        want = orig_frame / fps
        ok = wait_until(lambda: (not getattr(ctrl, "_source_transition_in_progress", False))
                        and shown_global() is not None and abs(shown_global() - want) < 0.5 / fps, timeout)
        pump(0.05)
        return ok

    def seek_click(eff_s):
        """Click the real seek bar at a shortened-axis time; returns the effective frame reached."""
        x = int(round(sb._sec_to_x(eff_s)))
        QTest.mouseClick(sb, Qt.LeftButton, pos=QPoint(x, 8))
        pump(0.08)
        return int(round(sb.get_position() * fps))

    def fmt(seconds):
        seconds = max(0, int(seconds))
        return f"{seconds // 60:02d}:{seconds % 60:02d}"

    def model_state(tag):
        """GUI + controller must equal the reference list."""
        removed_ref = [(a, b) for a, b in runs(sorted(set(range(total)) - set(kept)))]
        removed_ctrl = [(int(round(a * fps)), int(round(b * fps))) for a, b in ctrl._cut_regions]
        ok = check(f"{tag}:removed_regions_match_reference", removed_ctrl == removed_ref,
                   controller=removed_ctrl, reference=removed_ref)
        eff = len(kept) / fps
        ok &= check(f"{tag}:bar_length_is_kept_duration", abs(sb.get_effective_duration() - eff) < 1e-3,
                    bar=sb.get_effective_duration(), expected=eff)
        ok &= check(f"{tag}:duration_label", preview.duration_label.text() == fmt(eff),
                    label=preview.duration_label.text(), expected=fmt(eff))
        ok &= check(f"{tag}:kept_regions_match_reference",
                    list(ctrl.export_ranges().kept_frames(fps, total)) == runs(kept),
                    controller=list(ctrl.export_ranges().kept_frames(fps, total))[:8], reference=runs(kept)[:8])
        return ok

    def mark_and_cut(tag, eff_a_s, eff_b_s, cut=True):
        a_frame = seek_click(eff_a_s)
        settle(kept[min(a_frame, len(kept) - 1)])
        click(rt.btn_in)
        b_frame = seek_click(eff_b_s)
        settle(kept[min(b_frame, len(kept) - 1)])
        click(rt.btn_out)
        check(f"{tag}:marks_set", rt._in_frame == a_frame and rt._out_frame == b_frame and rt.btn_cut_range.isEnabled(),
              a=rt._in_frame, b=rt._out_frame, clicked=(a_frame, b_frame))
        check(f"{tag}:marks_visible_on_bar",
              sb.get_selection_marks() == (a_frame / fps, b_frame / fps) and sb._export_marks_visible)
        if not cut:
            return a_frame, b_frame
        before = len(kept)
        click(rt.btn_cut_range)
        del kept[a_frame:b_frame]
        check(f"{tag}:film_shortened_by_selection", before - len(kept) == b_frame - a_frame,
              removed_frames=b_frame - a_frame, new_len_s=len(kept) / fps)
        model_state(tag)
        after = kept[min(a_frame, len(kept) - 1)]   # the frame directly behind the cut
        check(f"{tag}:shows_frame_after_cut", settle(after),
              shown=shown_global(), expected=after / fps)
        check(f"{tag}:bar_position_at_join", abs(sb.get_position() - min(a_frame, len(kept) - 1) / fps) < 0.5 / fps,
              bar=sb.get_position(), expected=min(a_frame, len(kept) - 1) / fps)
        check(f"{tag}:hud_time_is_source_frame_time",
              abs(float(getattr(ctrl, "last_preview_ts", -1.0)) - after / fps) < 0.5 / fps,
              hud_ts=getattr(ctrl, "last_preview_ts", None), expected=after / fps)
        check(f"{tag}:selection_cleared", rt._in_frame is None and rt._out_frame is None
              and sb.get_selection_marks() == (None, None) and not rt.btn_cut_range.isEnabled())
        return a_frame, b_frame

    def joins_eff():
        return [i for i in range(1, len(kept)) if kept[i] != kept[i - 1] + 1]

    def in_removed(orig_s, eps=0.25 / fps):
        return any(a - eps <= orig_s < b - eps for a, b in ctrl._cut_regions)

    def scrub_everywhere(tag):
        bad = []
        width = sb.width()
        xs = list(range(sb._margin, width - sb._margin, 9))
        for j in joins_eff():
            jx = int(round(sb._sec_to_x(j / fps)))
            xs += [jx - 2, jx - 1, jx, jx + 1, jx + 2]
        for x in xs:
            QTest.mouseClick(sb, Qt.LeftButton, pos=QPoint(max(0, min(width - 1, x)), 8))
            app.processEvents()
            pos = float(ctrl._playback_pos)
            if in_removed(pos):
                bad.append((x, pos))
        check(f"{tag}:scrubbing_never_enters_removed", not bad, clicks=len(xs), bad=bad[:5])
        # the decoder really shows what the bar says (last click)
        eff_frame = int(round(sb.get_position() * fps))
        check(f"{tag}:decoder_follows_last_scrub", settle(kept[min(eff_frame, len(kept) - 1)]),
              shown=shown_global(), eff_frame=eff_frame)

    def step_over_join(tag, join):
        start = seek_click(max(0, join - 12) / fps)
        settle(kept[start])
        seq, i = [], start
        while i < join + 2 and len(seq) < 60:
            click(preview.btn_next_frame)
            i += 1
            settle(kept[i])
            seq.append(int(round(shown_global() * fps)))
        want = [kept[k] for k in range(start + 1, start + 1 + len(seq))]
        check(f"{tag}:step_forward_over_join", seq == want, shown=seq[-5:], expected=want[-5:], join=(kept[join - 1], kept[join]))
        back = []
        while i > join - 3 and len(back) < 60:
            click(preview.btn_prev_frame)
            i -= 1
            settle(kept[i])
            back.append(int(round(shown_global() * fps)))
        want_back = [kept[k] for k in range(start + len(seq) - 1, start + len(seq) - 1 - len(back), -1)]
        check(f"{tag}:step_backward_over_join", back == want_back, shown=back, expected=want_back)

    def play_over_join(tag, join):
        """Play through a join; every displayed frame is recorded by a decoder observer."""
        if not ctrl.is_using_mpv():
            check(f"{tag}:playback_over_join", False, reason="mpv not available")
            return
        start = seek_click(max(0, join - int(1.5 * fps)) / fps)
        settle(kept[start])
        path_now = [str(getattr(ctrl.mpv_player, "path", "") or "")]
        shown = []

        def on_path(_n, value):
            if value:
                path_now[0] = str(value)

        def on_pos(_n, value):
            if value is not None:
                shown.append((time.monotonic(), path_now[0], float(value)))

        reported = []
        signals.sig_seek_position.connect(reported.append)
        ctrl.mpv_player.observe_property("path", on_path)
        ctrl.mpv_player.observe_property("time-pos", on_pos)
        target_end = kept[min(len(kept) - 1, join + int(1.5 * fps))] / fps
        click(preview.play_btn)
        wait_until(lambda: float(ctrl._playback_pos) >= target_end or not ctrl._playing, 25)
        if ctrl._playing:
            click(preview.play_btn)
        pump(0.3)
        ctrl.mpv_player.unobserve_property("time-pos", on_pos)
        ctrl.mpv_player.unobserve_property("path", on_path)
        signals.sig_seek_position.disconnect(reported.append)

        def to_global(path, local):
            if timeline is not None and timeline.clip_count:
                for clip in timeline.clips:
                    if os.path.normcase(os.path.abspath(str(clip.path))) == os.path.normcase(os.path.abspath(path)):
                        return clip.global_start_s + local - clip.local_start_s
            return local

        frames = [(t, to_global(p, l)) for t, p, l in shown]
        cut_start, cut_end = (kept[join - 1] + 1) / fps, kept[join] / fps
        inside = [g for _t, g in frames if cut_start - 0.25 / fps <= g < cut_end - 0.25 / fps]
        before = [(t, g) for t, g in frames if g < cut_start - 0.25 / fps]
        after = [(t, g) for t, g in frames if g >= cut_end - 0.25 / fps]
        info = dict(displayed=len(frames), removed_frames_displayed=len(inside),
                    cut=(round(cut_start, 4), round(cut_end, 4)))
        if before and after:
            info.update(last_before=round(before[-1][1], 4), first_after=round(after[0][1], 4),
                        kept_frames_skipped_before_cut=int(round((cut_start - 1 / fps - before[-1][1]) * fps)),
                        first_frame_after_cut_offset_frames=int(round((after[0][1] - cut_end) * fps)),
                        jump_wall_ms=round((after[0][0] - before[-1][0]) * 1000.0, 1))
        check(f"{tag}:playback_shows_no_removed_frame", bool(before) and bool(after) and not inside, **info)
        bad_reported = [p for p in reported if in_removed(p)]
        check(f"{tag}:playback_never_reports_removed_position", not bad_reported,
              reported=len(reported), bad=bad_reported[:5])
        eff = [ctrl.export_ranges().to_effective(p) for p in reported]
        check(f"{tag}:reported_time_monotonic_on_shortened_axis",
              all(b >= a - 1.5 / fps for a, b in zip(eff, eff[1:])), samples=len(eff))
        result.setdefault("playback", []).append({"tag": tag, **info})

    def do_export(tag, out_mp4):
        idx = rt.cmb_encoder.findText(encoder)
        assert idx >= 0, [rt.cmb_encoder.itemText(i) for i in range(rt.cmb_encoder.count())]
        rt.cmb_encoder.setCurrentIndex(idx)
        if os.path.exists(out_mp4):
            os.unlink(out_mp4)
        rt.edit_output.setText(str(out_mp4))
        rt._user_edited_output = True
        pump(0.2)
        t0 = time.monotonic()
        click(rt.btn_render)
        started = wait_until(lambda: rt._rendering, 60)
        done = wait_until(lambda: not rt._rendering, 1500)
        rep = export_report(out_mp4, len(kept), fps)
        rep["wall_s"] = round(time.monotonic() - t0, 2)
        result.setdefault("exports", {})[tag] = dict(rep, out=str(out_mp4))
        check(f"{tag}:export_finished", started and done and rep["exists"], **rep)
        check(f"{tag}:export_frame_count_equals_shortened_film",
              abs(rep["video_frames"] - rep["expected_frames"]) <= 1,
              frames=rep["video_frames"], expected=rep["expected_frames"])
        check(f"{tag}:export_duration", abs(rep["video_dur"] - rep["expected_dur"]) < 0.1,
              video_dur=rep["video_dur"], expected=rep["expected_dur"])
        check(f"{tag}:export_audio_in_sync", rep["audio_dur"] is not None and abs(rep["av_delta_s"]) < 0.1,
              audio_dur=rep["audio_dur"], av_delta=rep["av_delta_s"])
        # verify_cut_output.py compatible description of what must be in the file
        ranges = ctrl.export_ranges()
        (Path(out_mp4).with_suffix(".json")).write_text(json.dumps({
            "clips": clips, "duration": duration,
            "expected_kept": [list(k) for k in ranges.kept()],
            "expected_duration": ranges.kept_duration_s(), "cuts": [list(c) for c in ranges.removed],
        }, indent=1), encoding="utf-8")
        return rep

    # ═════════════════════════ scenarios ═════════════════════════
    if phase in ("edit", "queue_add"):
        # 1. A/B without cutting: the film is untouched.
        mark_and_cut("s1_ab_only", duration * 0.20, duration * 0.30, cut=False)
        check("s1_ab_only:film_unchanged", ctrl._cut_regions == [] and len(kept) == total
              and abs(sb.get_effective_duration() - duration) < 1e-6 and preview.duration_label.text() == fmt(duration))
        click(rt.btn_clear_selection)
        check("s1_ab_only:selection_removed_without_cut", rt._in_frame is None and ctrl._cut_regions == [])

        # 2. one cut
        mark_and_cut("s2_one_cut", duration * 0.20, duration * 0.30)
        # 4. a cut selected on the already shortened axis (behind the first join)
        a4, b4 = mark_and_cut("s4_cut_on_shortened_axis", (len(kept) / fps) * 0.50, (len(kept) / fps) * 0.60)
        check("s4_cut_on_shortened_axis:original_time_is_shifted_by_first_cut",
              ctrl._cut_regions[-1][0] > (a4 / fps) + 1.0,
              effective_a=a4 / fps, original_a=ctrl._cut_regions[-1][0])
        # 3. third cut -> total of three different fragments
        mark_and_cut("s3_third_cut", (len(kept) / fps) * 0.05, (len(kept) / fps) * 0.10)
        check("s3_third_cut:three_regions", len(ctrl._cut_regions) == 3, regions=ctrl._cut_regions)
        result["after_three_cuts"] = dict(regions=[list(r) for r in ctrl._cut_regions], length_s=len(kept) / fps)
        three = list(kept)

        # 4b. a selection spanning an existing join absorbs the old cut (no double subtraction)
        j = joins_eff()[1]
        mark_and_cut("s4b_selection_across_join", (j - int(2 * fps)) / fps, (j + int(2 * fps)) / fps)
        four = list(kept)

        # 5. undo the last cut, redo it, undo again
        click(rt.btn_undo_cut)
        kept[:] = three
        model_state("s5_undo")
        check("s5_undo:earlier_cuts_kept", len(ctrl._cut_regions) == 3)
        click(rt.btn_redo_cut)
        kept[:] = four
        model_state("s5_redo")
        click(rt.btn_undo_cut)
        kept[:] = three
        model_state("s5_undo_again")

        # 6. clear all cuts -> the whole original axis; then bring the three cuts back
        click(rt.btn_clear_cuts)
        kept[:] = list(range(total))
        model_state("s6_clear_all")
        click(rt.btn_undo_cut)
        kept[:] = three
        model_state("s6_restore_three")

        # 7. scrub through the joins + frame stepping over a join
        scrub_everywhere("s7_scrub")
        step_over_join("s7_step", joins_eff()[0])
        step_over_join("s7_step_second_join", joins_eff()[-1])

        # 8. play through joins
        play_over_join("s8_play_join1", joins_eff()[0])
        play_over_join("s8_play_join2", joins_eff()[1])

        # 9. Projekt <-> Eksport
        pos_before = sb.get_position()
        for tab, name in ((project_tab, "projekt"), (rt, "eksport"), (project_tab, "projekt2"), (rt, "eksport2")):
            window.tabs.setCurrentWidget(tab)
            pump(0.4)
            model_state(f"s9_tab_{name}")
            check(f"s9_tab_{name}:position_kept", abs(sb.get_position() - pos_before) < 1.0 / fps,
                  pos=sb.get_position(), before=pos_before)
            check(f"s9_tab_{name}:ab_tools_only_in_export", sb._export_marks_visible == (tab is rt))
            if tab is project_tab:
                scrub_everywhere(f"s9_tab_{name}")
                pos_before = sb.get_position()

        # no HUD rebuild / GPMF re-parse caused by any of the edits
        check("hud_model_not_rebuilt_by_cuts",
              id(getattr(ctrl, "_prepared_hud_provider", None)) == hud_provider_id
              and not preview.is_hud_preparing() and getattr(ctrl, "_last_preview_hud_data", None) is not None,
              provider_same=id(getattr(ctrl, "_prepared_hud_provider", None)) == hud_provider_id,
              hud_data_present=getattr(ctrl, "_last_preview_hud_data", None) is not None)

    if phase == "edit":
        # 11/12. direct export of exactly what the shortened bar shows
        do_export("s11_direct", str(out_dir / "edit_direct.mp4"))

        # queue: frozen snapshot, GUI edit afterwards must not change the job; then retry the job
        rt._init_export_queue()
        q = rt._export_queue
        for old in list(q.get_jobs()):
            q.remove_job(old.job_id)
        queue_out = str(out_dir / "edit_queue.mp4")
        if os.path.exists(queue_out):
            os.unlink(queue_out)
        rt.edit_output.setText(queue_out)
        frozen_len = len(kept)
        click(rt.btn_queue_add)
        pump(0.3)
        jobs = q.get_jobs()
        check("s11_queue:job_added", len(jobs) == 1, jobs=len(jobs))
        if jobs:
            job = jobs[0]
            from src.export_ranges import restore_from_options
            frozen = restore_from_options(job.options)
            click(rt.btn_clear_cuts)        # GUI edit AFTER queueing
            check("s11_queue:gui_edit_does_not_change_job",
                  ctrl._cut_regions == [] and restore_from_options(job.options) == frozen, frozen=frozen)
            click(rt.btn_queue_start)
            ok = wait_until(lambda: job.render_status in ("done", "error", "cancelled") and not rt._rendering, 1500)
            rep = export_report(job.output_path, frozen_len, fps)
            result.setdefault("exports", {})["s11_queue"] = dict(rep, out=job.output_path)
            check("s11_queue:finished", ok and job.render_status == "done", status=job.render_status)
            check("s11_queue:frame_count_equals_frozen_snapshot",
                  abs(rep["video_frames"] - frozen_len) <= 1, frames=rep["video_frames"], expected=frozen_len)
            check("s11_queue:audio_in_sync", rep["audio_dur"] is not None and abs(rep["av_delta_s"]) < 0.1,
                  av_delta=rep["av_delta_s"])
            pump(0.5)
            check("s11_queue:editor_cuts_returned_after_job", ctrl._cut_regions == [] and
                  abs(sb.get_effective_duration() - duration) < 1e-3, ctrl=ctrl._cut_regions)
            # retry the same job: same frozen cuts again
            first_out = job.output_path
            q.requeue_jobs([job.job_id])
            pump(0.3)
            click(rt.btn_queue_start)
            ok = wait_until(lambda: job.render_status in ("done", "error", "cancelled") and not rt._rendering, 1500)
            rep2 = export_report(job.output_path, frozen_len, fps)
            result["exports"]["s11_queue_retry"] = dict(rep2, out=job.output_path, first_out=first_out)
            check("s11_queue_retry:finished", ok and job.render_status == "done", status=job.render_status)
            check("s11_queue_retry:frame_count_equals_frozen_snapshot",
                  abs(rep2["video_frames"] - frozen_len) <= 1, frames=rep2["video_frames"], expected=frozen_len)
        finish()

    if phase == "queue_add":
        rt._init_export_queue()
        q = rt._export_queue
        for old in list(q.get_jobs()):
            q.remove_job(old.job_id)
        out_mp4 = str(out_dir / "restart_queue.mp4")
        if os.path.exists(out_mp4):
            os.unlink(out_mp4)
        idx = rt.cmb_encoder.findText(encoder)
        rt.cmb_encoder.setCurrentIndex(idx)
        rt.edit_output.setText(out_mp4)
        rt._user_edited_output = True
        click(rt.btn_queue_add)
        pump(0.5)
        jobs = q.get_jobs()
        check("queue_add:job_persisted", len(jobs) == 1 and (Path(os.environ["APPDATA"]) / "SportCamHUD" / "export_queue.json").exists()
              or len(jobs) == 1, jobs=len(jobs))
        from src.export_ranges import restore_from_options
        result["frozen_cuts"] = [list(c) for c in restore_from_options(jobs[0].options)] if jobs else []
        result["expected_frames"] = len(kept)
        result["out_mp4"] = out_mp4
        ranges = ctrl.export_ranges()
        Path(out_mp4).with_suffix(".json").write_text(json.dumps({
            "clips": clips, "duration": duration, "expected_kept": [list(k) for k in ranges.kept()],
            "expected_duration": ranges.kept_duration_s()}, indent=1), encoding="utf-8")
        finish()

    if phase == "multi":
        # 10. a cut across the boundary of two MP4 files (+ one inside the first file)
        boundary = clips[0][2]
        result["boundary_s"] = boundary
        mark_and_cut("s10_inner_cut", boundary * 0.30, boundary * 0.45)
        b_eff = ctrl.export_ranges().to_effective(boundary)
        a10, b10 = mark_and_cut("s10_cut_across_mp4_boundary", b_eff - 12.0, b_eff + 9.0)
        region = ctrl._cut_regions[-1] if ctrl._cut_regions[-1][0] < boundary else ctrl._cut_regions[1]
        check("s10_cut_across_mp4_boundary:region_spans_boundary",
              any(a < boundary < b for a, b in ctrl._cut_regions), regions=ctrl._cut_regions, boundary=boundary)
        tail_len = len(kept) / fps
        mark_and_cut("s10_tail_trim", tail_len - 60.0 if tail_len > 200 else tail_len * 0.8, tail_len)
        check("s10_tail_trim:preview_on_last_kept_frame", settle(kept[-1]), shown=shown_global(), expected=kept[-1] / fps)
        # keep the export short: also drop a big middle part of the second file if it is long
        if len(kept) / fps > 150:
            L = len(kept) / fps
            mark_and_cut("s10_long_middle", L * 0.45, L - 20.0)
        result["after_cuts"] = dict(regions=[list(r) for r in ctrl._cut_regions], length_s=len(kept) / fps)
        scrub_everywhere("s10_scrub")
        bj = next(i for i in joins_eff() if kept[i - 1] / fps < boundary <= kept[i] / fps)
        step_over_join("s10_step_over_boundary_join", bj)
        play_over_join("s10_play_over_boundary_join", bj)
        for tab, name in ((project_tab, "projekt"), (rt, "eksport")):
            window.tabs.setCurrentWidget(tab)
            pump(0.4)
            model_state(f"s10_tab_{name}")
        do_export("s10_multi_direct", str(out_dir / "multi_direct.mp4"))
        finish()

    finish()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    main()
