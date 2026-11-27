"""P10.52B: one Lean offset rule for every backend.

The Pillow renderer (preview, CPU, Generic, AMD, Intel) and the NVIDIA Native
shader (``angle = (roll + style.calibration) ...``) must agree; the native style
receives ``lean_effective_offset(cfg)``.
"""
from __future__ import annotations

import pytest

from src.indicators.lean import lean_effective_offset, lean_visual_angle


def _native_angle(roll: float, cfg: dict) -> float:
    """Mirror of lean_indicator.cpp LeanIndicator::Render."""
    sens = float(cfg.get("sensitivity", 1.0)) or 1.0
    angle = (roll + lean_effective_offset(cfg)) * (-1.0 if cfg.get("invert_axis") else 1.0) * sens
    max_a = abs(float(cfg.get("max_angle", 30.0))) or 30.0
    return max(-max_a, min(max_a, angle))


@pytest.mark.parametrize("cfg", [
    {},
    {"calibration": 6.0},
    {"zero_offset": 4.0},                              # legacy layout: zero_offset only
    {"calibration": 0.0, "zero_offset": 0.0},          # GUI-created layout
    {"calibration": 2.0, "zero_offset": 5.0, "invert_axis": True, "sensitivity": 1.5},
    {"calibration": None, "zero_offset": "x"},         # unparsable -> 0
])
@pytest.mark.parametrize("roll", [-12.0, 0.0, 3.5, 25.0])
def test_pillow_and_native_rule_agree(cfg, roll):
    assert lean_visual_angle(roll, cfg) == pytest.approx(_native_angle(roll, cfg))


def test_effective_offset_values():
    assert lean_effective_offset({}) == 0.0
    assert lean_effective_offset({"calibration": 6.0}) == 6.0
    assert lean_effective_offset({"zero_offset": 4.0}) == -4.0
    assert lean_effective_offset({"calibration": 2.0, "zero_offset": 5.0}) == -3.0
