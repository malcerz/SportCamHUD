"""NVIDIA Native export with removed regions: OUTPUT frame <-> SOURCE frame contract.

Regression for ``HUDNotReady: wymagane=59142 > provider.frames=16211`` (log 20261105-1530):
the exporter sized the decode range from the uncut source while the prepared HUD view had one
record per frame left after the cut.  The tests check the indices themselves (which source
frame every output frame is, and which HUD record it gets), never only the frame counts.
"""
from __future__ import annotations

import ctypes
from pathlib import Path

import numpy as np
import pytest

from src.export_ranges import ExportRanges, restore_from_options, snapshot_into_options
from src.ffmpeg.nvidia_config import ScHFrameState
from src.ffmpeg.nvidia_cut_plan import (
    NativeSegment, build_state_table, plan_audio_segments, plan_native_export, provider_index_map,
    provider_source_frames,
)
from src.prepared_hud_frames import HUDFrameRangeMismatch, HUDNotReady

FPS = 30000 / 1001
LOG_SOURCE_FRAMES = 59142   # GX010428.MP4, ~32:55
LOG_PREPARED_FRAMES = 16211  # frames left after the single cut of the log


def _t(frame: int) -> float:
    """Frame-aligned project time, as the cut editor commits it."""
    return frame / FPS


def _oracle_map(cut_frames, total: int) -> np.ndarray:
    """Independent OUTPUT->SOURCE map: src.export_ranges frame domain (not the code under test)."""
    ranges = ExportRanges.from_removed([(_t(a), _t(b)) for a, b in cut_frames], total / FPS)
    kept = ranges.kept_frames(FPS, total)
    return np.concatenate([np.arange(a, b, dtype=np.int64) for a, b in kept])


def _expand(plan) -> np.ndarray:
    """Source frame of every exported output frame, in output order, as the DLL will decode them."""
    out = np.concatenate([np.arange(s.src_start, s.src_start + s.count, dtype=np.int64) for s in plan.segments])
    # segments are consecutive on the output axis: no gap, no overlap
    cursor = plan.out_start
    for seg in plan.segments:
        assert seg.out_start == cursor and seg.count > 0
        cursor += seg.count
    assert cursor == plan.out_start + plan.export_frames
    return out


# ── the case of the log ──────────────────────────────────────────────────────

def test_log_case_source_59142_prepared_16211_one_cut():
    cut = (9000, 9000 + LOG_SOURCE_FRAMES - LOG_PREPARED_FRAMES)  # one interior cut of 42931 frames
    mapping = _oracle_map([cut], LOG_SOURCE_FRAMES)
    assert len(mapping) == LOG_PREPARED_FRAMES
    plan = plan_native_export(provider_frames=LOG_PREPARED_FRAMES, source_frames=LOG_SOURCE_FRAMES, index_map=mapping)
    assert plan.cut and plan.export_frames == LOG_PREPARED_FRAMES
    assert plan.segments == (NativeSegment(0, 0, 9000), NativeSegment(9000, cut[1], LOG_PREPARED_FRAMES - 9000))
    src = _expand(plan)
    assert np.array_equal(src, mapping)
    # boundary: last frame before the cut and first frame after it, nothing skipped or repeated
    assert src[8999] == 8999 and src[9000] == cut[1]
    assert len(np.unique(src)) == len(src)
    assert not np.any((src >= cut[0]) & (src < cut[1]))
    # the DLL table must reach the last decoded SOURCE frame, not the number of output frames
    assert plan.table_rows == LOG_SOURCE_FRAMES


def test_log_case_without_frame_map_names_the_real_ranges():
    """The exact situation of the log (cut view handed over as a full-film model) is diagnosed, not masked."""
    with pytest.raises(HUDFrameRangeMismatch) as err:
        plan_native_export(provider_frames=LOG_PREPARED_FRAMES, source_frames=LOG_SOURCE_FRAMES)
    text = str(err.value)
    assert "59142" in text and "16211" in text and "FRAME RANGE MISMATCH" in text
    assert "NOT READY" not in text
    assert isinstance(err.value, HUDNotReady)  # existing handlers of HUDNotReady still see it


def test_frame_range_mismatch_is_not_reported_as_wait_or_reload():
    from src.ffmpeg.render_errors import coerce_render_error
    try:
        plan_native_export(provider_frames=LOG_PREPARED_FRAMES, source_frames=LOG_SOURCE_FRAMES)
    except HUDFrameRangeMismatch as exc:
        error = coerce_render_error(exc)
    assert error.code == "HUD_FRAME_RANGE_MISMATCH"
    assert "59142" in error.user_message and "16211" in error.user_message
    assert "wczytaj projekt ponownie" not in error.recommended_action.lower()
    assert "poczekaj" not in error.recommended_action.lower()


# ── scenarios A-F on the planner ─────────────────────────────────────────────

TOTAL = 6000
SCENARIOS = {
    "A_no_cuts": [],
    "B_one_middle": [(1500, 4200)],
    "C_three_cuts": [(300, 900), (2000, 2001), (4000, 5500)],
    "D_from_start": [(0, 2500)],
    "E_to_end": [(3500, TOTAL)],
    "DE_head_and_tail": [(0, 100), (5900, TOTAL)],
}


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_scenarios_map_every_output_frame_to_its_source_frame(name):
    cuts = SCENARIOS[name]
    mapping = _oracle_map(cuts, TOTAL)
    plan = plan_native_export(provider_frames=len(mapping), source_frames=TOTAL,
                              index_map=mapping if cuts else None)
    src = _expand(plan)
    assert np.array_equal(src, mapping)
    assert plan.export_frames == len(mapping) == TOTAL - sum(b - a for a, b in cuts)
    for a, b in cuts:
        assert not np.any((src >= a) & (src < b)), "a removed source frame is exported"
        if a > 0:
            assert a - 1 in src, "last frame before the cut is missing"
        if b < TOTAL:
            assert b in src, "first frame after the cut is missing"
    assert np.all(np.diff(src) >= 1), "duplicated or reordered frame"
    expected_segments = len(ExportRanges.from_removed([(_t(a), _t(b)) for a, b in cuts], TOTAL / FPS).kept_frames(FPS, TOTAL))
    assert len(plan.segments) == expected_segments
    assert plan.cut is bool(cuts)


@pytest.mark.parametrize("start,limit", [(0, 150), (1400, 300), (1499, 2), (1500, 1), (1700, None), (0, 10 ** 9)])
def test_scenario_f_short_range_after_cut_is_on_the_output_axis(start, limit):
    cuts = [(1500, 4200)]
    mapping = _oracle_map(cuts, TOTAL)
    plan = plan_native_export(provider_frames=len(mapping), source_frames=TOTAL, index_map=mapping,
                              start_frame=start, max_frames=limit)
    count = len(mapping) - start if limit is None else min(limit, len(mapping) - start)
    assert plan.out_start == start and plan.export_frames == count
    assert np.array_equal(_expand(plan), mapping[start:start + count])
    if start <= 1499 < start + count - 1:  # the range crosses the cut: two source segments
        assert [s.src_start for s in plan.segments] == [int(mapping[start]), 4200]


def test_uncut_plan_keeps_the_previous_single_range_contract():
    plan = plan_native_export(provider_frames=TOTAL, source_frames=TOTAL, start_frame=3536, max_frames=150)
    assert plan.segments == (NativeSegment(3536, 3536, 150),) and not plan.cut
    assert plan.table_rows == 3686  # table[0 .. start+count), as before
    whole = plan_native_export(provider_frames=TOTAL, source_frames=TOTAL)
    assert whole.segments == (NativeSegment(0, 0, TOTAL),)


@pytest.mark.parametrize("kwargs,needle", [
    (dict(provider_frames=10, source_frames=100, index_map=np.arange(11)), "11 pozycji"),
    (dict(provider_frames=10, source_frames=100, index_map=np.arange(95, 105)), "95..104"),
    (dict(provider_frames=3, source_frames=100, index_map=np.array([5, 4, 6])), "cofa się"),
    (dict(provider_frames=10, source_frames=100, index_map=np.arange(10), start_frame=10), "start_frame=10"),
    (dict(provider_frames=100, source_frames=100, start_frame=100), "start_frame=100"),
])
def test_inconsistent_ranges_are_refused_with_the_actual_numbers(kwargs, needle):
    with pytest.raises(HUDFrameRangeMismatch) as err:
        plan_native_export(**kwargs)
    assert needle in str(err.value)


# ── real prepared model: HUD record and telemetry moment of every exported frame ──

@pytest.fixture()
def prepared(tmp_path, monkeypatch):
    """A real prepared HUD model (900 frames, speed = seconds since start) with a clip timeline.

    The model and every export view a test derives from it are released after the test,
    also when it fails: no ``SportCamHUD_prepared_*`` directory is left in TEMP.
    """
    from datetime import timedelta
    from src.multifile import VideoClip, VideoTimeline
    from tests.prepared_hud_lifecycle import prepared_hud_model
    from tests.test_prepare_on_load_contract import _hud_ctx

    frames = 900
    ctx, _ = _hud_ctx(total_frames=frames, duration_s=frames / FPS, target_fps=FPS)
    start = ctx["start_dt_utc"]
    speed = [(start + timedelta(seconds=i * 0.5), float(i)) for i in range(70)]
    ctx["speed_samples"] = speed
    ctx["field_samples"]["speed_samples"] = speed
    ctx["video_timeline"] = VideoTimeline(
        [VideoClip(tmp_path / "src.mp4", duration_s=frames / FPS, fps=FPS, frame_count=frames)],
        base_dt=start.replace(tzinfo=None))
    with prepared_hud_model(ctx, monkeypatch) as (data, _views):
        yield data["provider"], frames


def _state_bytes(provider) -> np.ndarray:
    size = ctypes.sizeof(ScHFrameState)
    return np.fromfile(provider.native_states_path, dtype=np.uint8).reshape(-1, size)


REAL_CUTS = {
    "B_one_middle": [(200, 650)],
    "C_two_cuts": [(100, 250), (500, 760)],
    "D_from_start": [(0, 300)],
    "E_to_end": [(600, 900)],
}


@pytest.mark.parametrize("name", sorted(REAL_CUTS))
def test_export_view_states_are_the_source_states_of_the_retained_frames(prepared, name):
    from src.prepared_hud_frames import prepare_export_view
    from src.prepared_native_hud import native_states, prepare_native_states

    provider, frames = prepared
    cut_frames = REAL_CUTS[name]
    cuts = [(_t(a), _t(b)) for a, b in cut_frames]
    view = prepare_export_view(provider, cuts)
    mapping = provider_index_map(view)
    oracle = _oracle_map(cut_frames, frames)
    assert np.array_equal(mapping, oracle)                       # OUTPUT -> SOURCE, frame exact
    assert view.frames == len(oracle) and provider_source_frames(view) == frames

    derived = _state_bytes(view).copy()                           # taken from the ready source snapshot
    prepare_native_states(view)                                   # the old way: every frame prepared again
    assert np.array_equal(derived, _state_bytes(view)), "derived view states differ from a full preparation"

    plan = plan_native_export(provider_frames=view.frames, source_frames=frames, index_map=mapping)
    assert np.array_equal(_expand(plan), oracle)
    states = native_states(view, plan.out_start, plan.export_frames)
    table = build_state_table(plan, states, ScHFrameState)
    assert len(table) == plan.table_rows == int(oracle.max()) + 1

    source_states = native_states(provider, 0, frames)
    for out_frame in {0, 1, len(oracle) // 2, len(oracle) - 2, len(oracle) - 1,
                      *(int(np.searchsorted(oracle, b)) for _, b in cut_frames if b < frames),
                      *(int(np.searchsorted(oracle, a)) - 1 for a, _ in cut_frames if a > 0)}:
        src_frame = int(oracle[out_frame])
        row = table[src_frame]                                    # the row the DLL reads for decoded frame src_frame
        assert row.frame_index == out_frame                       # selects the per-frame channels of the view
        assert row.timestamp_sec == pytest.approx(out_frame / view.fps)
        # telemetry of the SOURCE moment of that video frame
        assert row.speed_kmh == source_states[src_frame].speed_kmh
        assert bytes(row.speed_str) == bytes(source_states[src_frame].speed_str)
        assert bytes(row.time_display_time) == bytes(source_states[src_frame].time_display_time)
        assert view.frame(out_frame)["speed_value"] == provider.frame(src_frame)["speed_value"]
        assert view.frame(out_frame)["target_dt"] == provider.frame(src_frame)["target_dt"]
        # per-frame channel the DLL indexes with row.frame_index (uploaded from the view, output order)
        assert view.cache.get_vector("speed")[out_frame] == provider.columnar_cache().get_vector("speed")[src_frame]
    # HUD stays in step across every boundary: the value jumps exactly by the removed time
    for a, b in cut_frames:
        if a > 0 and b < frames:
            before, after = table[a - 1], table[b]
            assert after.frame_index == before.frame_index + 1
            assert after.speed_kmh - before.speed_kmh == pytest.approx(2 * (b - a + 1) / FPS, abs=0.11)


def test_scenario_g_queue_job_gets_the_same_frame_map_as_a_direct_export(prepared):
    from src.prepared_hud_frames import prepare_export_view
    provider, frames = prepared
    cuts = [(_t(200), _t(650))]
    direct = prepare_export_view(provider, cuts)
    options: dict = {}
    snapshot_into_options(options, cuts, frames / FPS)
    import json
    restored = restore_from_options(json.loads(json.dumps(options)))  # what a queue restart reloads
    queued = prepare_export_view(provider, restored)
    assert np.array_equal(provider_index_map(queued), provider_index_map(direct))
    assert np.array_equal(_state_bytes(queued), _state_bytes(direct))
    plan_q = plan_native_export(provider_frames=queued.frames, source_frames=frames, index_map=provider_index_map(queued))
    plan_d = plan_native_export(provider_frames=direct.frames, source_frames=frames, index_map=provider_index_map(direct))
    assert plan_q.segments == plan_d.segments


def test_scenario_h_reexport_after_changing_the_cuts_rebuilds_the_view(prepared):
    from src.prepared_hud_frames import prepare_export_view
    provider, frames = prepared
    first = prepare_export_view(provider, [(_t(200), _t(650))])
    second_cuts = [(_t(100), _t(250)), (_t(500), _t(760))]
    want = tuple((float(a), float(b)) for a, b in second_cuts)
    assert first.export_cut_regions != want                      # the GUI rule that forces a rebuild
    second = prepare_export_view(provider, second_cuts)
    assert second.export_cut_regions == want
    assert second.native_states_path != first.native_states_path  # never a stale snapshot of other cuts
    for view, cut_frames in ((first, [(200, 650)]), (second, [(100, 250), (500, 760)])):
        oracle = _oracle_map(cut_frames, frames)
        plan = plan_native_export(provider_frames=view.frames, source_frames=frames, index_map=provider_index_map(view))
        assert np.array_equal(_expand(plan), oracle)
    # removing all cuts again exports the uncut provider with the single-range plan
    assert prepare_export_view(provider, []) is provider
    assert provider_index_map(provider) is None


def test_derive_falls_back_when_the_source_snapshot_is_missing(prepared):
    from src.prepared_hud_frames import prepare_export_view
    from src.prepared_native_hud import derive_cut_native_states
    provider, frames = prepared
    view = prepare_export_view(provider, [(_t(200), _t(650))])
    reference = _state_bytes(view).copy()
    kept = Path(provider.native_states_path).read_bytes()
    Path(provider.native_states_path).write_bytes(kept[: len(kept) // 2])   # truncated source snapshot
    try:
        assert derive_cut_native_states(provider, view, provider_index_map(view)) is False
        rebuilt = prepare_export_view(provider, [(_t(200), _t(650))])       # falls back to a full preparation
        assert np.array_equal(_state_bytes(rebuilt), reference)
    finally:
        Path(provider.native_states_path).write_bytes(kept)


# ── audio follows the same frame plan ────────────────────────────────────────

class _Clip:
    def __init__(self, path, start, count):
        self.path, self.global_start_frame, self.frame_count = path, start, count
        self.duration_sec = count / FPS


def test_hidden_edit_list_frames_are_skipped_by_the_decoder_plan():
    # clip a: 30 hidden + 111 presented, clip b: 180 presented; the HUD model has the presented frames only
    from src.ffmpeg.nvidia_cut_plan import decoder_index_map
    clips = [_Clip("a.mp4", 0, 141), _Clip("b.mp4", 141, 180)]
    plan = plan_native_export(provider_frames=291, source_frames=321, index_map=decoder_index_map(None, [111, 180], [30, 0]))
    assert plan.segments == (NativeSegment(0, 30, 291),)
    audio = plan_audio_segments(plan, clips, FPS, [30, 0])
    assert [(s.path, round(s.start_s * FPS), s.duration_s) for s in audio] == [("a.mp4", 0, None), ("b.mp4", 0, None)]
    # the second clip hides frames and presented frames 100..120 are cut out
    view = np.r_[0:100, 121:291]
    plan = plan_native_export(provider_frames=270, source_frames=300, index_map=decoder_index_map(view, [180, 111], [0, 9]))
    assert [(s.out_start, s.src_start, s.count) for s in plan.segments] == [(0, 0, 100), (100, 121, 59), (159, 189, 111)]


def test_audio_segments_cover_exactly_the_exported_source_frames():
    mapping = _oracle_map([(1500, 4200)], TOTAL)
    plan = plan_native_export(provider_frames=len(mapping), source_frames=TOTAL, index_map=mapping)
    segs = plan_audio_segments(plan, [_Clip("a.mp4", 0, TOTAL)], FPS)
    assert [(s.path, round(s.start_s * FPS), None if s.duration_s is None else round(s.duration_s * FPS)) for s in segs] == [
        ("a.mp4", 0, 1500), ("a.mp4", 4200, None)]
    # two source clips, a cut across their boundary, short range on the output axis
    mapping = _oracle_map([(2500, 3500)], TOTAL)
    plan = plan_native_export(provider_frames=len(mapping), source_frames=TOTAL, index_map=mapping,
                              start_frame=2400, max_frames=300)
    segs = plan_audio_segments(plan, [_Clip("a.mp4", 0, 3000), _Clip("b.mp4", 3000, 3000)], FPS)
    assert [(s.path, round(s.start_s * FPS), round(s.duration_s * FPS)) for s in segs] == [
        ("a.mp4", 2400, 100), ("b.mp4", 500, 200)]
    total_audio = sum(s.duration_s for s in segs)
    assert total_audio == pytest.approx(plan.export_frames / FPS)


@pytest.mark.parametrize("cuts, hidden", [((), [0] * 8), ((), [0, 0, 45, 0, 0, 0, 0, 9]), (((40, 60), (190, 200)), [0] * 8)])
def test_every_joined_range_gets_sound_as_long_as_its_video(cuts, hidden):
    """GoPro sound ends ~20 ms before the picture: without the fill, clip 8 was heard 140 ms early."""
    from src.ffmpeg.live_av_mux import build_live_audio_inputs
    from src.ffmpeg.nvidia_cut_plan import decoder_index_map
    shown = [91, 77, 104, 83, 96, 70, 88, 99]
    clips, at = [], 0
    for i, (n, h) in enumerate(zip(shown, hidden)):
        clips.append(_Clip(f"{i}.mp4", at, n + h))
        at += n + h
    view = _oracle_map(cuts, sum(shown)) if cuts else None
    index_map = decoder_index_map(view, shown, hidden)
    plan = plan_native_export(provider_frames=sum(shown) if view is None else len(view), source_frames=at, index_map=index_map)
    segs = plan_audio_segments(plan, clips, FPS, hidden)
    assert all(s.fill_to_s for s in segs)
    assert sum(s.fill_to_s for s in segs) * FPS == pytest.approx(plan.export_frames)
    if not cuts:
        assert [round(s.fill_to_s * FPS) for s in segs] == shown
    graph = " ".join(build_live_audio_inputs(segs, first_input_index=1, has_audio=lambda _path: True).map_args)
    assert graph.count("atrim=end=") == len(segs)


def test_sound_of_joined_clips_with_cuts_stays_on_the_picture_in_the_cuda_command(tmp_path):
    """CUDA cuts the sound of the joined source with aselect: gaps between clips must stay, cuts must be exact."""
    import subprocess
    from src.ffmpeg.command_builder import _build_stream_ffmpeg_cmd
    from src.ffmpeg.streaming import cut_select_regions
    ffmpeg = Path(__file__).resolve().parents[1] / "runtime/common/ffmpeg/ffmpeg.exe"
    if not ffmpeg.is_file():
        pytest.skip("runtime FFmpeg missing")
    frames, clicks = 60, (10, 40)
    click = "+".join(f"between(t,{k / FPS:.6f},{k / FPS + 0.004:.6f})" for k in clicks)
    clip = tmp_path / "clip.mov"
    subprocess.run([str(ffmpeg), "-v", "error", "-f", "lavfi", "-i", f"color=s=64x64:r=30000/1001:d={frames / FPS + 0.01}",
                    "-f", "lavfi", "-i", f"aevalsrc='{click}':s=48000:d={frames / FPS - 0.02}",
                    "-frames:v", str(frames), "-c:v", "mpeg4", "-c:a", "pcm_s16le", str(clip)], check=True, timeout=60)
    listing = tmp_path / "list.txt"
    listing.write_text(f"file '{clip.as_posix()}'\n" * 5, encoding="utf-8")
    cuts = [(20, 31), (75, 82), (185, 198)]
    _cmd, graph = _build_stream_ffmpeg_cmd(
        str(ffmpeg), ["-f", "concat", "-safe", "0", "-i", str(listing)], str(tmp_path / "out.mp4"), canvas_w=64, canvas_h=64,
        stream_w=2, stream_h=2, render_w=64, render_h=64, resolution_name="source", generation_fps=FPS, encoder="nv",
        cut_regions=cut_select_regions([(_t(a), _t(b)) for a, b in cuts], FPS))
    sound_graph = next(part for part in graph.split(";") if part.endswith("[aout]"))
    raw = subprocess.run([str(ffmpeg), "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-filter_complex",
                          sound_graph, "-map", "[aout]", "-ac", "1", "-f", "f32le", "-"], check=True, capture_output=True, timeout=60).stdout
    loud = np.flatnonzero(np.frombuffer(raw, np.float32) > 0.3)
    heard = loud[np.r_[True, np.diff(loud) > 480]] / 48.0
    kept = _oracle_map(cuts, 5 * frames).tolist()
    wanted = [kept.index(c * frames + k) / FPS * 1000 for c in range(5) for k in clicks if c * frames + k in kept]
    assert len(heard) == len(wanted) == 9 and np.abs(heard - wanted).max() < 2.5
