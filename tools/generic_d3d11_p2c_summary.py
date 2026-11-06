"""P2.C: group the interleaved 2/3/4-worker runs (mean / min / max per configuration).

Usage: python tools/generic_d3d11_p2c_summary.py OUT_ROOT  (reads OUT_ROOT/test1|test2|test3|audit|long/summary.json)
"""
from __future__ import annotations

import json
import re
import statistics as st
import sys
from pathlib import Path

KEYS = ["steady_fps_dll", "wall_s", "first_encoded_ms", "producer_gap_p50", "producer_gap_p95", "workers_private_sum_max_mb",
        "root_private_max_mb", "tree_private_sum_max_mb", "mem_avail_min_mb", "committed_max_gb", "pages_output_per_s_max",
        "adl_vcnclk_avg", "win_gpu_3d_avg", "win_vcn_codec_avg", "win_cpu_util_avg", "vram_peak_mb", "flush_p50", "composite_p50",
        "audit_worker_render_p50", "audit_worker_render_p95"]


def main() -> None:
    root = Path(sys.argv[1])
    out = {}
    for stage in ("test1", "test2", "test3", "audit", "long"):
        f = root / stage / "summary.json"
        if not f.exists():
            continue
        groups: dict[str, list[dict]] = {}
        for r in json.loads(f.read_text(encoding="utf-8")):
            groups.setdefault(re.sub(r"_r\d+$", "", r["label"]), []).append(r)
        for g, rows in groups.items():
            d = {"n": len(rows), "exit_codes": [r["exit_code"] for r in rows],
                 "v_frames": sorted({r.get("v_frames") for r in rows}), "fps_each": [r.get("steady_fps_dll") for r in rows]}
            for k in KEYS:
                v = [r[k] for r in rows if isinstance(r.get(k), (int, float))]
                if v:
                    d[k] = {"mean": round(st.mean(v), 2), "min": round(min(v), 2), "max": round(max(v), 2)}
            ivl = [r["interval_fps"] for r in rows if r.get("interval_fps")]
            if ivl:
                n = min(len(i) for i in ivl)
                d["interval_fps_mean"] = [round(st.mean(i[j] for i in ivl), 2) for j in range(n)]
            out[f"{stage}/{g}"] = d
    (root / "p2c_groups.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    for k, d in out.items():
        print(f"{k:32} n={d['n']} fps mean {d['steady_fps_dll']['mean']:6.2f} [{d['steady_fps_dll']['min']:.2f}..{d['steady_fps_dll']['max']:.2f}] "
              f"wpriv {d.get('workers_private_sum_max_mb', {}).get('mean')} availmin {d.get('mem_avail_min_mb', {}).get('min')} "
              f"gap95 {d.get('producer_gap_p95', {}).get('mean')} vcn {d.get('adl_vcnclk_avg', {}).get('mean')}")


if __name__ == "__main__":
    main()
