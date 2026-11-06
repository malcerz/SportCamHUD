"""Summarise bench_matrix.py output (matrix.json) into a markdown table + JSON."""
import json
import statistics as st
import sys
from collections import defaultdict

src = sys.argv[1]
rows = json.load(open(src + "/matrix.json"))
g = defaultdict(list)
for r in rows:
    g[(r["bitrate"], r["cfg"])].append(r)


def vals(rs, getter):
    out = []
    for r in rs:
        try:
            v = getter(r)
        except Exception:
            v = None
        if isinstance(v, (list, tuple)):
            v = v[0]
        if isinstance(v, (int, float)):
            out.append(v)
    return out


def mean(v, nd=1):
    return round(st.mean(v), nd) if v else None


def spread(v):
    return f"{min(v):.1f}-{max(v):.1f}" if v else "-"


lines = ["| bitrate | config | n | steady FPS (mean, min-max) | encode-phase FPS | start s | finalize s | total s | real Mb/s | 3D % | Copy % | VDec % | VEnc % | CPU % | VRAM MB |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
summary = {}
for (br, cfg), rs in sorted(g.items(), key=lambda kv: (kv[0][0] != "40M", kv[0][1])):
    steady = vals(rs, lambda r: r["steady_fps"])
    eng = lambda k: mean(vals(rs, lambda r: r["mon"]["engine_mean_max"][k]))
    d = {
        "steady_mean": mean(steady, 2), "steady_range": spread(steady),
        "encode_phase_fps": mean(vals(rs, lambda r: r["encode_phase_fps"])),
        "start_s": mean(vals(rs, lambda r: r["t_first_progress_s"]), 2),
        "finalize_s": mean(vals(rs, lambda r: r["t_finalize_s"]), 2),
        "total_s": mean(vals(rs, lambda r: r["t_total_s"]), 2),
        "mbps": mean(vals(rs, lambda r: r["actual_bitrate_mbps"]), 2),
        "3D": eng("3D"), "Copy": eng("Copy"), "VideoDecode": eng("VideoDecode"), "VideoEncode": eng("VideoEncode"),
        "cpu": mean(vals(rs, lambda r: r["mon"]["cpu_total_mean_max"])),
        "vram_max": max(vals(rs, lambda r: r["mon"]["smi_max"]["vram_mb"]) or [0]),
    }
    summary[f"{br}/{cfg}"] = d
    lines.append(f"| {br} | {cfg} | {len(rs)} | {d['steady_mean']} ({d['steady_range']}) | {d['encode_phase_fps']} | {d['start_s']} | "
                 f"{d['finalize_s']} | {d['total_s']} | {d['mbps']} | {d['3D']} | {d['Copy']} | {d['VideoDecode']} | {d['VideoEncode']} | {d['cpu']} | {d['vram_max']} |")
print("\n".join(lines))
open(src + "/summary.md", "w", encoding="utf-8").write("\n".join(lines) + "\n")
open(src + "/summary.json", "w").write(json.dumps(summary, indent=2))
