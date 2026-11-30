"""P10.54B regression tests: Intel Native high-bitrate VBV clamp, non-masking step diagnostics, and output safety."""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from src.ffmpeg.intel_config import resolve_intel_vbr
from src.ffmpeg.intel_native_exporter import (
    INTEL_NATIVE_BITSTREAM_MAX_BYTES,
    INTEL_NATIVE_MAX_VBV_BUFFER_KB,
    IntelNativeFinalizationError,
    IntelNativeStepError,
    clamp_intel_native_vbr,
    describe_intel_step_error,
    format_intel_step_error,
    remove_empty_attempt_part,
)

ROOT = Path(__file__).resolve().parents[1]
EXPORTER_SRC = (ROOT / "src" / "ffmpeg" / "intel_native_exporter.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("bitrate", ["5M", "20M", "40M", "60M", "64M"])
def test_clamp_leaves_bitrates_within_16mib_vbv_unchanged(bitrate: str):
    orig = resolve_intel_vbr(bitrate)
    clamped, was_clamped = clamp_intel_native_vbr(orig)
    assert not was_clamped
    assert clamped == orig


@pytest.mark.parametrize("bitrate", ["70M", "80M", "100M", "120M", "150M"])
def test_clamp_high_bitrates_fits_native_16mib_bitstream_and_preserves_vbr(bitrate: str):
    orig = resolve_intel_vbr(bitrate)
    clamped, was_clamped = clamp_intel_native_vbr(orig)
    assert was_clamped
    # True VBR target and max peak are never lowered
    assert clamped.target_kbps == orig.target_kbps
    assert clamped.max_kbps == orig.max_kbps
    assert clamped.max_kbps > clamped.target_kbps
    # VBV fits within 16 MiB bitstream buffer even after C BRCParamMultiplier ceiling rounding
    assert clamped.buffer_kb == INTEL_NATIVE_MAX_VBV_BUFFER_KB
    assert clamped.initial_delay_kb <= math.ceil(clamped.buffer_kb / 2)
    mult = clamped.multiplier
    rounded_buffer_kb = ((clamped.buffer_kb + mult - 1) // mult) * mult
    assert rounded_buffer_kb * 1000 <= INTEL_NATIVE_BITSTREAM_MAX_BYTES
    assert rounded_buffer_kb * 1024 <= INTEL_NATIVE_BITSTREAM_MAX_BYTES


def test_step_error_formatter_reports_primary_frame_error_not_masked_by_finish():
    vbr = resolve_intel_vbr("70M")
    msg = format_intel_step_error(-6, 0, 0, 0, finish_rc=-50, vbr=vbr)
    assert "klatki 0" in msg
    assert "kod kroku -6" in msg
    assert "EncodeFrameAsync" in msg
    assert "target=70000k" in msg
    assert "buffer_kb=17500" in msg
    assert "finalizacja wtorna: kod -50" in msg
    assert "GetSurfaceForEncode" in describe_intel_step_error(-3)
    assert issubclass(IntelNativeStepError, RuntimeError)
    assert IntelNativeStepError is not IntelNativeFinalizationError


def test_exporter_checks_primary_step_error_before_finalization_error():
    step_idx = EXPORTER_SRC.index("if step_error_code is not None and not export_cancelled:")
    eof_idx = EXPORTER_SRC.index("if eof_at_zero and not export_cancelled:")
    fin_idx = EXPORTER_SRC.index("if finish_rc != 0 and not export_cancelled:")
    assert step_idx < eof_idx < fin_idx
    assert "clamp_intel_native_vbr(vbr)" in EXPORTER_SRC
    assert EXPORTER_SRC.index("clamp_intel_native_vbr(vbr)") < EXPORTER_SRC.index("intel_native_configure_vbr(")


def test_remove_empty_attempt_part_only_deletes_zero_byte_attempt_partial(tmp_path: Path):
    final = tmp_path / "20261110-1540.mp4"
    final.write_bytes(b"valid-previous-export")
    empty_part = tmp_path / "20261110-1540.direct-121523-ae31.part.mp4"
    empty_part.write_bytes(b"")
    nonempty_part = tmp_path / "20261110-1540.direct-121524-beef.part.mp4"
    nonempty_part.write_bytes(b"partial-video-bytes")
    other_file = tmp_path / "other.direct-121523-ae31.part.mp4"
    other_file.write_bytes(b"")

    assert remove_empty_attempt_part(str(empty_part), str(final), encoded_frames=0) is True
    assert not empty_part.exists()
    # Refuses non-empty partial, encoded > 0, final file, or unrelated stem
    assert remove_empty_attempt_part(str(nonempty_part), str(final), encoded_frames=0) is False
    assert nonempty_part.exists()
    assert remove_empty_attempt_part(str(final), str(final), encoded_frames=0) is False
    assert final.read_bytes() == b"valid-previous-export"
    assert remove_empty_attempt_part(str(other_file), str(final), encoded_frames=0) is False
    assert other_file.exists()
    empty_part.write_bytes(b"")
    assert remove_empty_attempt_part(str(empty_part), str(final), encoded_frames=1) is False
    assert empty_part.exists()
