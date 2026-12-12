"""Controlled A/B/A CUDA 1080p diagnostic harness for RTX 5070 Ti (P10.59L6).

Compares identical 300-frame legacy_cuda exports & isolated CUDA pipeline stages between:
  A  - previous Gyan FFmpeg binary (--gyan-ffmpeg)
  B  - current SportCamHUD GPL L3 FFmpeg binary (runtime/common/ffmpeg/ffmpeg.exe)
  A2 - repeat Gyan FFmpeg run (to rule out thermal/boost/cache drift)

Production runtime files in runtime/ are NEVER modified; the script isolates FFmpeg
selection via SC_H_NVIDIA_FFMPEG_EXE inside dedicated child runs and keeps all outputs,
userdata, and telemetry caches inside --out-dir on a local fast disk (rejects UNC/SMB paths).

Usage example on RTX 5070 Ti:
    py -3.14 tools/rtx_cuda_aba_diag.py C:\\_LOCAL_DIAG\\rtx_aba ^
        --video D:\\LocalMedia\\GX020079.MP4 ^
        --fit D:\\LocalMedia\\Morning_Ride.fit ^
        --gyan-ffmpeg C:\\Tools\\ffmpeg-gyan\\bin\\ffmpeg.exe
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _reject_network_path(p: Path, label: str) -> None:
    s = str(p)
    if s.startswith("\\\\") or s.startswith("//"):
        raise ValueError(f"{label} must reside on a local fast disk, not a UNC/SMB network path: {p}")
    drive = os.path.splitdrive(s)[0]
    if sys.platform == "win32" and drive:
        import ctypes
        dt = ctypes.windll.kernel32.GetDriveTypeW(drive + "\\")
        if dt == 4:  # DRIVE_REMOTE
            raise ValueError(f"{label} must reside on a local fast disk, not a mapped SMB network drive ({drive}): {p}")


def _ffmpeg_banner(ffmpeg_exe: Path) -> str:
    r = subprocess.run([str(ffmpeg_exe), "-version"], capture_output=True, text=True, timeout=15)
    lines = (r.stdout or r.stderr or "").splitlines()
    return "\n".join(lines[:4])


def _ffprobe_metrics(ffprobe_exe: Path, mp4: Path) -> dict:
    cmd = [
        str(ffprobe_exe), "-v", "error",
        "-show_entries", "format=bit_rate,duration,size:stream=codec_type,codec_name,width,height,bit_rate,nb_frames,pix_fmt,avg_frame_rate",
        "-of", "json", str(mp4),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        return {"error": r.stderr.strip()}
    info = json.loads(r.stdout)
    fmt = info.get("format", {})
    v_streams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    v = v_streams[0] if v_streams else {}
    return {
        "file_bytes": mp4.stat().st_size if mp4.is_file() else 0,
        "format_bitrate_mbps": round(float(fmt.get("bit_rate") or 0) / 1e6, 3),
        "video_bitrate_mbps": round(float(v.get("bit_rate") or 0) / 1e6, 3),
        "duration_s": float(fmt.get("duration") or 0),
        "codec": v.get("codec_name"),
        "pix_fmt": v.get("pix_fmt"),
        "resolution": f"{v.get('width')}x{v.get('height')}",
        "frames": int(v.get("nb_frames") or 0),
    }


def _extract_rc_params(export_log_text: str) -> dict:
    flags = {}
    for line in export_log_text.splitlines():
        if "ffmpeg.exe" in line.lower() and "-c:v" in line:
            tokens = line.split()
            for flag in ("-c:v", "-preset", "-tune", "-rc", "-cq", "-b:v", "-maxrate", "-bufsize", "-rc-lookahead", "-spatial-aq", "-temporal-aq", "-b_ref_mode", "-pix_fmt"):
                if flag in tokens:
                    idx = tokens.index(flag)
                    flags[flag] = tokens[idx + 1] if idx + 1 < len(tokens) else ""
            flags["full_cmd_sample"] = line.strip()[:1200]
            break
    return flags


def _run_app_export_arm(
    arm_name: str,
    ffmpeg_exe: Path,
    arm_dir: Path,
    *,
    video: Path,
    fit: str,
    layout: Path,
    frames: int,
    start: int,
    resolution: str,
    codec: str,
    quality: str,
    bitrate: str,
    ffprobe_exe: Path,
) -> dict:
    arm_dir.mkdir(parents=True, exist_ok=True)
    log_copy = arm_dir / "export.log"
    shared_cache = arm_dir.parent.parent / "shared_cache"
    shared_cache.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["SC_H_NVIDIA_FFMPEG_EXE"] = str(ffmpeg_exe)
    env["TELEM_NVIDIA_FFMPEG_EXE"] = str(ffmpeg_exe)
    env["SC_H_CACHE_ROOT"] = str(shared_cache)
    env["TELEM_CACHE_ROOT"] = str(shared_cache)
    cmd = [
        sys.executable,
        str(ROOT / "tools" / "nvidia_short_real_export.py"),
        str(arm_dir),
        "--video", str(video),
        "--fit", fit,
        "--layout", str(layout),
        "--encoder", "nv",
        "--backend", "legacy_cuda",
        "--resolution", resolution,
        "--codec", codec,
        "--quality", quality,
        "--bitrate", bitrate,
        "--frames", str(frames),
        "--start", str(start),
        "--log", str(log_copy),
    ]
    t0 = time.perf_counter()
    res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600)
    wall_s = round(time.perf_counter() - t0, 3)
    (arm_dir / "harness_stdout.log").write_text((res.stdout or "") + "\n" + (res.stderr or ""), encoding="utf-8")

    stats_file = arm_dir / "export_stats.json"
    stats_obj = json.loads(stats_file.read_text(encoding="utf-8")) if stats_file.is_file() else {}
    raw_stats = stats_obj.get("stats") or {}
    out_mp4 = arm_dir / "nvidia_short_export.mp4"
    probe = _ffprobe_metrics(ffprobe_exe, out_mp4) if out_mp4.is_file() else {}
    log_txt = log_copy.read_text(encoding="utf-8", errors="replace") if log_copy.is_file() else ""

    return {
        "arm": arm_name,
        "ffmpeg": str(ffmpeg_exe),
        "version_banner": _ffmpeg_banner(ffmpeg_exe),
        "returncode": res.returncode,
        "harness_wall_s": wall_s,
        "export_wall_s": stats_obj.get("wall_s"),
        "stats_summary": {
            "render_fps": raw_stats.get("render_fps") or raw_stats.get("pipeline_fps"),
            "real_export_fps": raw_stats.get("real_export_fps"),
            "user_effective_fps": raw_stats.get("user_effective_fps"),
            "frame_render_seconds": raw_stats.get("frame_render_seconds"),
            "hud_compose_seconds": raw_stats.get("hud_compose_seconds") or raw_stats.get("hud_prep_seconds"),
            "finalization_seconds": raw_stats.get("finalization_seconds"),
            "mux_seconds": raw_stats.get("mux_seconds"),
            "rate_control": raw_stats.get("rate_control"),
        },
        "ffprobe": probe,
        "rc_flags": _extract_rc_params(log_txt),
        "raw_stats": raw_stats,
    }


def _bench_stage(label: str, cmd: list[str], frames: int) -> dict:
    t0 = time.perf_counter()
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    elapsed = round(time.perf_counter() - t0, 4)
    fps = round(frames / elapsed, 2) if elapsed > 0 and res.returncode == 0 else 0.0
    m = re.findall(r"speed=\s*([0-9.]+)x", (res.stderr or "") + (res.stdout or ""))
    return {
        "stage": label,
        "returncode": res.returncode,
        "wall_s": elapsed,
        "fps": fps,
        "ffmpeg_last_speed": float(m[-1]) if m else None,
        "stderr_tail": (res.stderr or "").splitlines()[-8:],
    }


def _run_stage_breakdown(
    arm_name: str,
    ffmpeg_exe: Path,
    video: Path,
    frames: int,
    bitrate: str,
    out_dir: Path,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    ff = str(ffmpeg_exe)
    vid = str(video)
    n = str(frames)
    rgba_tmp = out_dir / "synthetic_hud_1920x1080.rgba"
    if not rgba_tmp.is_file():
        # Static valid 1080p overlay buffer once so stage 3 isolates hwupload_cuda + overlay_cuda without HUD Python cost
        subprocess.run(
            [ff, "-y", "-f", "lavfi", "-i", "color=c=black@0.0:s=1920x1080:r=30",
             "-frames:v", "1", "-pix_fmt", "rgba", "-f", "rawvideo", str(rgba_tmp)],
            check=True, capture_output=True, timeout=30,
        )
    hud_loop_args = [
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", "1920x1080", "-r", "30",
        "-stream_loop", str(max(1, frames - 1)), "-i", str(rgba_tmp),
    ]

    stages = []
    # 1. NVDEC decode only
    stages.append(_bench_stage(
        "1_nvdec_decode_only",
        [ff, "-y", "-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", vid, "-frames:v", n, "-f", "null", "-"],
        frames,
    ))
    # 2. NVDEC + scale_cuda 1080p yuv420p
    stages.append(_bench_stage(
        "2_nvdec_plus_scale_cuda",
        [ff, "-y", "-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", vid,
         "-vf", "scale_cuda=1920:1080:format=yuv420p:use_filters=0", "-frames:v", n, "-f", "null", "-"],
        frames,
    ))
    # 3. NVDEC + scale_cuda + hwupload_cuda + overlay_cuda + cuda_visible_window (transfer + CUDA filter graph, no NVENC)
    fc = (
        "[0:v]scale_cuda=1920:1080:format=yuv420p:use_filters=0[base];"
        "[1:v]setpts=PTS-STARTPTS,format=rgba,format=yuva420p,hwupload_cuda[ov];"
        "[base][ov]overlay_cuda=x=0:y=0:shortest=1,crop=1920:1080:0:0,scale_cuda=1920:1080:format=p010:use_filters=0:passthrough=0[vtemp]"
    )
    stages.append(_bench_stage(
        "3_nvdec_scale_hwupload_overlay_cuda_no_nvenc",
        [ff, "-y", "-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", vid, *hud_loop_args,
         "-filter_complex", fc, "-map", "[vtemp]", "-frames:v", n, "-f", "null", "-"],
        frames,
    ))
    # 4a. Full CUDA filter + NVENC using app's exact flags (-rc vbr -cq 24 -b:v bitrate -maxrate bitrate)
    out_app_rc = out_dir / "stage4a_app_rc_cq24.mp4"
    stages.append(_bench_stage(
        "4a_full_cuda_nvenc_app_rc_vbr_cq24",
        [ff, "-y", "-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", vid, *hud_loop_args,
         "-filter_complex", fc, "-map", "[vtemp]", "-c:v", "hevc_nvenc", "-preset", "p1", "-tune", "hq",
         "-rc", "vbr", "-cq", "24", "-highbitdepth", "1", "-pix_fmt", "cuda",
         "-b:v", bitrate, "-maxrate", bitrate, "-bufsize", "80M", "-frames:v", n, "-an", str(out_app_rc)],
        frames,
    ))
    # 4b. Full CUDA filter + NVENC with pure VBR target bitrate (-rc vbr without -cq 24 cap)
    out_pure_vbr = out_dir / "stage4b_pure_vbr_target.mp4"
    stages.append(_bench_stage(
        "4b_full_cuda_nvenc_pure_vbr_no_cq",
        [ff, "-y", "-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", vid, *hud_loop_args,
         "-filter_complex", fc, "-map", "[vtemp]", "-c:v", "hevc_nvenc", "-preset", "p1", "-tune", "hq",
         "-rc", "vbr", "-highbitdepth", "1", "-pix_fmt", "cuda",
         "-b:v", bitrate, "-maxrate", bitrate, "-bufsize", "80M", "-frames:v", n, "-an", str(out_pure_vbr)],
        frames,
    ))
    ffprobe_exe = ffmpeg_exe.with_name("ffprobe.exe")
    if not ffprobe_exe.is_file():
        ffprobe_exe = ROOT / "runtime" / "common" / "ffmpeg" / "ffprobe.exe"
    return {
        "arm": arm_name,
        "ffmpeg": str(ffmpeg_exe),
        "stages": stages,
        "stage4a_probe": _ffprobe_metrics(ffprobe_exe, out_app_rc) if out_app_rc.is_file() else {},
        "stage4b_probe": _ffprobe_metrics(ffprobe_exe, out_pure_vbr) if out_pure_vbr.is_file() else {},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Controlled RTX 5070 Ti CUDA 1080p 300-frame A/B/A diagnostics")
    ap.add_argument("out_dir", type=Path, help="Local fast-disk output folder for diagnostic artifacts")
    ap.add_argument("--video", type=Path, required=True, help="Local video file (not SMB)")
    ap.add_argument("--fit", default="", help="Local FIT telemetry file (optional)")
    ap.add_argument("--layout", type=Path, default=ROOT / "def_layout.json")
    ap.add_argument("--gyan-ffmpeg", type=Path, required=True, help="Path to reference Gyan ffmpeg.exe (Arm A)")
    ap.add_argument("--gpl-ffmpeg", type=Path, default=ROOT / "runtime" / "common" / "ffmpeg" / "ffmpeg.exe",
                    help="Path to SportCamHUD GPL L3 ffmpeg.exe (Arm B)")
    ap.add_argument("--frames", type=int, default=300)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--resolution", default="1080p")
    ap.add_argument("--codec", default="hevc_main10")
    ap.add_argument("--quality", default="P1")
    ap.add_argument("--bitrate", default="40M")
    args = ap.parse_args()

    out_dir = args.out_dir.resolve()
    video = args.video.resolve()
    layout = args.layout.resolve()
    gyan_ff = args.gyan_ffmpeg.resolve()
    gpl_ff = args.gpl_ffmpeg.resolve()

    _reject_network_path(out_dir, "--out-dir")
    _reject_network_path(video, "--video")
    if args.fit:
        _reject_network_path(Path(args.fit).resolve(), "--fit")

    for label, p in [("--video", video), ("--layout", layout), ("--gyan-ffmpeg", gyan_ff), ("--gpl-ffmpeg", gpl_ff)]:
        if not p.is_file():
            raise FileNotFoundError(f"Missing {label}: {p}")

    out_dir.mkdir(parents=True, exist_ok=True)
    # Pin an identical copy of layout so nothing can mutate it across A / B / A2
    pinned_layout = out_dir / "pinned_layout.json"
    shutil.copy2(layout, pinned_layout)
    ffprobe_exe = ROOT / "runtime" / "common" / "ffmpeg" / "ffprobe.exe"

    arms = [("A1_gyan", gyan_ff), ("B_gpl_l3", gpl_ff), ("A2_gyan", gyan_ff)]
    sys.path.insert(0, str(ROOT))
    from src.ffmpeg.nvidia_config import resolve_nvenc_ffmpeg_params
    from src.ffmpeg.command_builder import append_bitrate_args

    rc_preview = {}
    for label, ff in (("A_gyan", gyan_ff), ("B_gpl_l3", gpl_ff)):
        is_10b = "main10" in args.codec.lower()
        nvp = resolve_nvenc_ffmpeg_params(args.codec, args.quality, is_10bit=is_10b, ffmpeg_exe=str(ff), log=False)
        full_args = append_bitrate_args(list(nvp["ffmpeg_args"]), "nv", args.bitrate)
        rc_preview[label] = {
            "profile": nvp["profile_name"],
            "ffmpeg_args": full_args,
        }

    app_results = []
    stage_results = []
    for arm_name, ff in arms:
        print(f"[RTX ABA] Running full-app legacy_cuda export arm={arm_name} ffmpeg={ff}", flush=True)
        app_results.append(_run_app_export_arm(
            arm_name, ff, out_dir / "app" / arm_name,
            video=video, fit=args.fit, layout=pinned_layout,
            frames=args.frames, start=args.start, resolution=args.resolution,
            codec=args.codec, quality=args.quality, bitrate=args.bitrate,
            ffprobe_exe=ffprobe_exe,
        ))
        print(f"[RTX ABA] Running CUDA stage breakdown arm={arm_name}", flush=True)
        stage_results.append(_run_stage_breakdown(
            arm_name, ff, video, args.frames, args.bitrate, out_dir / "stages" / arm_name,
        ))

    report = {
        "frames": args.frames,
        "resolution": args.resolution,
        "bitrate": args.bitrate,
        "codec": args.codec,
        "quality": args.quality,
        "video": str(video),
        "rate_control_resolved": rc_preview,
        "app_aba": app_results,
        "stage_breakdown_aba": stage_results,
    }
    report_path = out_dir / "rtx_cuda_aba_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[RTX ABA] Saved report: {report_path}", flush=True)
    return 0 if all(a["returncode"] == 0 for a in app_results) else 1


if __name__ == "__main__":
    sys.exit(main())
