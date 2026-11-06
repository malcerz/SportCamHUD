"""P2.D: aggregate TELEM_GENERIC_HUD_PROFILE worker files (src/ffmpeg/hud_profile.py).

Usage: python tools/generic_d3d11_hud_profile_report.py PROF_DIR [--bin 300] [--json OUT.json]
PROF_DIR contains w.<pid>.jsonl files of one run.  Prints render ms per frame bin, the widgets that
grow most between bins, worker memory trend and the largest cache containers.
"""
from __future__ import annotations

import argparse
import glob
import json
import statistics as st
from pathlib import Path


def load(prof_dir: Path):
    frames, mem, caches, tm = [], {}, {}, {}
    for f in sorted(glob.glob(str(prof_dir / "w.*.jsonl"))):
        pid = Path(f).name.split(".")[1]
        for line in open(f, encoding="utf-8"):
            r = json.loads(line)
            if "t" in r:
                frames.append((r["i"], r["t"], r["k"], pid))
            elif "m" in r:
                mem.setdefault(pid, []).append((r["n"], r["i"], r["m"]))
            elif "c" in r:
                caches.setdefault(pid, []).append((r["n"], r["c"]))
            elif "tm" in r:
                tm.setdefault(pid, []).append((r["n"], r))
    frames.sort()
    return frames, mem, caches, tm


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("prof_dir", type=Path)
    ap.add_argument("--bin", type=int, default=300)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    frames, mem, caches, tm = load(a.prof_dir)
    if not frames:
        raise SystemExit("no profile rows")
    f0 = frames[0][0]
    bins: dict[int, list] = {}
    for i, t, k, pid in frames:
        bins.setdefault((i - f0) // a.bin, []).append((t, k))
    out = {"frames": len(frames), "first_frame": f0, "bins": {}, "memory": {}, "caches": {}}
    keys = sorted({k for _, _, kk, _ in frames for k in kk if k.endswith(".total") or k in (
        "build_frame_data_ms", "canvas_alloc_ms", "rotated_paste_ms", "track_map.base_render", "regional_clear_ms")})
    print(f"frames {len(frames)} from {f0}; render ms median per {a.bin}-frame bin")
    for b, rows in sorted(bins.items()):
        ts = [t for t, _ in rows]
        entry = {"n": len(rows), "render_p50": round(st.median(ts), 1), "render_p95": round(sorted(ts)[int(len(ts) * .95)], 1),
                 "widgets": {k: round(st.median([kk.get(k, 0.0) for _, kk in rows]), 2) for k in keys}}
        out["bins"][b] = entry
        print(f"  bin {b} (frames {f0 + b * a.bin}+): n={len(rows)} p50={entry['render_p50']} p95={entry['render_p95']}")
    first, last = out["bins"][min(out["bins"])], out["bins"][max(out["bins"])]
    if first is not last:
        print("widgets with the largest median change first -> last bin (ms):")
        diffs = sorted(((last["widgets"][k] - first["widgets"][k], k, first["widgets"][k], last["widgets"][k]) for k in keys), reverse=True)
        for d, k, x, y in diffs[:10]:
            print(f"    {k:40} {x:7.2f} -> {y:7.2f}  ({d:+.2f})")
    for pid, rows in mem.items():
        ws = [m["ws_mb"] for _, _, m in rows]; pv = [m["private_mb"] for _, _, m in rows]
        out["memory"][pid] = {"samples": len(rows), "private_first": pv[0], "private_last": pv[-1], "private_max": max(pv),
                              "ws_last": ws[-1], "gc_objs_first": rows[0][2]["gc_objs"], "gc_objs_last": rows[-1][2]["gc_objs"],
                              "series_private": [(n, m["private_mb"]) for n, _, m in rows][::max(1, len(rows) // 12)]}
        print(f"  worker {pid}: private {pv[0]} -> {pv[-1]} MB (max {max(pv)}), ws_last {ws[-1]}, gc objects {rows[0][2]['gc_objs']} -> {rows[-1][2]['gc_objs']}")
    for pid, rows in caches.items():
        first_c, last_c = rows[0][1], rows[-1][1]
        grow = {k: (first_c.get(k, 0), v) for k, v in last_c.items() if v != first_c.get(k, 0)}
        out["caches"][pid] = {"last": last_c, "grown": grow}
        if grow:
            print(f"  worker {pid} containers that changed size: {dict(list(grow.items())[:8])}")
    out["tracemalloc"] = {pid: rows[-1][1]["tm"][:8] for pid, rows in tm.items()}
    if a.json:
        a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
