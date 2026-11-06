"""Standalone worker process for DJI telemetry parsing.

Runs outside the Qt GUI process so that AdrianEddy/telemetry-parser
(which executes native code without releasing the Python GIL) does not
starve the Qt main thread or cause Windows '(Not Responding)' freezes.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

# Ensure project root is in sys.path
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import src.telemetry_dji as td


class WorkerHeartbeat:
    """Sends periodic heartbeats to stdout every interval_s seconds."""

    def __init__(self, interval_s: float = 0.5):
        self.interval_s = interval_s
        self.current_stage = "init"
        self.started_at = time.perf_counter()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def set_stage(self, stage: str) -> None:
        self.current_stage = stage

    def _run(self) -> None:
        while not self._stop_event.wait(self.interval_s):
            elapsed = time.perf_counter() - self.started_at
            print(
                f"DJI_WORKER_ALIVE=yes elapsed={elapsed:.1f}s stage={self.current_stage}",
                flush=True,
            )

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)


def parse_and_cache(video_path: Path, cache_path: Path | None = None) -> dict[str, Any]:
    """Parse DJI telemetry from video_path and save to cache_path atomically."""
    print("[DJI WORKER] stage=init start", flush=True)
    hb = WorkerHeartbeat(interval_s=0.5)
    hb.start()
    stage_started: dict[str, float] = {}

    def on_stage(stage: str, edge: str) -> None:
        if edge == "start":
            hb.set_stage(stage)
            print(f"DJI_WORKER_STAGE stage={stage}", flush=True)
            print(f"[DJI LOAD] stage={stage} start", flush=True)
            stage_started[stage] = time.perf_counter()
        else:
            wall_ms = (time.perf_counter() - stage_started.get(stage, time.perf_counter())) * 1000.0
            print(f"[DJI LOAD] stage={stage} end wall_time={wall_ms:.1f}ms", flush=True)

    try:
        data = td.parse_dji_source(video_path, stage_cb=on_stage)
        timings = dict(data.pop("_timings_ms", {}))
        for name, value in timings.items():
            print(f"{name.upper()}={value:.1f}", flush=True)

        on_stage("cache_write", "start")
        t0 = time.perf_counter()
        final_cache_path = td._write_cache(video_path, data, cache_path=cache_path)
        timings["cache_write_ms"] = (time.perf_counter() - t0) * 1000.0
        on_stage("cache_write", "end")
        print(f"NPZ_WRITE_MS={timings['cache_write_ms']:.1f}", flush=True)

        hb.set_stage("done")
        print("DJI_WORKER_STAGE stage=done", flush=True)
        counts = td._channel_counts(data)
        print(
            f"DJI_WORKER_DONE cache_path={final_cache_path} camera={data['camera']} "
            f"model={data['model']} schema={data.get('schema_name')} decoder={data.get('decoder')} "
            f"gyro={counts['gyro']} accel={counts['accel']} quaternion={counts['quaternion']}",
            flush=True,
        )
        return {
            "status": "ok",
            "cache_path": str(final_cache_path),
            "camera": data["camera"],
            "model": data["model"],
            "schema": data.get("schema_name"),
            "decoder": data.get("decoder"),
            "gyro_count": counts["gyro"],
            "accel_count": counts["accel"],
            "quaternion_count": counts["quaternion"],
            "channel_counts": counts,
            "timings_ms": timings,
        }
    finally:
        hb.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="DJI Telemetry Worker Process")
    parser.add_argument("--video", required=True, help="Path to DJI MP4 video")
    parser.add_argument("--cache-path", default=None, help="Target cache file path")
    args = parser.parse_args()

    video_path = Path(args.video)
    cache_path = Path(args.cache_path) if args.cache_path else None

    if not video_path.is_file():
        print(f"[DJI WORKER] error=File not found: {video_path}", file=sys.stderr, flush=True)
        print(f"[DJI WORKER] exit_code=2", flush=True)
        return 2

    try:
        result = parse_and_cache(video_path, cache_path)
        print(json.dumps(result), flush=True)
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc(file=sys.stderr)
        err_msg = str(exc) or exc.__class__.__name__
        print(f"[DJI WORKER] error={err_msg}", file=sys.stderr, flush=True)
        print(f"[DJI WORKER] exit_code=1", flush=True)
        print(json.dumps({"status": "error", "error": err_msg}), flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
