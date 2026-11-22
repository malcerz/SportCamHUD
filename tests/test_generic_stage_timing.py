"""Micro unit tests for opt-in Generic D3D11 stage timing instrumentation."""
from __future__ import annotations

import json
from types import SimpleNamespace

from src.ffmpeg import shared_memory as sm
from src.ffmpeg.generic_stage_timing import (
    GenericStageTimer,
    emit_stage_timing,
    parse_frame_csv,
    stage_timing_enabled,
)


def test_stage_timing_disabled_by_default(monkeypatch):
    monkeypatch.delenv("TELEM_GENERIC_STAGE_TIMING", raising=False)
    assert stage_timing_enabled() is False
    for off in ("0", "false", "no", "off", ""):
        monkeypatch.setenv("TELEM_GENERIC_STAGE_TIMING", off)
        assert stage_timing_enabled() is False
    for on in ("1", "true", "YES", "on"):
        monkeypatch.setenv("TELEM_GENERIC_STAGE_TIMING", on)
        assert stage_timing_enabled() is True


def test_render_frame_shm_job_tuple_shape_off_vs_on(monkeypatch):
    from PIL import Image

    class _Shm:
        def __init__(self, n):
            self.buf = bytearray(n)

    monkeypatch.setattr(sm, "_SHM_BLOCKS", [_Shm(4 * 2 * 4)])
    monkeypatch.setitem(sm.WORKER_CACHE, "_intel_draw_bounds", False)
    monkeypatch.setitem(sm.WORKER_CACHE, "layout", {})
    monkeypatch.setitem(sm.WORKER_CACHE, "target_fps", 30.0)
    monkeypatch.setattr(sm, "is_intel_direct_shm_enabled", lambda: False)
    monkeypatch.setattr(sm, "writable_rgba_image", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("skip")))
    monkeypatch.setattr(sm, "render_overlay_frame", lambda *a, **kw: Image.new("RGBA", (4, 2)))

    # Default / stage timing OFF (5-tuple job): exact 2-tuple return
    res_off = sm.render_frame_shm_job((0, 0, False, None, 0))
    assert res_off == (0, 0)

    # Stage timing ON (6-tuple with True): 4-tuple return (idx, slot, compose_ms, shm_copy_ms)
    res_on = sm.render_frame_shm_job((1, 0, False, None, 0, True))
    assert len(res_on) == 4
    assert res_on[0] == 1 and res_on[1] == 0
    assert res_on[2] >= 0.0 and res_on[3] >= 0.0


def test_stage_timer_finalize_and_csv(tmp_path, monkeypatch):
    csv_path = tmp_path / "frames.csv"
    header = (
        "frame,t_start_ms,step_ms,decode_ms,base_ms,hud_upload_ms,composite_ms,"
        "amf_wait_ms,flush_ms,create_ms,submit_ms,collect_ms,inflight,hud_bytes,"
        "gpu_valid,gpu_t0_ms,gpu_base_ms,gpu_hud_ms,gpu_lanczos_ms,gpu_comp_ms,gpu_total_ms\n"
    )
    rows = []
    for i in range(90):
        step = 20.0 if i < 30 else 8.0
        hud = 12.0 if i < 30 else 6.0
        rows.append(
            f"{i},{i*10:.3f},{step:.3f},1.200,0.400,{hud:.3f},0.050,0,0,0,0,0,0,33177600,"
            f"1,{i*10:.4f},0.2000,1.1000,0.0000,0.9000,2.2000\n"
        )
    csv_path.write_text(header + "".join(rows), encoding="utf-8")

    parsed = parse_frame_csv(csv_path)
    assert parsed["warmup_cutoff"] == 30
    assert parsed["warmup"]["step_ms"]["mean"] == 20.0
    assert parsed["steady"]["step_ms"]["mean"] == 8.0
    assert parsed["steady"]["gpu_comp_ms"]["mean"] == 0.9

    timer = GenericStageTimer(expected_frames=90, hud_mode="full")
    timer.mark_worker_pool_start()
    for i in range(90):
        timer.record_worker_job(4.0, 0.5)
        timer.record_slot_acquire_wait(0.2)
        timer.record_future_wait(1.0 if i > 0 else 2500.0, is_first=(i == 0))
        timer.record_queue_put_wait(0.1)

    step_ms = [20.0 if i < 30 else 8.0 for i in range(90)]
    ts = [100.0 + sum(step_ms[: i + 1]) / 1000.0 for i in range(90)]
    report = timer.finalize(
        dll_stats={
            "frames_encoded": 90,
            "t_open_total_ms": 180.0,
            "python_open_ms": 220.0,
            "t_first_decoded_ms": 2600.0,
            "t_first_encoded_ms": 3100.0,
            "sum_decode_ms": 108.0,
            "sum_upload_base_ms": 36.0,
            "sum_hud_upload_ms": 720.0,
            "sum_composite_ms": 4.5,
            "sum_encode_send_ms": 180.0,
            "sum_encode_receive_ms": 9.0,
            "sum_amf_wait_ms": 0.0,
            "sum_write_ms": 36.0,
            "t_finish_ms": 120.0,
            "hud_upload_bytes": 90 * 33177600,
        },
        step_ms=step_ms,
        frame_end_ts=ts,
        producer_gap_ms=[0.1] * 90,
        buf_prep_ms=[0.05] * 90,
        prep_ms=450.0,
        export_wall_ms=3500.0,
        mux_drain_ms=95.0,
        postprocess_ms=15.0,
        first_frame_latency_ms=2650.0,
        frame_csv_path=str(csv_path),
    )
    expected_keys = {
        "decode_ms",
        "hud_compose_ms",
        "transfer_ms",
        "colorspace_ms",
        "encode_submit_ms",
        "encode_wait_ms",
        "mux_ms",
        "queue_wait_ms",
    }
    assert expected_keys <= set(report["stages_ms"].keys())
    assert report["phases"]["project_prep_ms"] == 450.0
    assert report["phases"]["t_first_encoded_ms"] == 3100.0
    assert report["fps"]["warmup_cutoff_frame"] == 30
    assert report["fps"]["steady_step_fps"] == 125.0
    assert report["stages_ms"]["queue_wait_ms"]["first_worker_wait_ms"] == 2500.0

    out_json = tmp_path / "stage_timing.json"
    monkeypatch.setenv("TELEM_GENERIC_STAGE_TIMING_JSON", str(out_json))
    emit_stage_timing(report)
    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert loaded["frames_done"] == 90


def test_generic_worker_selection_does_not_leak_31_worker_floor():
    from pathlib import Path
    from src.ffmpeg.generic_hud_workers import choose_generic_hud_workers

    src = (Path(__file__).resolve().parents[1] / "src" / "ffmpeg" / "streaming.py").read_text(encoding="utf-8")
    assert "generic_hud_workers_for_this_machine(overlay_w, overlay_h)" in src
    assert "generic_hud_workers_for_this_machine(overlay_w, overlay_h, base=workers)" not in src

    gib = 2**30
    assert choose_generic_hud_workers(3840, 2160, cpu_logical=32, cpu_physical=16, available_ram_bytes=20 * gib).workers == 4
    assert choose_generic_hud_workers(1920, 1080, cpu_logical=32, cpu_physical=16, available_ram_bytes=20 * gib).workers == 2


def test_streaming_eof_sentinel_uses_blocking_put_helper():
    import queue
    import threading
    import time
    from pathlib import Path

    from src.ffmpeg import streaming

    src = (Path(__file__).resolve().parents[1] / "src" / "ffmpeg" / "streaming.py").read_text(encoding="utf-8")
    assert "pipe_producer.finish()" in src
    assert "put_nowait(None)" not in src

    # Real _PipeQueueProducer.finish() must deliver EOF behind a full queue without deadlock,
    # and must abort promptly on cancel.
    q: queue.Queue = queue.Queue(maxsize=2)
    done, failed, discard, cancel = (threading.Event() for _ in range(4))
    stats = {"first_frame_time": None, "last_frame_time": None, "frames_written": 0}
    items: list[bytes] = []

    class _SlowSink:
        def write(self, data: bytes) -> None:
            time.sleep(0.02)
            items.append(bytes(data))

    writer = threading.Thread(
        target=streaming._pipe_writer_thread,
        args=(q, _SlowSink(), done, None, stats, None, failed, discard, None),
        daemon=True,
    )
    producer = streaming._PipeQueueProducer(q, writer, done, failed, discard, stats, cancel)
    writer.start()
    assert producer.put(b"a") is True
    assert producer.put(b"b") is True
    assert producer.put(b"c") is True
    assert producer.finish() is True
    writer.join(timeout=3.0)
    assert not writer.is_alive()
    assert items == [b"a", b"b", b"c"]
    assert not failed.is_set()

