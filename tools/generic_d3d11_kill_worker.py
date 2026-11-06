"""Emergency worker termination test (P2.C): start a Generic export, hard-kill one HUD worker
mid-export and check that the export ends (no hang), nothing is left running and the process
exit code is reported.

Usage:  python tools/generic_d3d11_kill_worker.py OUT_DIR --video V --fit F [--frames 900] [--kill-after-frame 150]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parent.parent
PROG = re.compile(r"\[GENERIC D3D11 PROGRESS\] frames=(\d+)/")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--video", required=True)
    ap.add_argument("--fit", required=True)
    ap.add_argument("--frames", type=int, default=900)
    ap.add_argument("--kill-after-frame", type=int, default=150)
    ap.add_argument("--timeout", type=float, default=180)
    a = ap.parse_args()
    a.out_dir.mkdir(parents=True, exist_ok=True)
    log = a.out_dir / "run.log"
    env = dict(os.environ, PYTHONIOENCODING="utf-8", TELEM_GENERIC_ENCODER="amf_native")
    cmd = [sys.executable, "tools/generic_d3d11_real_export.py", str(a.out_dir), "--video", a.video, "--fit", a.fit,
           "--frames", str(a.frames), "--encoder", "generic", "--resolution", "source"]
    t0 = time.time()
    with open(log, "w", encoding="utf-8", errors="replace") as lf:
        child = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=lf, stderr=subprocess.STDOUT)
    root = psutil.Process(child.pid)
    print(f"[KILL] pid={child.pid} start={time.strftime('%H:%M:%S')} cmd={' '.join(cmd)}", flush=True)
    killed = None
    seen_tree = set()
    t_exit = None
    while child.poll() is None and time.time() - t0 < a.timeout:
        time.sleep(0.5)
        try:
            kids = root.children(recursive=True)
        except psutil.Error:
            kids = []
        seen_tree.update(k.pid for k in kids)
        text = log.read_text(encoding="utf-8", errors="replace")
        m = PROG.findall(text)
        frame = int(m[-1]) if m else 0
        if killed is None and frame >= a.kill_after_frame:
            workers = [k for k in kids if k.name().lower().startswith("python")
                       and k.parent() is not None and k.parent().pid != child.pid]
            workers = [k for k in kids if k.name().lower().startswith("python")]
            # HUD workers are python children of the export (render) process, not of the muxer
            pick = None
            for k in workers:
                try:
                    if k.ppid() != child.pid and psutil.Process(k.ppid()).name().lower().startswith("python"):
                        pick = k
                        break
                except psutil.Error:
                    pass
            pick = pick or (workers[-1] if workers else None)
            if pick is not None:
                killed = {"pid": pick.pid, "at_frame": frame, "at_s": round(time.time() - t0, 1)}
                print(f"[KILL] killing worker {killed}", flush=True)
                pick.kill()
    timed_out = child.poll() is None and t_exit is None
    if child.poll() is None:
        print("[KILL] driver still waiting after the export pipeline ended or timed out; terminating it", flush=True)
        for k in root.children(recursive=True):
            k.kill()
        child.kill()
    rc = child.wait()
    time.sleep(3)
    leftovers = []
    for pid in seen_tree:
        try:
            p = psutil.Process(pid)
            if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
                leftovers.append({"pid": pid, "name": p.name()})
        except psutil.Error:
            pass
    res = {"cmd": cmd, "exit_code": rc, "timed_out": timed_out, "killed_worker": killed, "render_thread_exit_s_after_kill": round(t_exit - (t0 + killed["at_s"]), 1) if t_exit and killed else None,
           "wall_s": round(time.time() - t0, 1), "leftover_processes": leftovers,
           "mp4_exists": (a.out_dir / "export.mp4").exists(), "mp4_bytes": (a.out_dir / "export.mp4").stat().st_size
           if (a.out_dir / "export.mp4").exists() else 0}
    (a.out_dir / "kill_worker.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print("[KILL] " + json.dumps(res), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
