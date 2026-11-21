"""Lightweight, OFF-by-default stage timing instrumentation for Generic D3D11 exports.

Enabled only when ``TELEM_GENERIC_STAGE_TIMING`` is set to a truthy value
(``1``, ``true``, ``yes``, ``on``).  When disabled, callers avoid per-frame
allocations, locks, and extra syscalls so production FPS is unaffected.
"""
from __future__ import annotations

import csv
import json
import os
import time
from pathlib import Path
from typing import Any, Optional


_TRUTHY = {"1", "true", "yes", "on"}


def stage_timing_enabled() -> bool:
    """Return True only when TELEM_GENERIC_STAGE_TIMING is explicitly enabled."""
    return os.environ.get("TELEM_GENERIC_STAGE_TIMING", "").strip().lower() in _TRUTHY


def summarize_series(values: list[float]) -> dict[str, Any]:
    """Compute n, mean, p50, p95, and max for a list of float durations (ms)."""
    if not values:
        return {"n": 0, "mean": 0.0, "p50": 0.0, "p95": 0.0, "max": 0.0}
    ordered = sorted(values)
    n = len(ordered)
    return {
        "n": n,
        "mean": round(sum(ordered) / n, 4),
        "p50": round(ordered[n // 2], 4),
        "p95": round(ordered[min(n - 1, int((n - 1) * 0.95))], 4),
        "max": round(ordered[-1], 4),
    }


def _warmup_cutoff(frame_count: int) -> int:
    if frame_count > 60:
        return 30
    if frame_count >= 12:
        return max(1, frame_count // 4)
    return 0


def parse_frame_csv(csv_path: str | Path, warmup_frames: Optional[int] = None) -> dict[str, Any]:
    """Parse optional TELEM_GENERIC_FRAME_CSV output into warmup and steady summaries."""
    path = Path(csv_path)
    if not path.is_file():
        return {}
    cols = (
        "step_ms",
        "decode_ms",
        "base_ms",
        "hud_upload_ms",
        "composite_ms",
        "gpu_base_ms",
        "gpu_hud_ms",
        "gpu_lanczos_ms",
        "gpu_comp_ms",
        "gpu_total_ms",
    )
    rows: list[dict[str, float]] = []
    with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            parsed: dict[str, float] = {}
            for k in cols:
                try:
                    parsed[k] = float(row.get(k, 0.0) or 0.0)
                except ValueError:
                    parsed[k] = 0.0
            try:
                parsed["gpu_valid"] = float(row.get("gpu_valid", 0) or 0)
            except ValueError:
                parsed["gpu_valid"] = 0.0
            rows.append(parsed)
    if not rows:
        return {}
    skip = warmup_frames if warmup_frames is not None else _warmup_cutoff(len(rows))
    steady_rows = rows[skip:] if skip < len(rows) else rows
    warmup_rows = rows[:skip] if skip > 0 else []

    def _agg(subset: list[dict[str, float]]) -> dict[str, Any]:
        if not subset:
            return {}
        out: dict[str, Any] = {}
        for k in cols:
            if k.startswith("gpu_"):
                vals = [r[k] for r in subset if r.get("gpu_valid", 0.0) > 0.5]
            else:
                vals = [r[k] for r in subset]
            if vals:
                out[k] = summarize_series(vals)
        return out

    return {
        "path": str(path),
        "total_rows": len(rows),
        "warmup_cutoff": skip,
        "warmup": _agg(warmup_rows),
        "steady": _agg(steady_rows),
        "all": _agg(rows),
    }


class GenericStageTimer:
    """Collects Python-side and DLL-side stage timings for one Generic D3D11 export."""

    def __init__(self, expected_frames: int, hud_mode: str = "full") -> None:
        self.expected_frames = max(0, int(expected_frames))
        self.hud_mode = hud_mode
        self.t_init = time.perf_counter()
        self.t_worker_pool_start: Optional[float] = None
        self.t_first_worker_result: Optional[float] = None

        self.hud_compose_ms: list[float] = []
        self.shm_copy_ms: list[float] = []
        self.slot_acquire_wait_ms: list[float] = []
        self.future_wait_ms: list[float] = []
        self.queue_put_wait_ms: list[float] = []
        self.first_worker_wait_ms: Optional[float] = None

    def mark_worker_pool_start(self) -> None:
        self.t_worker_pool_start = time.perf_counter()

    def record_worker_job(self, compose_ms: float, shm_copy_ms: float) -> None:
        if self.t_first_worker_result is None:
            self.t_first_worker_result = time.perf_counter()
        self.hud_compose_ms.append(float(compose_ms))
        self.shm_copy_ms.append(float(shm_copy_ms))

    def record_slot_acquire_wait(self, wait_ms: float) -> None:
        self.slot_acquire_wait_ms.append(float(wait_ms))

    def record_future_wait(self, wait_ms: float, is_first: bool = False) -> None:
        if is_first and self.first_worker_wait_ms is None:
            self.first_worker_wait_ms = float(wait_ms)
            return
        self.future_wait_ms.append(float(wait_ms))

    def record_queue_put_wait(self, wait_ms: float) -> None:
        self.queue_put_wait_ms.append(float(wait_ms))

    def finalize(
        self,
        *,
        dll_stats: dict[str, Any],
        step_ms: list[float],
        frame_end_ts: list[float],
        producer_gap_ms: list[float],
        buf_prep_ms: list[float],
        prep_ms: float,
        export_wall_ms: float,
        mux_drain_ms: float,
        postprocess_ms: float,
        first_frame_latency_ms: float,
        frame_csv_path: Optional[str] = None,
    ) -> dict[str, Any]:
        frames_done = max(1, int(dll_stats.get("frames_encoded") or len(step_ms) or self.expected_frames or 1))
        warmup_n = _warmup_cutoff(frames_done)
        steady_steps = step_ms[warmup_n:] if warmup_n < len(step_ms) else step_ms
        warmup_steps = step_ms[:warmup_n] if warmup_n > 0 else []

        steady_wall_fps = 0.0
        if len(frame_end_ts) >= 2:
            idx0 = min(warmup_n, len(frame_end_ts) - 2)
            dt_steady = frame_end_ts[-1] - frame_end_ts[idx0]
            if dt_steady > 0:
                steady_wall_fps = (len(frame_end_ts) - 1 - idx0) / dt_steady
        steady_step_mean = (sum(steady_steps) / len(steady_steps)) if steady_steps else 0.0
        steady_step_fps = (1000.0 / steady_step_mean) if steady_step_mean > 0 else 0.0
        total_wall_fps = (frames_done / (export_wall_ms / 1000.0)) if export_wall_ms > 0 else 0.0

        csv_summary = parse_frame_csv(frame_csv_path, warmup_frames=warmup_n) if frame_csv_path else {}
        csv_steady = csv_summary.get("steady", {}) if isinstance(csv_summary, dict) else {}

        sum_decode = float(dll_stats.get("sum_decode_ms", 0.0) or 0.0)
        sum_base = float(dll_stats.get("sum_upload_base_ms", 0.0) or 0.0)
        sum_hud_up = float(dll_stats.get("sum_hud_upload_ms", 0.0) or 0.0)
        sum_comp = float(dll_stats.get("sum_composite_ms", 0.0) or 0.0)
        sum_enc_send = float(dll_stats.get("sum_encode_send_ms", 0.0) or 0.0)
        sum_enc_recv = float(dll_stats.get("sum_encode_receive_ms", 0.0) or 0.0)
        sum_amf_wait = float(dll_stats.get("sum_amf_wait_ms", 0.0) or 0.0)
        sum_write = float(dll_stats.get("sum_write_ms", 0.0) or 0.0)
        t_finish_ms = float(dll_stats.get("t_finish_ms", 0.0) or 0.0)

        compose_summary = summarize_series(self.hud_compose_ms)
        compose_steady = summarize_series(self.hud_compose_ms[warmup_n:] if warmup_n < len(self.hud_compose_ms) else self.hud_compose_ms)
        shm_copy_summary = summarize_series(self.shm_copy_ms)
        buf_prep_summary = summarize_series(buf_prep_ms)
        gap_summary = summarize_series(producer_gap_ms)
        gap_steady = summarize_series(producer_gap_ms[warmup_n:] if warmup_n < len(producer_gap_ms) else producer_gap_ms)
        slot_wait_summary = summarize_series(self.slot_acquire_wait_ms)
        fut_wait_summary = summarize_series(self.future_wait_ms)
        qput_summary = summarize_series(self.queue_put_wait_ms)

        gpu_comp_mean = float((csv_steady.get("gpu_comp_ms") or {}).get("mean", 0.0))
        gpu_hud_mean = float((csv_steady.get("gpu_hud_ms") or {}).get("mean", 0.0))
        gpu_base_mean = float((csv_steady.get("gpu_base_ms") or {}).get("mean", 0.0))

        worker_startup_ms = 0.0
        if self.t_worker_pool_start is not None and self.t_first_worker_result is not None:
            worker_startup_ms = max(0.0, (self.t_first_worker_result - self.t_worker_pool_start) * 1000.0)

        stages_ms = {
            "decode_ms": {
                "dll_mean_ms": round(sum_decode / frames_done, 4),
                "dll_steady": csv_steady.get("decode_ms"),
                "gpu_base_copy_steady": csv_steady.get("gpu_base_ms"),
            },
            "hud_compose_ms": {
                "worker_render_all": compose_summary,
                "worker_render_steady": compose_steady,
                "hud_mode": self.hud_mode,
            },
            "transfer_ms": {
                "hud_upload_dll_mean_ms": round(sum_hud_up / frames_done, 4),
                "hud_upload_dll_steady": csv_steady.get("hud_upload_ms"),
                "base_copy_dll_mean_ms": round(sum_base / frames_done, 4),
                "base_copy_dll_steady": csv_steady.get("base_ms"),
                "worker_shm_copy_all": shm_copy_summary,
                "python_buf_prep": buf_prep_summary,
                "gpu_hud_upload_ms": round(gpu_hud_mean, 4),
                "hud_upload_bytes_per_frame": round(float(dll_stats.get("hud_upload_bytes", 0) or 0) / frames_done, 1),
            },
            "colorspace_ms": {
                "note": "D3D11 PS_Y/PS_UV fuses RGB->BT.709/BT.2020 YUV conversion with HUD alpha composite",
                "shader_submit_cpu_mean_ms": round(sum_comp / frames_done, 4),
                "shader_submit_cpu_steady": csv_steady.get("composite_ms"),
                "gpu_shader_steady": csv_steady.get("gpu_comp_ms"),
                "gpu_lanczos_steady": csv_steady.get("gpu_lanczos_ms"),
                "gpu_total_steady": csv_steady.get("gpu_total_ms"),
            },
            "encode_submit_ms": {
                "dll_mean_ms": round(sum_enc_send / frames_done, 4),
            },
            "encode_wait_ms": {
                "dll_receive_mean_ms": round(sum_enc_recv / frames_done, 4),
                "dll_amf_wait_mean_ms": round(sum_amf_wait / frames_done, 4),
                "dll_finish_drain_amortized_ms": round(t_finish_ms / frames_done, 4),
                "dll_finish_drain_total_ms": round(t_finish_ms, 2),
            },
            "mux_ms": {
                "pipe_write_dll_mean_ms": round(sum_write / frames_done, 4),
                "mux_drain_total_ms": round(mux_drain_ms, 2),
                "mux_drain_amortized_ms": round(mux_drain_ms / frames_done, 4),
            },
            "queue_wait_ms": {
                "producer_gap_all": gap_summary,
                "producer_gap_steady": gap_steady,
                "slot_acquire_wait": slot_wait_summary,
                "future_wait_steady": fut_wait_summary,
                "first_worker_wait_ms": round(self.first_worker_wait_ms, 2) if self.first_worker_wait_ms is not None else None,
                "pipe_queue_put_wait": qput_summary,
            },
        }

        report = {
            "frames_done": frames_done,
            "hud_mode": self.hud_mode,
            "phases": {
                "project_prep_ms": round(prep_ms, 2),
                "dll_open_ms": round(float(dll_stats.get("t_open_total_ms", 0.0) or 0.0), 2),
                "python_open_ms": round(float(dll_stats.get("python_open_ms", 0.0) or 0.0), 2),
                "worker_pool_startup_ms": round(worker_startup_ms, 2),
                "t_first_decoded_ms": round(float(dll_stats.get("t_first_decoded_ms", 0.0) or 0.0), 2),
                "t_first_encoded_ms": round(float(dll_stats.get("t_first_encoded_ms", 0.0) or 0.0), 2),
                "first_frame_latency_ms": round(first_frame_latency_ms, 2),
                "export_wall_ms": round(export_wall_ms, 2),
                "mux_drain_ms": round(mux_drain_ms, 2),
                "postprocess_ms": round(postprocess_ms, 2),
            },
            "fps": {
                "warmup_cutoff_frame": warmup_n,
                "warmup_step_ms": summarize_series(warmup_steps),
                "steady_step_ms": summarize_series(steady_steps),
                "steady_wall_fps": round(steady_wall_fps, 2),
                "steady_step_fps": round(steady_step_fps, 2),
                "total_wall_fps": round(total_wall_fps, 2),
            },
            "stages_ms": stages_ms,
        }
        return report


def emit_stage_timing(report: dict[str, Any], export_log_path: Optional[str] = None) -> None:
    """Emit stage timing summary line and optional JSON artifact."""
    line = f"[GENERIC STAGE TIMING] {json.dumps(report, ensure_ascii=False, default=str)}"
    print(line, flush=True)
    if export_log_path:
        try:
            from src.export_log import append_export_log
            append_export_log(export_log_path, line)
        except Exception:
            pass
    out_path = os.environ.get("TELEM_GENERIC_STAGE_TIMING_JSON", "").strip()
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
