"""Device-independent HUD course from a synchronized activity.

Hybrid calibration and its on-disk cache remain unchanged. Only an entirely
unavailable reconstruction may use the selected, real activity or GoPro course stream.
"""
import numpy as np
from datetime import datetime, timezone
from src.telemetry_compass_hybrid import (
    HybridResult, compass_reference_inputs, compass_reference_source, sample_array, sample_hybrid_axis,
)


def activity_reference_when_unavailable(result, snapshot, cfg):
    if len(result.axis) and np.isfinite(result.axis[:, 1]).any():
        return result
    requested = compass_reference_source(snapshot, cfg)
    if requested not in ("fit", "gpx") and not (requested == "gpmf" and cfg.get("source") == "gpmf"):
        return result
    source, track, speed = compass_reference_inputs(snapshot, requested)
    if len(track) < 4:
        return result
    from src.telemetry_heading import derive_heading_samples
    track_rows = [(datetime.fromtimestamp(t, timezone.utc), lat, lon) for t, lat, lon in track]
    speed_rows = [(datetime.fromtimestamp(t, timezone.utc), v) for t, v in speed]
    samples = derive_heading_samples(track_rows, speed_rows)
    if not samples:
        return result
    reference_axis = sample_array(samples)
    axis = result.axis.copy() if len(result.axis) else reference_axis.copy()
    if len(result.axis):
        axis[:, 1] = sample_hybrid_axis(reference_axis, axis[:, 0])
    if not np.isfinite(axis[:, 1]).any():
        return result
    return HybridResult(axis, dict(
        status="ok", heading_source=source + "_course", hybrid_available=False,
        reference_source=source, hybrid_diagnostics=result.diagnostics,
        reason="Hybrid unavailable; synchronized activity course used for HUD presentation",
    ))
