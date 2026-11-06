"""SportCamHUD P400: Benchmark A/B Orchestrator for P1.4 Route Culling
Executes the canonical benchmark matrix comparing:
  DLL A: telem_nvenc_p400.dll (original Pascal DLL)
  DLL B: telem_nvenc_p400_cull.dll (P1.4 route-culled DLL)

Features:
- Active supervision of every test (PID, elapsed time, completed frames, FPS, GPU%, VRAM, RAM)
- Interleaved ordering (A/B and B/A)
- 3 repetitions minimum on the most difficult fragment (frame 20000)
- Control runs with Map OFF
- Extraction of hud_d2d_ms, bitstream_ms, steady_fps, wall_fps
- ffprobe verification of container, audio sync, frame count, and HDR Main10 HLG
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

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "Raporty" / "NVIDIA_P400" / "benchmark_p14"
MONITOR_PY = ROOT / "Raporty" / "NVIDIA_P400" / "monitor.py"
BENCH_PY = ROOT / "Raporty" / "NVIDIA_P400" / "bench.py"

DLL_A = ROOT / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400.dll"
DLL_B = ROOT / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400_cull.dll"

MATRIX = [
    # 1. Start fragment (Frame 3000)
    {"name": "bench_s3000_A", "dll": "A", "start": 3000, "frames": 300, "no_map": False, "desc": "Start s3000 DLL A (Map ON)"},
    {"name": "bench_s3000_B", "dll": "B", "start": 3000, "frames": 300, "no_map": False, "desc": "Start s3000 DLL B Cull (Map ON)"},

    # 2. Most difficult fragment (Frame 20000) - Repetition 1 (B then A)
    {"name": "bench_s20000_B_r1", "dll": "B", "start": 20000, "frames": 300, "no_map": False, "desc": "Difficult s20000 DLL B Cull (Rep 1)"},
    {"name": "bench_s20000_A_r1", "dll": "A", "start": 20000, "frames": 300, "no_map": False, "desc": "Difficult s20000 DLL A (Rep 1)"},

    # 3. Most difficult fragment (Frame 20000) - Repetition 2 (A then B)
    {"name": "bench_s20000_A_r2", "dll": "A", "start": 20000, "frames": 300, "no_map": False, "desc": "Difficult s20000 DLL A (Rep 2)"},
    {"name": "bench_s20000_B_r2", "dll": "B", "start": 20000, "frames": 300, "no_map": False, "desc": "Difficult s20000 DLL B Cull (Rep 2)"},

    # 4. Most difficult fragment (Frame 20000) - Repetition 3 (B then A)
    {"name": "bench_s20000_B_r3", "dll": "B", "start": 20000, "frames": 300, "no_map": False, "desc": "Difficult s20000 DLL B Cull (Rep 3)"},
    {"name": "bench_s20000_A_r3", "dll": "A", "start": 20000, "frames": 300, "no_map": False, "desc": "Difficult s20000 DLL A (Rep 3)"},

    # 5. Far fragment (Frame 40000) (A then B)
    {"name": "bench_s40000_A", "dll": "A", "start": 40000, "frames": 300, "no_map": False, "desc": "Far s40000 DLL A (Map ON)"},
    {"name": "bench_s40000_B", "dll": "B", "start": 40000, "frames": 300, "no_map": False, "desc": "Far s40000 DLL B Cull (Map ON)"},

    # 6. Control runs (Map OFF)
    {"name": "bench_s20000_nomap_A", "dll": "A", "start": 20000, "frames": 300, "no_map": True, "desc": "Control s20000 DLL A (Map OFF)"},
    {"name": "bench_s20000_nomap_B", "dll": "B", "start": 20000, "frames": 300, "no_map": True, "desc": "Control s20000 DLL B Cull (Map OFF)"},
]


def verify_output_ffprobe(mp4_path: Path, expected_frames: int = 300) -> dict:
    """Check mp4 output with ffprobe for video & audio compliance."""
    if not mp4_path.exists():
        return {"valid": False, "error": "File does not exist"}

    cmd_v = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,pix_fmt,color_space,color_transfer,color_primaries,duration,nb_read_frames",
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

        is_hevc = st_v.get("codec_name") == "hevc"
        is_p010 = st_v.get("pix_fmt") in ("yuv420p10le", "p010le")
        is_hlg = st_v.get("color_transfer") == "arib-std-b67"
        frames_ok = (v_frames == expected_frames)

        valid = is_hevc and is_p010 and is_hlg and frames_ok and (dur_delta_ms < 50.0)

        return {
            "valid": valid,
            "v_frames": v_frames,
            "v_dur_s": round(v_dur, 3),
            "a_dur_s": round(a_dur, 3),
            "dur_delta_ms": round(dur_delta_ms, 1),
            "codec": st_v.get("codec_name"),
            "pix_fmt": st_v.get("pix_fmt"),
            "color_transfer": st_v.get("color_transfer"),
            "color_space": st_v.get("color_space"),
            "audio_codec": st_a.get("codec_name"),
            "file_size_bytes": mp4_path.stat().st_size,
        }
    except Exception as ex:
        return {"valid": False, "error": str(ex)}


def parse_export_log(log_path: Path) -> dict:
    """Parse telemetry, d2d and nvenc stats from SportCamHUD export log."""
    info = {}
    if not log_path.exists():
        return info
    text = log_path.read_text(encoding="utf-8", errors="replace")

    m_native = re.search(r"NVENC D3D11 pipeline initialized \(([^)]+)\)", text)
    if m_native:
        info["native_init"] = m_native.group(1)

    m_stats = re.search(r"\[NVIDIA PIPELINE STATS\] frames=(\d+) wall=([\d\.]+)s fps=([\d\.]+) decode_ms=([\d\.]+) telem_ms=([\d\.]+) hud_d2d_ms=([\d\.]+) vp_composite_ms=([\d\.]+) nvenc_submit_ms=([\d\.]+) bitstream_ms=([\d\.]+) vram_mb=([\d\.]+)", text)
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

    m_qp = re.search(r"mean_qp=([\d\.]+) median_qp=([\d\.]+) p90_qp=([\d\.]+) p95_qp=([\d\.]+) min_qp=(\d+) max_qp=(\d+)", text)
    if m_qp:
        info["mean_qp"] = float(m_qp.group(1))
        info["max_qp"] = int(m_qp.group(6))

    m_rot = re.search(r"\[NVIDIA ROTATION FINALIZATION\] ([^\n]+)", text)
    if m_rot:
        info["rotation"] = m_rot.group(1)

    return info


def run_benchmark_item(item: dict, out_dir: Path) -> dict:
    name = item["name"]
    dll_key = item["dll"]
    start_f = item["start"]
    frames = item["frames"]
    no_map = item["no_map"]
    desc = item["desc"]

    dll_path = DLL_B if dll_key == "B" else DLL_A
    prefix = out_dir / name
    out_mp4 = out_dir / f"{name}.mp4"
    out_log = out_dir / f"{name}.log"
    res_json = out_dir / f"{name}_result.json"
    mon_json = out_dir / f"{name}_mon.json"

    # Set environment for child process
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
        "--name", name,
        "--unthrottle",
    ]
    if no_map:
        cmd.append("--no-map")

    print("\n" + "=" * 80)
    print(f"[BENCHMARK RUN] {name} | {desc}")
    print(f"  DLL: {dll_path.name}")
    print(f"  Start: {start_f} | Frames: {frames} | NoMap: {no_map}")
    print(f"  Command: {' '.join(cmd)}")
    print("=" * 80)

    t0 = time.time()
    # Run under active monitor
    proc = subprocess.Popen(cmd, env=env)
    pid = proc.pid
    print(f"[ACTIVE SUPERVISION] Benchmark process started, PID={pid}")

    while proc.poll() is None:
        time.sleep(3.0)

    rc = proc.returncode
    dt_wall = round(time.time() - t0, 2)
    print(f"[ACTIVE SUPERVISION] Finished PID={pid} | ReturnCode={rc} | WallTime={dt_wall}s")

    # Load result.json
    res_data = {}
    if res_json.exists():
        try:
            res_data = json.loads(res_json.read_text(encoding="utf-8"))
        except Exception:
            pass

    # Load mon.json
    mon_data = {}
    if mon_json.exists():
        try:
            mon_data = json.loads(mon_json.read_text(encoding="utf-8"))
        except Exception:
            pass

    # Parse export log
    log_data = parse_export_log(out_log)

    # ffprobe verification
    ff_data = verify_output_ffprobe(out_mp4, expected_frames=frames)

    passed = (rc == 0) and out_mp4.exists() and ff_data.get("valid", False)
    status_str = "PASS" if passed else "FAIL"
    print(f"[STATUS] {status_str} | steady_fps={res_data.get('steady_fps')} | wall_fps={res_data.get('wall_fps')} | "
          f"hud_d2d_ms={log_data.get('hud_d2d_ms')} | ffprobe_valid={ff_data.get('valid')}")

    record = {
        "name": name,
        "desc": desc,
        "dll_variant": "DLL_B_Cull" if dll_key == "B" else "DLL_A_P400",
        "dll_path": str(dll_path),
        "dll_sha256": "425dc84507e87256a3bb0d5aab0c8c5216eccf07103bbfa7732706dd853195fe" if dll_key == "B" else "b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b",
        "start_frame": start_f,
        "frames": frames,
        "no_map": no_map,
        "status": status_str,
        "exit_code": rc,
        "wall_time_s": dt_wall,
        "steady_fps": res_data.get("steady_fps"),
        "wall_fps": res_data.get("wall_fps"),
        "t_first_frame_s": res_data.get("t_first_progress_s"),
        "t_finalize_s": res_data.get("t_finalize_s"),
        "hud_d2d_ms": log_data.get("hud_d2d_ms"),
        "bitstream_ms": log_data.get("bitstream_ms"),
        "decode_ms": log_data.get("decode_ms"),
        "vram_mb": log_data.get("vram_mb") or mon_data.get("smi_max", {}).get("vram_mb"),
        "mean_qp": log_data.get("mean_qp"),
        "gpu_3d_pct": mon_data.get("engine_mean_max", {}).get("3D", (None, None))[0],
        "video_enc_pct": mon_data.get("engine_mean_max", {}).get("VideoEncode", (None, None))[0],
        "video_dec_pct": mon_data.get("engine_mean_max", {}).get("VideoDecode", (None, None))[0],
        "cpu_pct": mon_data.get("cpu_total_mean_max", (None, None))[0],
        "proc_ram_mb_max": max([s.get("proc_ram_mb") or 0 for s in mon_data.get("samples", [])] or [None]),
        "ffprobe": ff_data,
    }
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=int, default=-1, help="Run only specific index from MATRIX (0-based)")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    items_to_run = MATRIX if args.index < 0 else [MATRIX[args.index]]
    all_records = []

    summary_json = OUT_DIR / "benchmark_p14_summary.json"
    if summary_json.exists() and args.index >= 0:
        try:
            all_records = json.loads(summary_json.read_text(encoding="utf-8"))
        except Exception:
            all_records = []

    for item in items_to_run:
        rec = run_benchmark_item(item, OUT_DIR)
        # Update or append
        existing = [i for i, r in enumerate(all_records) if r["name"] == rec["name"]]
        if existing:
            all_records[existing[0]] = rec
        else:
            all_records.append(rec)

        summary_json.write_text(json.dumps(all_records, indent=2), encoding="utf-8")

    print("\n" + "=" * 80)
    print("ALL RUNS PROCESSED. SUMMARY SAVED TO:", summary_json)
    print("=" * 80)
    return 0


if __name__ == "__main__":
    sys.exit(main())
