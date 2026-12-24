"""Run test files, each in its own pytest process, with a bounded pool.

The native backends load DLLs that carry the same names in different builds (``avcodec-63.dll`` in
``runtime/generic/bin`` and, since PySide6 6.12, in the PySide6 package).  Windows keeps the first one
loaded in a process, and the runtime guard (``RUNTIME_SEPARATION``) then refuses the other backend.  In
the application one process never needs both; a single pytest process for the whole suite does.  One
process per file keeps the suites apart without touching the guard.

usage: run_isolated_tests.py <out_dir> [--jobs 4] [--timeout 240] [files or @list ...]   (default: tests/test_*.py)
exit code: 0 - every file passed or skipped, 1 - failures, crashes or timeouts (see <out_dir>/summary.json)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Archival Tkinter tests, excluded by tests/conftest.py (collect_ignore).
EXCLUDED = {"test_fit_registration.py", "test_widgets.py"}


def run_file(name: str, out: Path, timeout_s: int) -> dict:
    stem = Path(name.split("::")[0]).stem
    xml, log = out / f"{stem}.xml", out / f"{stem}.log"
    xml.unlink(missing_ok=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    started = time.perf_counter()
    with open(log, "wb") as fh:
        proc = subprocess.Popen(
            [sys.executable, "-X", "faulthandler", "-m", "pytest", "-q", "-rfEsx", "--tb=short",
             "-o", f"cache_dir={out / 'cache' / stem}", "-o", f"faulthandler_timeout={max(20, timeout_s - 15)}",
             f"--junitxml={xml}", name], cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT, env=env)
        try:
            rc = proc.wait(timeout_s)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
            proc.wait()
            rc = "TIMEOUT"
    result = {"file": name, "rc": rc, "s": round(time.perf_counter() - started, 1),
              "passed": 0, "failed": [], "skipped": []}
    if xml.is_file():
        for case in ET.parse(xml).getroot().iter("testcase"):
            key = f"{case.get('classname')}::{case.get('name')}"
            bad = [e for e in case if e.tag in ("failure", "error")]
            skipped = [e for e in case if e.tag == "skipped"]
            if bad:
                result["failed"].append([key, (bad[0].get("message") or "")[:300]])
            elif skipped:
                result["skipped"].append([key, (skipped[0].get("message") or "")[:200]])
            else:
                result["passed"] += 1
    # pytest did not run, crashed (also at exit, after its tests passed) or timed out
    result["bad"] = rc not in (0, 1, 5) or (rc == 1 and not result["failed"])
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out_dir")
    parser.add_argument("files", nargs="*")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=240)
    args = parser.parse_args()
    out = Path(args.out_dir).resolve()   # pytest writes from the repository root
    out.mkdir(parents=True, exist_ok=True)
    files: list[str] = []
    for item in args.files:
        files += [l.strip() for l in Path(item[1:]).read_text(encoding="utf-8").splitlines() if l.strip()] \
            if item.startswith("@") else [item]
    if not files:
        files = [f"tests/{p.name}" for p in sorted((ROOT / "tests").glob("test_*.py")) if p.name not in EXCLUDED]
    started, results = time.perf_counter(), []
    with ThreadPoolExecutor(args.jobs) as pool:
        for future in as_completed([pool.submit(run_file, f, out, args.timeout) for f in files]):
            r = future.result()
            results.append(r)
            (out / "summary.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
            if r["failed"] or r["bad"]:
                print(f"{r['file']} rc={r['rc']} {r['s']}s failed={len(r['failed'])} passed={r['passed']}", flush=True)
    failed, bad = sum(len(r["failed"]) for r in results), [(r["file"], r["rc"]) for r in results if r["bad"]]
    print(f"files={len(results)} passed={sum(r['passed'] for r in results)} failed={failed} "
          f"skipped={sum(len(r['skipped']) for r in results)} not_completed={bad} wall={time.perf_counter() - started:.0f}s")
    return 1 if failed or bad else 0


if __name__ == "__main__":
    sys.exit(main())
