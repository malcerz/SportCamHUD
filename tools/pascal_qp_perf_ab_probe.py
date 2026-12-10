"""Controlled A/B comparison for DELLUCK (Quadro P400) between a baseline revision and current repo.

Runs both revisions in separate isolated child processes using:
- identical HLG video + matched FIT (from SC_H_TEST_MEDIA_HLG / SC_H_TEST_MEDIA_HLG_FIT or CLI);
- identical layout JSON;
- identical snapshot of the map tile cache;
- identical 4K HEVC P3 40M NVENC native options with 300-600 frames;
and separates preparation, startup, active frame rendering, finalization, and total wall time.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _run_child(args_ns: argparse.Namespace) -> int:
    repo = Path(args_ns.repo).resolve()
    os.chdir(repo)
    sys.path.insert(0, str(repo))

    from PySide6.QtWidgets import QApplication
    from src.gui.qt.controller import AppController
    from src.gui.qt.main_window import MainWindow
    from src.gui.layout_manager import normalize_layout

    out_dir = Path(args_ns.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_mp4 = out_dir / "export.mp4"
    csv_path = out_dir / "compression.csv"
    log_path = out_dir / "export.log"

    app = QApplication.instance() or QApplication([])
    ctrl = AppController()
    win = MainWindow()
    win.set_controller(ctrl)

    try:
        if args_ns.layout:
            ctrl.layout = normalize_layout(Path(args_ns.layout).resolve(), 1280, 720)
            ctrl._working_layout_active = True
            ctrl._explicit_layout_override = True

        win._render_tab._populate_nvidia_backends()
        win._render_tab.cmb_encoder.setCurrentText("nv")
        win._render_tab.cmb_nvidia_codec.setCurrentText("HEVC")
        win._render_tab.cmb_nvidia_quality.setCurrentText("P3")
        win._render_tab.cmb_resolution.setCurrentText("4k")
        win._render_tab.cmb_hud_resolution.setCurrentText("Auto")
        win._render_tab.edit_bitrate.setText("40M")
        win._render_tab.chk_hud_preview.setChecked(True)
        win._render_tab.edit_output.setText(str(out_mp4))

        t_prep0 = time.perf_counter()
        ctrl._on_files_selected([args_ns.video], "", args_ns.fit)
        deadline = time.monotonic() + 120.0
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.05)
            state, _ = ctrl.export_readiness_state()
            if state == "ready" and getattr(ctrl, "_prepared_hud_provider", None) is not None:
                break
        else:
            raise RuntimeError("Timeout waiting for export readiness")
        prep_s = time.perf_counter() - t_prep0

        options = win._render_tab._build_options_from_gui()
        options["max_frames"] = args_ns.frames
        options["output"] = str(out_mp4)
        options["nvidia_backend"] = "native_d3d11"
        options["hud_preview"] = True
        options["enable_compression_analysis"] = True
        options["compression_csv_path"] = str(csv_path)
        options["_export_log_path"] = str(log_path)
        options["export_logging_enabled"] = True

        holder: dict = {}
        options["active_process_holder"] = holder
        captured_stats: list = []
        options["compression_stats_out"] = captured_stats

        t0 = time.perf_counter()
        stats = ctrl._render_pipeline(options)
        total_wall_s = time.perf_counter() - t0

        sm = holder.get("stream_metrics") or {}
        frame_render_s = float(sm.get("frame_render_seconds") or 0.0)
        startup_s = float(sm.get("startup_seconds") or 0.0)
        finalization_s = float(sm.get("finalization_seconds") or 0.0)
        pipeline_fps = float(
            sm.get("pipeline_fps")
            or stats.get("pipeline_fps")
            or (args_ns.frames / frame_render_s if frame_render_s > 0 else 0.0)
        )
        comp = captured_stats[0] if captured_stats else holder.get("compression_stats")

        dll_path = None
        for cand in (
            repo / "runtime" / "nvidia" / "bin" / "sc_h_nvenc_p400.dll",
            repo / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400.dll",
        ):
            if cand.is_file():
                dll_path = cand
                break
        dll_sha = hashlib.sha256(dll_path.read_bytes()).hexdigest()[:12] if dll_path else "missing"

        summary = {
            "label": args_ns.label,
            "repo": str(repo),
            "frames": args_ns.frames,
            "dll": dll_path.name if dll_path else None,
            "dll_sha12": dll_sha,
            "prep_s": round(prep_s, 3),
            "startup_s": round(startup_s, 3),
            "frame_render_s": round(frame_render_s, 3),
            "finalization_s": round(finalization_s, 3),
            "total_wall_s": round(total_wall_s, 3),
            "pipeline_fps": round(pipeline_fps, 2),
            "wall_fps": round(args_ns.frames / total_wall_s, 2) if total_wall_s > 0 else 0.0,
            "avg_qp": round(float(getattr(comp, "mean_qp", 0.0) or stats.get("avg_qp") or 0.0), 3),
            "min_qp": int(getattr(comp, "min_qp", 0) or 0),
            "max_qp": int(getattr(comp, "max_qp", 0) or 0),
            "output_bytes": out_mp4.stat().st_size if out_mp4.exists() else 0,
        }
        (out_dir / "result.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(json.dumps(summary), flush=True)
        return 0
    finally:
        win.close()
        if hasattr(ctrl, "cleanup_temporary_resources"):
            try:
                ctrl.cleanup_temporary_resources()
            except Exception:
                pass
        app.processEvents()


def _invoke_isolated(
    *,
    label: str,
    repo: Path,
    video: Path,
    fit: Path,
    layout: Path,
    tile_cache_src: Path | None,
    frames: int,
    out_dir: Path,
) -> dict:
    run_root = out_dir / f"run_{label}"
    run_root.mkdir(parents=True, exist_ok=True)
    appdata = run_root / "appdata"
    localappdata = run_root / "localappdata"
    tile_cache = run_root / "tile_cache"
    appdata.mkdir(exist_ok=True)
    localappdata.mkdir(exist_ok=True)
    if tile_cache_src and tile_cache_src.is_dir():
        shutil.copytree(tile_cache_src, tile_cache, dirs_exist_ok=True)
    else:
        tile_cache.mkdir(exist_ok=True)

    env = dict(os.environ)
    env["APPDATA"] = str(appdata)
    env["LOCALAPPDATA"] = str(localappdata)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["SC_H_MAP_TILE_CACHE_DIR"] = str(tile_cache)
    env["TELEM_MAP_TILE_CACHE_DIR"] = str(tile_cache)

    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--child",
        "--label",
        label,
        "--repo",
        str(repo),
        "--video",
        str(video),
        "--fit",
        str(fit),
        "--layout",
        str(layout),
        "--frames",
        str(frames),
        "--out-dir",
        str(run_root / "artifacts"),
    ]
    proc = subprocess.run(cmd, env=env, cwd=str(repo), capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"A/B child '{label}' failed (rc={proc.returncode}):\n{proc.stderr}\n{proc.stdout[-1500:]}")
    return json.loads((run_root / "artifacts" / "result.json").read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description="DELLUCK Quadro P400 A/B QP and performance comparison")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--label", default="current")
    ap.add_argument("--repo", default=str(REPO_ROOT))
    ap.add_argument("--baseline-repo", default="", help="Path to pre-SC_H baseline checkout/worktree")
    ap.add_argument("--baseline-ref", default="", help="Git ref to materialize in a temporary worktree if --baseline-repo is unset")
    ap.add_argument("--video", default=os.environ.get("SC_H_TEST_MEDIA_HLG", ""))
    ap.add_argument("--fit", default=os.environ.get("SC_H_TEST_MEDIA_HLG_FIT", ""))
    ap.add_argument("--layout", default=str(REPO_ROOT / "def_layout.json"))
    ap.add_argument("--tile-cache", default="", help="Optional tile cache directory cloned identically into both runs")
    ap.add_argument("--frames", type=int, default=300, help="Frame count in [300, 600]")
    ap.add_argument("--out-dir", default=str(Path(tempfile.gettempdir()) / "sc_h_pascal_ab"))
    args = ap.parse_args()

    if args.child:
        return _run_child(args)

    frames = max(300, min(600, int(args.frames)))
    video = Path(args.video)
    fit = Path(args.fit)
    layout = Path(args.layout)
    if not video.is_file() or not fit.is_file():
        raise SystemExit("Provide matched --video and --fit (or set SC_H_TEST_MEDIA_HLG and SC_H_TEST_MEDIA_HLG_FIT)")
    if not layout.is_file():
        raise SystemExit(f"Missing layout file: {layout}")

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tile_cache_src = Path(args.tile_cache).resolve() if args.tile_cache else None

    temp_wt: Path | None = None
    baseline_repo = Path(args.baseline_repo).resolve() if args.baseline_repo else None
    if baseline_repo is None and args.baseline_ref:
        temp_wt = out_dir / "_baseline_worktree"
        subprocess.run(["git", "worktree", "add", "--detach", str(temp_wt), args.baseline_ref], cwd=str(REPO_ROOT), check=True)
        baseline_repo = temp_wt

    results: dict[str, dict] = {}
    try:
        if baseline_repo is not None:
            results["baseline"] = _invoke_isolated(
                label="baseline",
                repo=baseline_repo,
                video=video,
                fit=fit,
                layout=layout,
                tile_cache_src=tile_cache_src,
                frames=frames,
                out_dir=out_dir,
            )
        results["current"] = _invoke_isolated(
            label="current",
            repo=Path(args.repo).resolve(),
            video=video,
            fit=fit,
            layout=layout,
            tile_cache_src=tile_cache_src,
            frames=frames,
            out_dir=out_dir,
        )
    finally:
        if temp_wt is not None and temp_wt.exists():
            subprocess.run(["git", "worktree", "remove", "--force", str(temp_wt)], cwd=str(REPO_ROOT), check=False)

    if "baseline" in results and "current" in results:
        b, c = results["baseline"], results["current"]
        results["delta"] = {
            "pipeline_fps_diff": round(c["pipeline_fps"] - b["pipeline_fps"], 2),
            "wall_fps_diff": round(c["wall_fps"] - b["wall_fps"], 2),
            "total_wall_s_diff": round(c["total_wall_s"] - b["total_wall_s"], 3),
            "avg_qp_diff": round(c["avg_qp"] - b["avg_qp"], 3),
        }
    (out_dir / "ab_comparison.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
