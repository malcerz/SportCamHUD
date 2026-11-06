"""P2.B: per-mode aggregation of generic_d3d11_ab_bench summaries.

Usage:
    python tools/generic_d3d11_p2b_summary.py OUT.json STAGE_DIR [STAGE_DIR ...]

Groups the runs of each summary.json by label without its repeat suffix
(_r1/_r2/...) and reports mean/min/max of the main metrics.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

KEYS = ("steady_fps_dll", "steady_fps_gui", "frame_period_p50", "step_p50", "step_p95", "hud_upload_p50",
        "flush_p50", "flush_p95", "collect_p50", "collect_p95", "submit_p50", "decode_p50", "gpu_base_p50",
        "gpu_hud_p50", "gpu_lanczos_p50", "gpu_comp_p50", "gpu_total_p50", "gpu_total_p95", "gpu_period_p50",
        "gpu_3dqueue_busy_pct", "inflight_p50", "producer_gap_p50", "producer_gap_p95",
        "audit_worker_render_p50", "audit_worker_render_p95", "audit_worker_compute_p50",
        "audit_ffmpeg_stdin_write_p50", "audit_writer_ready_wait_p50", "audit_wait_for_free_slot_p50",
        "win_gpu_3d_avg", "win_vcn_codec_avg", "win_cpu_util_avg", "win_cpu_mhz_avg", "adl_gfxclk_avg",
        "adl_vcnclk_avg", "adl_memclk_avg", "adl_socclk_avg", "adl_gfx_activity_avg", "adl_temp_edge_max",
        "adl_temp_soc_max", "adl_temp_cpu_max", "adl_cpuclk_avg", "qp_avg", "qp_min", "qp_max", "v_bitrate_mbps",
        "hud_mb_per_frame", "vram_peak_mb", "rss_max_mb", "ram_used_max_mb", "first_encoded_ms",
        "bench_wall_fps_feed")


def main() -> int:
    out = Path(sys.argv[1])
    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    for d in sys.argv[2:]:
        for r in json.loads((Path(d) / "summary.json").read_text(encoding="utf-8")):
            g = re.sub(r"_r\d+$", "", r["label"])
            if g not in groups:
                order.append(g)
            groups.setdefault(g, []).append(r)
    result = []
    for g in order:
        runs = groups[g]
        row = {"group": g, "n": len(runs), "labels": [r["label"] for r in runs], "kind": runs[0].get("kind"),
               "mode": runs[0].get("mode"), "exit_codes": [r["exit_code"] for r in runs],
               "v_frames": [r.get("v_frames") for r in runs], "v_profile": runs[0].get("v_profile"),
               "trc": runs[0].get("trc"), "a_dur": [r.get("a_dur") for r in runs]}
        for k in KEYS:
            vals = [r[k] for r in runs if isinstance(r.get(k), (int, float))]
            if vals:
                row[k] = {"mean": round(sum(vals) / len(vals), 3), "min": round(min(vals), 3),
                          "max": round(max(vals), 3)} if len(vals) > 1 else round(vals[0], 3)
        result.append(row)
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    for row in result:
        fps = row.get("steady_fps_dll") or row.get("steady_fps_gui")
        print(f"{row['group']:22s} n={row['n']} fps={fps} vcnclk={row.get('adl_vcnclk_avg')} "
              f"gfxclk={row.get('adl_gfxclk_avg')} vcn%={row.get('win_vcn_codec_avg')} 3d%={row.get('win_gpu_3d_avg')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
