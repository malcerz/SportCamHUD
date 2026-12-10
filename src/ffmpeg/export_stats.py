"""Runtime encoder statistics shared by live progress and export completion."""

from __future__ import annotations

import re
from typing import Any


def _numeric(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def is_av1_quality_metric(stats: dict[str, Any] | None) -> bool:
    stats = stats or {}
    enc = str(
        stats.get("actual_encoder")
        or stats.get("encoder_name")
        or stats.get("codec")
        or ""
    ).lower()
    return (
        bool(stats.get("is_av1"))
        or "av1" in enc
        or stats.get("quant_metric") == "base_q_idx"
    )


def summarize_generic_qp_stats(stats: dict[str, Any] | None) -> dict[str, Any]:
    """Compute classical average QP for Generic D3D11 from real native samples only."""
    stats = stats or {}
    try:
        qp_samples = max(0, int(stats.get("qp_samples") or 0))
    except (TypeError, ValueError):
        qp_samples = 0
    try:
        qp_sum = float(stats.get("qp_sum") or 0.0)
    except (TypeError, ValueError):
        qp_sum = 0.0
    if is_av1_quality_metric(stats):
        return {
            "is_av1": True,
            "avg_qp": None,
            "qp_avg": None,
            "qp_min": None,
            "qp_max": None,
            "qp_samples": qp_samples,
        }
    if qp_samples <= 0 or qp_sum <= 0.0:
        return {
            "is_av1": False,
            "avg_qp": None,
            "qp_avg": None,
            "qp_min": None,
            "qp_max": None,
            "qp_samples": 0,
        }
    avg_qp = qp_sum / qp_samples
    try:
        qp_min = int(stats["qp_min"]) if stats.get("qp_min") is not None else None
    except (TypeError, ValueError):
        qp_min = None
    try:
        qp_max = int(stats["qp_max"]) if stats.get("qp_max") is not None else None
    except (TypeError, ValueError):
        qp_max = None
    return {
        "is_av1": False,
        "quant_metric": "QP",
        "quant_source": "generic_d3d11_native",
        "avg_qp": avg_qp,
        "qp_avg": avg_qp,
        "qp_min": qp_min,
        "qp_max": qp_max,
        "qp_samples": qp_samples,
    }


def live_render_avg_qp(hud_state: dict[str, Any] | None) -> float | None:
    """Read the classical encoder average published by the live render HUD."""
    hud_state = hud_state or {}
    if is_av1_quality_metric(hud_state):
        return None
    for key in ("avg_qp", "qp_avg", "mean_qp"):
        value = _numeric(hud_state.get(key))
        if value is not None:
            return value
    match = re.search(
        r"\bQP\s+avg\s*:\s*([0-9]+(?:\.[0-9]+)?)",
        str(hud_state.get("compression_text", "")),
        re.IGNORECASE,
    )
    return _numeric(match.group(1)) if match else None


def resolve_render_avg_qp(
    stats: dict[str, Any] | None,
    *,
    generation_id: int,
    live_qp: Any = None,
    live_generation_id: int = 0,
) -> float | None:
    """Resolve only classical QP and use live fallback only for this generation."""
    stats = stats or {}
    try:
        stats_generation = int(stats.get("generation_id", 0) or 0)
    except (TypeError, ValueError):
        stats_generation = 0
    try:
        current_generation = int(generation_id or 0)
    except (TypeError, ValueError):
        current_generation = 0
    if stats_generation > 0 and current_generation > 0 and stats_generation != current_generation:
        return None
    if is_av1_quality_metric(stats):
        return None
    candidates = (
        stats.get("avg_qp"),
        stats.get("qp_avg"),
        (stats.get("encoder_stats") or {}).get("qp_avg"),
        (stats.get("amf_stats") or {}).get("avg_qp"),
        (stats.get("generic_stats") or {}).get("avg_qp"),
    )
    for candidate in candidates:
        value = _numeric(candidate)
        if value is not None:
            return value
    if current_generation > 0 and current_generation == live_generation_id:
        return _numeric(live_qp)
    return None
