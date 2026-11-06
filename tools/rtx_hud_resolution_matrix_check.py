"""Resolution matrix through the PRODUCTION GUI (main(), AppController, RenderTab, real exports on the RTX).

Cases = (backend selected in the GUI, source clip, selected export resolution). One app session runs them all in sequence
(so stale caches of the previous resolution would show up). Parent verifies every MP4 with ffprobe.

    python tools/rtx_hud_resolution_matrix_check.py parent [--cases nv:4k:4k,nv:4k:1080p,...] [--tmp A:\\sportcamhud_tmp]
Clips are expected in <tmp>/clips/src4k.mp4 and src1080.mp4 (10 s cut from the user's original, which is never modified).
Everything is written under <tmp> (A:), never next to the repository.
"""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import json, os, subprocess, time

FULL_VIDEO = str(Path("K:/GoPro/2026-11-01/GX010414.mp4"))
FIT = r"K:\GoPro\2026-11-01\2026-11-01_12-56-20.fit"
DEFAULT_CASES = "nv:4k:4k,nv:4k:1080p,nv:1080:1080p,nv:1080:4k,generic:4k:4k,generic:4k:1080p,generic:1080:1080p,generic:1080:4k"
RES_NAME = {"4k": "4k", "1080p": "1080p"}


def child(tmp, cases):
    tmp = Path(tmp)
    out = tmp / "out"; out.mkdir(parents=True, exist_ok=True)
    os.environ["TELEM_CONFIG_DIR"] = str(tmp / "config"); (tmp / "config").mkdir(exist_ok=True)
    import shutil
    shutil.copy2(ROOT / "def_layout.json", tmp / "config" / "def_layout.json")
    sys.argv = [sys.argv[0]]
    if os.environ.get("RESMATRIX_FH"):
        import faulthandler
        faulthandler.dump_traceback_later(int(os.environ["RESMATRIX_FH"]), exit=False)
    from PySide6.QtCore import QTimer
    import src.gui.qt.application as appmod
    original = appmod.MainWindow.showMaximized

    def say(msg):
        print(f"[RESMATRIX] {msg}", flush=True)

    def patched(self):
        original(self)
        ctrl, tab = self._controller, self._render_tab
        queue = list(cases)

        def poll(pred, then, timeout, what):
            end = time.monotonic() + timeout

            def tick():
                if pred():
                    then()
                elif time.monotonic() > end:
                    say(f"TIMEOUT {what}"); self.close()
                else:
                    QTimer.singleShot(100, tick)
            tick()

        def next_case(i=0):
            if not queue:
                QTimer.singleShot(1500, self.close); return
            case = queue.pop(0)
            backend, clip, res = case[:3]
            mode = case[3] if len(case) > 3 else "normal"      # normal | cancel | fail | queue
            path = Path(FULL_VIDEO) if clip == "full" else tmp / "clips" / ("src4k.mp4" if clip == "4k" else "src1080.mp4")
            tag = f"{i:02d}_{backend}_{clip}_to_{res}" + ("" if mode == "normal" else f"_{mode}")
            say(f"CASE_BEGIN {tag}")
            ctrl._on_files_selected([str(path)], "", FIT)

            def go():
                tab.cmb_encoder.setCurrentText(backend)
                if clip == "full":
                    tab.edit_bitrate.setText("5M")
                if backend == "nv":
                    tab.cmb_resolution.setCurrentText(res)
                else:
                    tab.cmb_resolution.setCurrentText(res)
                bad = str(tmp / "clips" / "src4k.mp4" / "x.mp4")      # parent is a FILE: fails fast (a dead mapped drive such as Z: hangs stat())
                tab.edit_output.setText(bad if mode == "fail" else str(out / f"{tag}.mp4"))
                finished = {}
                handler = lambda info, p: finished.update(info=info, path=p)
                ctrl.signals.sig_render_finished.connect(handler)
                if mode == "queue":
                    tab._on_add_to_queue()
                    QTimer.singleShot(500, tab._on_queue_start)
                else:
                    tab.btn_render.click()
                started = time.monotonic()
                if mode == "cancel":
                    QTimer.singleShot(3500, lambda: (say(f"CANCEL_CLICK {tag}"), tab.btn_cancel.click()))

                def over():
                    w = getattr(ctrl, "render_worker_thread", None)
                    return bool(finished) or (time.monotonic() - started > 4 and (w is None or not w.is_alive()))

                def done():
                    ctrl.signals.sig_render_finished.disconnect(handler)
                    say(f"CASE_END {tag} finished={bool(finished)} path={finished.get('path')}")
                    QTimer.singleShot(2500, lambda: next_case(i + 1))
                poll(over, done, 180, tag)
            poll(lambda: ctrl.export_readiness_state()[0] == "ready", go, 180, f"{tag} ready")
        QTimer.singleShot(1000, next_case)

    appmod.MainWindow.showMaximized = patched
    try:
        appmod.main()
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise
    print("MAIN_RETURNED", flush=True)


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json", str(path)], capture_output=True, text=True, timeout=120)
    d = json.loads(r.stdout)
    v = [s for s in d["streams"] if s["codec_type"] == "video"][0]
    a = [s["codec_name"] for s in d["streams"] if s["codec_type"] == "audio"]
    rot = [sd.get("rotation") for sd in v.get("side_data_list", []) if "rotation" in sd]
    return dict(width=v["width"], height=v["height"], frames=int(v.get("nb_read_frames") or v.get("nb_frames") or 0), codec=v["codec_name"],
                profile=v.get("profile"), pix_fmt=v.get("pix_fmt"), transfer=v.get("color_transfer"), audio=a, rotation=rot)


def parent(cases, tmp):
    tmp = Path(tmp)
    log = tmp / "resmatrix.log"
    t0 = time.monotonic()
    proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "child", str(tmp), cases], stdout=open(log, "w", encoding="utf-8", errors="replace"), stderr=subprocess.STDOUT)
    try:
        rc = proc.wait(timeout=1500)
    except subprocess.TimeoutExpired:
        proc.kill(); rc = "TIMEOUT"
    text = log.read_text(encoding="utf-8", errors="replace")
    rows = []
    segs = text.split("[RESMATRIX] CASE_BEGIN ")[1:]
    for seg in segs:
        tag = seg.split()[0]
        mp4 = tmp / "out" / f"{tag}.mp4"
        row = dict(case=tag, mp4=mp4.exists())
        if mp4.exists():
            try:
                row.update(probe(mp4))
            except Exception as exc:
                row["probe_error"] = str(exc)
        for key, pat in (("backend_lines", "[RESOLUTION ROUTE]"), ("native_stats", "[NVIDIA PIPELINE STATS]"), ("live_mux", "LIVE MUX"),
                         ("generic", "[GENERIC"), ("error", "RuntimeError"), ("clip_error", "CLIP ERROR"), ("power", "Wh")):
            hits = [l.strip()[:200] for l in seg.splitlines() if pat in l]
            if hits:
                row[key] = hits[:2]
        rows.append(row)
    summary = dict(exit_code=rc, seconds=round(time.monotonic() - t0, 1), main_returned="MAIN_RETURNED" in text, cases=rows)
    (tmp / "resmatrix.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    for r in rows:
        print("RESMATRIX", json.dumps({k: v for k, v in r.items() if k in ("case", "mp4", "width", "height", "frames", "profile", "transfer", "audio", "rotation", "error", "clip_error", "backend_lines")}, ensure_ascii=True))
    print("RESMATRIX_EXIT", rc, "main_returned", summary["main_returned"])
    return 0 if rc == 0 else 1


if __name__ == "__main__":
    if sys.argv[1] == "child":
        child(sys.argv[2], [tuple(c.split(":")) for c in sys.argv[3].split(",")])
    else:
        cases = DEFAULT_CASES
        tmp = r"A:\sportcamhud_tmp"
        if "--cases" in sys.argv:
            cases = sys.argv[sys.argv.index("--cases") + 1]
        if "--tmp" in sys.argv:
            tmp = sys.argv[sys.argv.index("--tmp") + 1]
        sys.exit(parent(cases, tmp))
