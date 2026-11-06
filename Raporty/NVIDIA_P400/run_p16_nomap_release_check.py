"""SportCamHUD P400 Release Check: 3 Interleaved Pairs (A/B, B/A, A/B) Map OFF on Final P1.6 DLL
Compares:
  Baseline (DLL A): runtime/nvidia/bin/telem_nvenc_p400.dll (sha256=b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b)
  Final Cull (DLL B): runtime/nvidia/bin/telem_nvenc_p400_cull.dll (sha256=ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234)
Segment: start=20000, frames=300, --no-map, 4K HEVC Main10 HLG, Fast, 40M.
Supervised every 5s via monitor.py.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "Raporty" / "NVIDIA_P400" / "benchmark_release_check"
MONITOR_PY = ROOT / "Raporty" / "NVIDIA_P400" / "monitor.py"
BENCH_PY = ROOT / "Raporty" / "NVIDIA_P400" / "bench.py"

DLL_A = ROOT / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400.dll"
DLL_B = ROOT / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400_cull.dll"

EXPECTED_SHA_A = "b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b"
EXPECTED_SHA_B = "ca63aa129c18cc159eb31f5540b2bfbfa1e74bd91020b4142b5eb0a49d7f1234"

MATRIX = [
    # Pair 1: A -> B
    {"name": "rel_nomap_s20000_A_r1", "dll": "A", "pair": 1, "order": "A->B", "start": 20000, "frames": 300, "no_map": True, "desc": "Map OFF Pair 1 (A->B): Baseline DLL A (Rep 1)"},
    {"name": "rel_nomap_s20000_B_r1", "dll": "B", "pair": 1, "order": "A->B", "start": 20000, "frames": 300, "no_map": True, "desc": "Map OFF Pair 1 (A->B): Final P1.6 Cull DLL B (Rep 1)"},
    # Pair 2: B -> A
    {"name": "rel_nomap_s20000_B_r2", "dll": "B", "pair": 2, "order": "B->A", "start": 20000, "frames": 300, "no_map": True, "desc": "Map OFF Pair 2 (B->A): Final P1.6 Cull DLL B (Rep 2)"},
    {"name": "rel_nomap_s20000_A_r2", "dll": "A", "pair": 2, "order": "B->A", "start": 20000, "frames": 300, "no_map": True, "desc": "Map OFF Pair 2 (B->A): Baseline DLL A (Rep 2)"},
    # Pair 3: A -> B
    {"name": "rel_nomap_s20000_A_r3", "dll": "A", "pair": 3, "order": "A->B", "start": 20000, "frames": 300, "no_map": True, "desc": "Map OFF Pair 3 (A->B): Baseline DLL A (Rep 3)"},
    {"name": "rel_nomap_s20000_B_r3", "dll": "B", "pair": 3, "order": "A->B", "start": 20000, "frames": 300, "no_map": True, "desc": "Map OFF Pair 3 (A->B): Final P1.6 Cull DLL B (Rep 3)"},
]


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify_output_ffprobe(mp4_path: Path, expected_frames: int = 300) -> dict:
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

    return info


def run_item(item: dict, out_dir: Path) -> dict:
    name = item["name"]
    dll_key = item["dll"]
    start_f = item["start"]
    frames = item["frames"]
    no_map = item["no_map"]
    desc = item["desc"]

    dll_path = DLL_B if dll_key == "B" else DLL_A
    actual_sha = sha256_file(dll_path)
    expected_sha = EXPECTED_SHA_B if dll_key == "B" else EXPECTED_SHA_A
    assert actual_sha == expected_sha, f"SHA-256 mismatch for {dll_path}: {actual_sha} != {expected_sha}"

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
        "--name", name,
        "--unthrottle",
        "--no-map",
    ]

    print("\n" + "=" * 80, flush=True)
    print(f"[RELEASE CHECK MAP OFF] {name} | {desc}", flush=True)
    print(f"  DLL: {dll_path.name} (sha256={actual_sha})", flush=True)
    print(f"  Command: {' '.join(cmd)}", flush=True)
    print("=" * 80, flush=True)

    t0 = time.time()
    proc = subprocess.Popen(cmd, env=env)
    pid = proc.pid
    print(f"[ACTIVE SUPERVISION] Wrapper PID={pid}", flush=True)

    while proc.poll() is None:
        time.sleep(2.0)

    rc = proc.returncode
    dt_wall = round(time.time() - t0, 2)
    print(f"[ACTIVE SUPERVISION] Finished wrapper PID={pid} | ReturnCode={rc} | WallTime={dt_wall}s", flush=True)

    res_data = json.loads(res_json.read_text(encoding="utf-8")) if res_json.exists() else {}
    mon_data = json.loads(mon_json.read_text(encoding="utf-8")) if mon_json.exists() else {}
    log_data = parse_export_log(out_log)
    ff_data = verify_output_ffprobe(out_mp4, expected_frames=frames)

    samples = mon_data.get("samples", [])
    max_vram_mb = max((s.get("vram_mb", 0.0) for s in samples), default=0.0)
    max_ram_mb = max((s.get("proc_ram_mb", 0.0) for s in samples), default=0.0)

    passed = (rc == 0) and out_mp4.exists() and ff_data.get("valid", False)
    status_str = "PASS" if passed else "FAIL"
    print(
        f"[STATUS] {status_str} | {name} | bench_pid={mon_data.get('pid')} | "
        f"steady_fps={res_data.get('steady_fps')} | encode_phase_fps={res_data.get('encode_phase_fps')} | "
        f"pipe_fps={log_data.get('pipe_fps')} | wall_fps={res_data.get('wall_fps')} | "
        f"hud_d2d_ms={log_data.get('hud_d2d_ms')} | bitstream_ms={log_data.get('bitstream_ms')} | "
        f"max_vram={max_vram_mb}MB | ffprobe_valid={ff_data.get('valid')}",
        flush=True,
    )

    return {
        "name": name,
        "desc": desc,
        "pair": item["pair"],
        "pair_order": item["order"],
        "dll_variant": "DLL_B_Cull_P16" if dll_key == "B" else "DLL_A_P400",
        "dll_path": str(dll_path),
        "dll_sha256": actual_sha,
        "bench_pid": mon_data.get("pid"),
        "start_frame": start_f,
        "frames": frames,
        "no_map": no_map,
        "status": status_str,
        "exit_code": rc,
        "wall_time_s": dt_wall,
        "steady_fps": res_data.get("steady_fps"),
        "encode_phase_fps": res_data.get("encode_phase_fps"),
        "pipe_fps": log_data.get("pipe_fps"),
        "wall_fps": res_data.get("wall_fps"),
        "hud_d2d_ms": log_data.get("hud_d2d_ms"),
        "bitstream_ms": log_data.get("bitstream_ms"),
        "decode_ms": log_data.get("decode_ms"),
        "max_vram_mb": max_vram_mb,
        "max_ram_mb": max_ram_mb,
        "ffprobe": ff_data,
    }


def stats_block(runs: list[dict], key: str) -> dict:
    vals = [float(r[key]) for r in runs if r.get(key) is not None]
    return {
        "values": vals,
        "mean": round(statistics.mean(vals), 2),
        "median": round(statistics.median(vals), 2),
        "stdev": round(statistics.stdev(vals), 2) if len(vals) > 1 else 0.0,
        "min": round(min(vals), 2),
        "max": round(max(vals), 2),
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for item in MATRIX:
        results.append(run_item(item, OUT_DIR))

    runs_a = [r for r in results if r["dll_variant"] == "DLL_A_P400"]
    runs_b = [r for r in results if r["dll_variant"] == "DLL_B_Cull_P16"]

    agg = {
        "DLL_A_P400": {
            "steady_fps": stats_block(runs_a, "steady_fps"),
            "encode_phase_fps": stats_block(runs_a, "encode_phase_fps"),
            "pipe_fps": stats_block(runs_a, "pipe_fps"),
            "wall_fps": stats_block(runs_a, "wall_fps"),
            "hud_d2d_ms": stats_block(runs_a, "hud_d2d_ms"),
            "bitstream_ms": stats_block(runs_a, "bitstream_ms"),
        },
        "DLL_B_Cull_P16": {
            "steady_fps": stats_block(runs_b, "steady_fps"),
            "encode_phase_fps": stats_block(runs_b, "encode_phase_fps"),
            "pipe_fps": stats_block(runs_b, "pipe_fps"),
            "wall_fps": stats_block(runs_b, "wall_fps"),
            "hud_d2d_ms": stats_block(runs_b, "hud_d2d_ms"),
            "bitstream_ms": stats_block(runs_b, "bitstream_ms"),
        },
        "runs": results,
    }

    summary_path = OUT_DIR / "nomap_release_check_summary.json"
    summary_path.write_text(json.dumps(agg, indent=2), encoding="utf-8")
    print("\n[RELEASE CHECK SUMMARY SAVED]", summary_path, flush=True)
    print(json.dumps({"DLL_A_P400": agg["DLL_A_P400"], "DLL_B_Cull_P16": agg["DLL_B_Cull_P16"]}, indent=2), flush=True)
    return 0 if all(r["status"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
