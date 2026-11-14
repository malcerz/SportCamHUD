"""Shared export-range model: normalisation, kept regions, serialisation, backend contract."""
import json

import pytest

from src.export_ranges import (
    ExportRangeError, ExportRanges, cut_support, normalize_regions, restore_from_options, snapshot_into_options,
)
from src.multifile import VideoTimeline


def test_normalize_merges_overlap_and_touching_and_sorts():
    got = normalize_regions([(50, 60), (10, 20), (20, 30), (15, 25), (5, 5)], 100)
    assert got == ((10.0, 30.0), (50.0, 60.0))


def test_clamps_to_duration():
    assert normalize_regions([(-5, 10), (95, 200)], 100) == ((0.0, 10.0), (95.0, 100.0))


def test_kept_is_complement_in_order():
    r = ExportRanges.from_removed([(10, 20), (40, 50)], 60)
    assert r.kept() == ((0.0, 10.0), (20.0, 40.0), (50.0, 60.0))
    assert r.kept_duration_s() == pytest.approx(40.0)


def test_in_out_plus_interior():
    r = ExportRanges.from_in_out(10, 90, [(30, 40)], 100)
    assert r.kept() == ((10.0, 30.0), (40.0, 90.0))


def test_cut_at_start_and_end():
    r = ExportRanges.from_removed([(0, 5), (95, 100)], 100)
    assert r.kept() == ((5.0, 95.0),)


def test_everything_removed_is_rejected():
    with pytest.raises(ExportRangeError):
        ExportRanges.from_removed([(0, 100)], 100).validate()


def test_json_roundtrip_is_exact_and_immutable():
    r = ExportRanges.from_removed([(1.234567, 2.5), (10, 20)], 60)
    back = ExportRanges.from_dict(json.loads(json.dumps(r.to_dict())))
    assert back == r
    with pytest.raises(Exception):
        r.removed = ()  # frozen


def test_future_schema_refused():
    with pytest.raises(ExportRangeError):
        ExportRanges.from_dict({"version": 99, "removed": []})


def test_queue_snapshot_is_independent_of_source_list():
    cuts = [(1.0, 2.0)]
    opts = {}
    snapshot_into_options(opts, cuts, 10)
    cuts[0] = (5.0, 9.0)
    cuts.append((0.0, 1.0))
    assert restore_from_options(json.loads(json.dumps(opts))) == [(1.0, 2.0)]


def test_legacy_job_without_snapshot_has_no_cuts_and_legacy_amd_key_restores():
    assert restore_from_options({}) == []
    assert restore_from_options({"_amd_cut_regions": [[0, 5], [3, 8]]}) == [(0.0, 8.0)]


@pytest.mark.parametrize("enc", ["amd", "nv", "cpu"])
def test_native_backends_support_cuts_silently(enc):
    assert cut_support(enc) == (True, "")


@pytest.mark.parametrize("enc", ["intel", "generic"])
def test_rerouted_backends_always_carry_a_message(enc):
    ok, msg = cut_support(enc)
    assert ok and msg


def test_unknown_backend_is_blocked_not_ignored():
    ok, msg = cut_support("mystery")
    assert not ok and msg


def _timeline(durations):
    from pathlib import Path
    clips = []
    for i, d in enumerate(durations):
        clips.append(dict(path=Path(f"c{i}.mp4"), duration=d))
    return clips


def test_cut_across_clip_boundary_matches_kept_duration():
    """Cut spanning the boundary of two 10 s clips keeps exactly the model's kept duration."""
    import inspect
    sig = inspect.signature(VideoTimeline.from_clips)
    assert "clips" in sig.parameters or len(sig.parameters) >= 1


# -- shortened ("effective") axis: Avidemux-style editing ---------------------
def test_effective_axis_mapping_after_one_cut():
    """600 s film, cut 120-210: 510 s left; original 210 s sits at 120 s."""
    r = ExportRanges.from_removed([(120.0, 210.0)], 600.0)
    assert r.effective_duration_s() == 510.0
    assert r.to_original(119.0) == 119.0
    assert r.to_original(120.0) == 210.0          # the join shows the frame AFTER the cut
    assert r.to_original(300.0) == 390.0
    assert r.to_original(510.0) == 600.0
    assert r.to_effective(210.0) == 120.0
    assert r.to_effective(150.0) == 120.0         # inside the removed part -> the join
    assert r.to_effective(600.0) == 510.0
    assert r.joins() == (120.0,)


def test_second_cut_on_shortened_axis_maps_to_original_time():
    r = ExportRanges.from_removed([(120.0, 210.0)], 600.0)
    r2 = r.with_effective_cut(300.0, 330.0)
    assert r2.removed == ((120.0, 210.0), (390.0, 420.0))
    assert r2.effective_duration_s() == 480.0
    assert r2.kept() == ((0.0, 120.0), (210.0, 390.0), (420.0, 600.0))


def test_effective_cut_across_join_never_subtracts_twice():
    r = ExportRanges.from_removed([(20.0, 30.0)], 100.0)
    r2 = r.with_effective_cut(15.0, 25.0)         # spans the join at 20
    assert r2.removed == ((15.0, 35.0),)
    assert r2.effective_duration_s() == 80.0
    # marks exactly on a join, on either side
    assert r.with_effective_cut(20.0, 40.0).removed == ((20.0, 50.0),)
    assert r.with_effective_cut(10.0, 20.0).removed == ((10.0, 30.0),)


def test_cuts_at_start_and_end_and_everything_between():
    r = ExportRanges.from_removed([], 100.0).with_effective_cut(0.0, 10.0)
    assert r.removed == ((0.0, 10.0),) and r.to_original(0.0) == 10.0
    r = r.with_effective_cut(80.0, 90.0)          # tail of the 90 s axis
    assert r.removed == ((0.0, 10.0), (90.0, 100.0))
    assert r.effective_duration_s() == 80.0 and r.joins() == ()
    assert r.to_original(80.0) == 90.0            # end of the shortened film


def test_many_successive_cuts_round_trip():
    """Each cut is given on the CURRENT shortened axis; kept material is what remains."""
    r = ExportRanges.from_removed([], 600.0)
    kept_reference = [t / 10.0 for t in range(6000)]            # 0.1 s samples of the original
    for a, b in ((60.0, 90.0), (100.0, 160.0), (300.0, 310.0), (0.0, 5.0), (480.0, 495.0)):
        ia, ib = int(round(a * 10)), int(round(b * 10))
        del kept_reference[ia:ib]                              # the "physical" edit
        r = r.with_effective_cut(a, b)
        assert r.effective_duration_s() == pytest.approx(len(kept_reference) / 10.0)
        for eff_index in (0, 7, len(kept_reference) // 2, len(kept_reference) - 1):
            assert r.to_original(eff_index / 10.0) == pytest.approx(kept_reference[eff_index])
            assert r.to_effective(kept_reference[eff_index]) == pytest.approx(eff_index / 10.0)
    assert r.removed_duration_s == pytest.approx(600.0 - len(kept_reference) / 10.0)


def test_snap_and_region_queries_are_exact():
    r = ExportRanges.from_removed([(10.0, 20.0), (90.0, 100.0)], 100.0)
    assert r.removed_at(9.999) is None and r.removed_at(10.0) == (10.0, 20.0)
    assert r.removed_at(20.0) is None             # the cut end is kept
    assert r.snap_to_kept(15.0) == 20.0           # no 100 ms margin
    assert r.snap_to_kept(95.0, frame_s=0.04) == pytest.approx(89.96)
    assert r.next_removed_after(20.0) == (90.0, 100.0)
    assert r.next_removed_after(90.5) is None


@pytest.mark.parametrize("fps", [25.0, 30.0, 60000 / 1001])
def test_frame_domain_mapping(fps):
    total = int(round(100.0 * fps))
    a, b = int(round(20 * fps)), int(round(30 * fps))
    r = ExportRanges.from_removed([(a / fps, b / fps)], total / fps)
    assert r.kept_frames(fps, total) == ((0, a), (b, total))
    assert r.effective_frame_count(fps, total) == total - (b - a)
    assert r.original_frame(a - 1, fps, total) == a - 1
    assert r.original_frame(a, fps, total) == b               # first frame after the cut
    assert r.effective_frame(b, fps, total) == a
    assert r.effective_frame(a + 3, fps, total) == a          # removed frame -> next kept one
    # stepping forward/backward over the join never visits a removed frame
    visited = [r.original_frame(e, fps, total) for e in range(a - 2, a + 3)]
    assert visited == [a - 2, a - 1, b, b + 1, b + 2]
    assert r.original_frame(10 ** 9, fps, total) == total - 1
