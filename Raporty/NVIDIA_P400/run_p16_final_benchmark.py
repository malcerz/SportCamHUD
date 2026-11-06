"""SportCamHUD P400 P1.6: Final Targeted Benchmark & Functional Verification
Runs sequentially under active monitor.py supervision:
1. 3 interleaved pairs (A1, B1, B2, A2, A3, B3) on most difficult fragment (start=20000, frames=300, Map ON, 180 deg)
2. 1 control pair (A1, B1) with Map OFF (start=20000, frames=300, --no-map, 180 deg)
3. 1 orientation 0 deg verification run (start=3000, frames=300, Map ON, --rotation 0) with Cull DLL B
"""
from __future__ import annotations

import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "Raporty" / "NVIDIA_P400" / "benchmark_p16"
MONITOR_PY = ROOT / "Raporty" / "NVIDIA_P400" / "monitor.py"
BENCH_PY = ROOT / "Raporty" / "NVIDIA_P400" / "bench.py"

DLL_A = ROOT / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400.dll"
DLL_B = ROOT / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400_cull.dll"

SHA_A = "b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b"
SHA_B = "ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234"

MATRIX = [
    # 1. Hardest fragment (start=20000, Map ON, 180 deg): 3 interleaved pairs
    {"name": "p16_map_s20000_A_r1", "dll": "A", "group": "map_s20000", "pair": 1, "order": "A->B", "start": 20000, "frames": 300, "no_map": False, "rotation": "auto", "desc": "Map ON s20000 Pair 1 (A->B): Original DLL A (Rep 1)"},
    {"name": "p16_map_s20000_B_r1", "dll": "B", "group": "map_s20000", "pair": 1, "order": "A->B", "start": 20000, "frames": 300, "no_map": False, "rotation": "auto", "desc": "Map ON s20000 Pair 1 (A->B): Final Cull DLL B (Rep 1)"},
    {"name": "p16_map_s20000_B_r2", "dll": "B", "group": "map_s20000", "pair": 2, "order": "B->A", "start": 20000, "frames": 300, "no_map": False, "rotation": "auto", "desc": "Map ON s20000 Pair 2 (B->A): Final Cull DLL B (Rep 2)"},
    {"name": "p16_map_s20000_A_r2", "dll": "A", "group": "map_s20000", "pair": 2, "order": "B->A", "start": 20000, "frames": 300, "no_map": False, "rotation": "auto", "desc": "Map ON s20000 Pair 2 (B->A): Original DLL A (Rep 2)"},
    {"name": "p16_map_s20000_A_r3", "dll": "A", "group": "map_s20000", "pair": 3, "order": "A->B", "start": 20000, "frames": 300, "no_map": False, "rotation": "auto", "desc": "Map ON s20000 Pair 3 (A->B): Original DLL A (Rep 3)"},
    {"name": "p16_map_s20000_B_r3", "dll": "B", "group": "map_s20000", "pair": 3, "order": "A->B", "start": 20000, "frames": 300, "no_map": False, "rotation": "auto", "desc": "Map ON s20000 Pair 3 (A->B): Final Cull DLL B (Rep 3)"},

    # 2. Control pair Map OFF (start=20000, --no-map, 180 deg)
    {"name": "p16_nomap_s20000_A_r1", "dll": "A", "group": "nomap_s20000", "pair": 1, "order": "A->B", "start": 20000, "frames": 300, "no_map": True, "rotation": "auto", "desc": "Map OFF Control Pair (A->B): Original DLL A"},
    {"name": "p16_nomap_s20000_B_r1", "dll": "B", "group": "nomap_s20000", "pair": 1, "order": "A->B", "start": 20000, "frames": 300, "no_map": True, "rotation": "auto", "desc": "Map OFF Control Pair (A->B): Final Cull DLL B"},

    # 3. Orientation 0 deg verification (start=0, frames=150, Map ON, 0 deg input clip)
    {"name": "p16_rot0_s3000_B", "dll": "B", "group": "rot0_s3000", "pair": 1, "order": "B", "start": 0, "frames": 150, "no_map": False, "rotation": "0", "video": str(OUT_DIR / "clip_4k_0deg.mp4"), "desc": "Orientation 0 deg Verification: Final Cull DLL B"},
]


def verify_output_ffprobe(mp4_path: Path, expected_frames: int = 300, expected_rot: str = "auto") -> dict:
    if not mp4_path.exists():
        return {"valid": False, "error": "File does not exist"}

    cmd_v = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,profile,pix_fmt,color_space,color_transfer,color_primaries,duration,nb_read_frames:stream_side_data=rotation",
        "-count_frames", "-of", "json", str(mp4_path)
    ]
    cmd_a = [
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,channels,sample_rate,duration,nb_read_frames",
        "-count_frames", "-of", "json", str(mp4_path)
    ]

    try:
        rv = subprocess.run(cmd_v, capture_output=True, text=True, check=True)
        data_v = json.loads(rv.stdout)
        st_v = data_v["streams"][0]

        ra = subprocess.run(cmd_a, capture_output=True, text=True, check=True)
        data_a = json.loads(ra.stdout)
        st_a = data_a["streams"][0]

        v_frames = int(st_v.get("nb_read_frames", -1))
        v_dur = float(st_v.get("duration", -1.0))
        a_dur = float(st_a.get("duration", -1.0))
        dur_delta_ms = abs(v_dur - a_dur) * 1000.0

        side_data = st_v.get("side_data_list", [])
        rot = None
        for sd in side_data:
            if "rotation" in sd:
                rot = sd["rotation"]

        is_hevc = st_v.get("codec_name") == "hevc"
        is_p010 = st_v.get("pix_fmt") in ("yuv420p10le", "p010le")
        is_hlg = st_v.get("color_transfer") == "arib-std-b67"
        frames_ok = (v_frames == expected_frames)
        if expected_rot == "0":
            rot_ok = (rot is None or int(rot) == 0)
        else:
            rot_ok = (rot in (-180, 180))

        valid = is_hevc and is_p010 and is_hlg and frames_ok and rot_ok and (dur_delta_ms < 50.0)

        return {
            "valid": valid,
            "v_frames": v_frames,
            "v_dur_s": round(v_dur, 3),
            "a_dur_s": round(a_dur, 3),
            "dur_delta_ms": round(dur_delta_ms, 1),
            "codec": st_v.get("codec_name"),
            "profile": st_v.get("profile"),
            "pix_fmt": st_v.get("pix_fmt"),
            "color_transfer": st_v.get("color_transfer"),
            "color_space": st_v.get("color_space"),
            "displaymatrix_rotation": rot,
            "audio_codec": st_a.get("codec_name"),
            "file_size_bytes": mp4_path.stat().st_size,
        }
    except Exception as ex:
        return {"valid": False, "error": str(ex)}


def parse_export_log(log_path: Path) -> dict:
    info = {}
    if not log_path.exists():
        return info
    text = log_path.read_text(encoding="utf-8", errors="replace")

    m_native = re.search(r"NVENC D3D11 pipeline initialized \(([^)]+)\)", text)
    if m_native:
        info["native_init"] = m_native.group(1)

    m_stats = re.search(
        r"\[NVIDIA PIPELINE STATS\] frames=(\d+) wall=([\d\.]+)s fps=([\d\.]+) "
        r"decode_ms=([\d\.]+) telem_ms=([\d\.]+) hud_d2d_ms=([\d\.]+) "
        r"vp_composite_ms=([\d\.]+) nvenc_submit_ms=([\d\.]+) bitstream_ms=([\d\.]+) vram_mb=([\d\.]+)",
        text,
    )
    if m_stats:
        info["pipe_frames"] = int(m_stats.group(1))
        info["pipe_wall_s"] = float(m_stats.group(2))
        info["pipe_fps"] = float(m_stats.group(3))
        info["decode_ms"] = float(m_stats.group(4))
        info["telem_ms"] = float(m_stats.group(5))
        info["hud_d2d_ms"] = float(m_stats.group(6))
        info["vp_composite_ms"] = float(m_stats.group(7))
        info["nvenc_submit_ms"] = float(m_stats.group(8))
        info["bitstream_ms"] = float(m_stats.group(9))
        info["vram_mb"] = float(m_stats.group(10))

    m_rot = re.search(r"\[NVIDIA ROTATION FINALIZATION\] ([^\n]+)", text)
    if m_rot:
        info["rotation"] = m_rot.group(1)

    return info


def run_benchmark_item(item: dict, out_dir: Path, skip_exec: bool = False) -> dict:
    name = item["name"]
    dll_key = item["dll"]
    start_f = item["start"]
    frames = item["frames"]
    no_map = item["no_map"]
    rot_arg = item["rotation"]
    video_arg = item.get("video")
    desc = item["desc"]

    dll_path = DLL_B if dll_key == "B" else DLL_A
    prefix = out_dir / name
    out_mp4 = out_dir / f"{name}.mp4"
    out_log = out_dir / f"{name}.log"
    res_json = out_dir / f"{name}_result.json"
    mon_json = out_dir / f"{name}_mon.json"

    env = os.environ.copy()
    env["TELEM_NVENC_DLL_OVERRIDE"] = str(dll_path)

    cmd = [
        sys.executable,
        str(MONITOR_PY),
        str(prefix),
        "--",
        sys.executable,
        str(BENCH_PY),
        str(out_dir),
        "--start", str(start_f),
        "--frames", str(frames),
        "--rotation", str(rot_arg),
        "--name", name,
        "--unthrottle",
    ]
    if video_arg:
        cmd.extend(["--video", str(video_arg)])
    if no_map:
        cmd.append("--no-map")

    if not skip_exec:
        print("\n" + "=" * 80, flush=True)
        print(f"[P1.6 BENCHMARK RUN] {name} | {desc}", flush=True)
        print(f"  DLL: {dll_path.name}", flush=True)
        print(f"  Start: {start_f} | Frames: {frames} | NoMap: {no_map} | Rotation: {rot_arg}", flush=True)
        print(f"  Command: {' '.join(cmd)}", flush=True)
        print("=" * 80, flush=True)

        t0 = time.time()
        proc = subprocess.Popen(cmd, env=env)
        pid = proc.pid
        print(f"[ACTIVE SUPERVISION] Monitor wrapper PID={pid}", flush=True)

        while proc.poll() is None:
            time.sleep(2.0)

        rc = proc.returncode
        dt_wall = round(time.time() - t0, 2)
        print(f"[ACTIVE SUPERVISION] Finished wrapper PID={pid} | ReturnCode={rc} | WallTime={dt_wall}s", flush=True)
    else:
        mon_tmp = json.loads(mon_json.read_text(encoding="utf-8")) if mon_json.exists() else {}
        rc = mon_tmp.get("exit_code", 0)
        dt_wall = mon_tmp.get("wall_s", 0.0)

    res_data = json.loads(res_json.read_text(encoding="utf-8")) if res_json.exists() else {}
    mon_data = json.loads(mon_json.read_text(encoding="utf-8")) if mon_json.exists() else {}
    log_data = parse_export_log(out_log)
    ff_data = verify_output_ffprobe(out_mp4, expected_frames=frames, expected_rot=rot_arg)

    samples = mon_data.get("samples", [])
    gpu_summary = {
        "max_vram_mb": max((s.get("vram_mb", 0.0) for s in samples), default=0.0),
        "max_ram_mb": max((s.get("proc_ram_mb", 0.0) for s in samples), default=0.0),
        "max_gpu_pct": max((s.get("gpu_pct", 0.0) for s in samples), default=0.0),
        "max_enc_pct": max((s.get("enc_pct", 0.0) for s in samples), default=0.0),
        "max_dec_pct": max((s.get("dec_pct", 0.0) for s in samples), default=0.0),
    }

    passed = (rc == 0) and out_mp4.exists() and ff_data.get("valid", False)
    status_str = "PASS" if passed else "FAIL"
    print(
        f"[STATUS] {status_str} | {name} | bench_pid={mon_data.get('pid')} | steady_fps={res_data.get('steady_fps')} | "
        f"encode_fps={res_data.get('encode_phase_fps')} | pipe_fps={log_data.get('pipe_fps')} | "
        f"wall_fps={res_data.get('wall_fps')} | hud_d2d_ms={log_data.get('hud_d2d_ms')} | "
        f"bitstream_ms={log_data.get('bitstream_ms')} | max_vram={gpu_summary['max_vram_mb']}MB | ffprobe_valid={ff_data.get('valid')}",
        flush=True,
    )

    return {
        "name": name,
        "desc": desc,
        "group": item["group"],
        "pair": item["pair"],
        "pair_order": item["order"],
        "dll_variant": "DLL_B_Cull" if dll_key == "B" else "DLL_A_P400",
        "dll_path": str(dll_path),
        "dll_sha256": SHA_B if dll_key == "B" else SHA_A,
        "bench_pid": mon_data.get("pid"),
        "start_frame": start_f,
        "frames": frames,
        "no_map": no_map,
        "rotation_arg": rot_arg,
        "status": status_str,
        "exit_code": rc,
        "wall_time_s": dt_wall,
        "steady_fps": res_data.get("steady_fps"),
        "encode_phase_fps": res_data.get("encode_phase_fps"),
        "wall_fps": res_data.get("wall_fps"),
        "t_first_progress_s": res_data.get("t_first_progress_s"),
        "t_finalize_s": res_data.get("t_finalize_s"),
        "pipeline_stats": log_data,
        "gpu_telemetry": gpu_summary,
        "ffprobe": ff_data,
    }


def main() -> int:
    only_name = sys.argv[1] if len(sys.argv) > 1 else None
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for item in MATRIX:
        skip = (only_name is not None and item["name"] != only_name)
        r = run_benchmark_item(item, OUT_DIR, skip_exec=skip)
        results.append(r)

    map_a = [r for r in results if r["group"] == "map_s20000" and r["dll_variant"] == "DLL_A_P400"]
    map_b = [r for r in results if r["group"] == "map_s20000" and r["dll_variant"] == "DLL_B_Cull"]

    def avg(lst, key):
        vals = [x[key] for x in lst if x.get(key) is not None]
        return round(statistics.mean(vals), 2) if vals else None

    def avg_pipe(lst, key):
        vals = [x["pipeline_stats"].get(key) for x in lst if x.get("pipeline_stats", {}).get(key) is not None]
        return round(statistics.mean(vals), 2) if vals else None

    summary = {
        "map_s20000_summary": {
            "dll_a_steady_fps_mean": avg(map_a, "steady_fps"),
            "dll_b_steady_fps_mean": avg(map_b, "steady_fps"),
            "dll_a_encode_fps_mean": avg(map_a, "encode_phase_fps"),
            "dll_b_encode_fps_mean": avg(map_b, "encode_phase_fps"),
            "dll_a_pipe_fps_mean": avg_pipe(map_a, "pipe_fps"),
            "dll_b_pipe_fps_mean": avg_pipe(map_b, "pipe_fps"),
            "dll_a_wall_fps_mean": avg(map_a, "wall_fps"),
            "dll_b_wall_fps_mean": avg(map_b, "wall_fps"),
            "dll_a_hud_d2d_ms_mean": avg_pipe(map_a, "hud_d2d_ms"),
            "dll_b_hud_d2d_ms_mean": avg_pipe(map_b, "hud_d2d_ms"),
            "dll_a_bitstream_ms_mean": avg_pipe(map_a, "bitstream_ms"),
            "dll_b_bitstream_ms_mean": avg_pipe(map_b, "bitstream_ms"),
        },
        "runs": results,
    }

    summary_path = OUT_DIR / "benchmark_p16_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n[P1.6 BENCHMARK SUMMARY SAVED]", summary_path, flush=True)
    print(json.dumps(summary["map_s20000_summary"], indent=2), flush=True)
    return 0 if all(r["status"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
