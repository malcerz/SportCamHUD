"""Small reusable source channels, prepared once outside the GUI interpreter."""
from types import SimpleNamespace
import numpy as np
from src.indicators.contract import indicator_metric
from src.telemetry_resolver import canonical_telemetry_field, resolve_samples_from_sources, resolve_current_presentation


def metric_channel_name(key, cfg):
    if indicator_metric(key, cfg) is None:
        return None
    source = str(cfg.get("source") or ("fit" if key.startswith("fit_") else "gpx" if key.endswith("_gpx") else "gpmf"))
    field = str(cfg.get("field") or canonical_telemetry_field(key[:-4] if key.endswith("_gpx") else key))
    field = {"altitude": "alt", "dist": "distance", "ground_speed": "speed"}.get(field, field)
    if source != "fit":
        field = {"enhanced_speed": "speed", "enhanced_altitude": "alt"}.get(field, field)
    return f"metric_{source}_{field}"


def prepare_metric_columns(ctx, records):
    source_view = SimpleNamespace(**{k: ctx.get(k) for k in (
        "speed_samples", "track_samples", "alt_samples", "gpx_speed_samples", "gpx_track_samples", "gpx_alt_samples")})
    fit = ctx.get("fit_data") or {}
    result = {}
    targets = [record.target_dt for record in records]
    mapper = getattr(fit, "active_time_mapper", None)
    for source in ("fit", "gpx", "gpmf"):
        for field in (("speed", "alt", "distance", "enhanced_speed", "enhanced_altitude") if source == "fit"
                      else ("speed", "alt", "distance")):
            samples = resolve_samples_from_sources(field, source, gpmf=source_view, fit_data=fit, gpx=source_view)
            if not samples:
                continue
            cfg = {"source": source, "field": field}
            result[f"metric_{source}_{field}"] = np.array([
                resolve_current_presentation(samples, target, field, cfg,
                    active_time_mapper=mapper if source == "fit" else None)
                for target in targets], dtype=np.float64)
    return result


def bind_metric_values(data, layout, cache, frame):
    """Attach new visual consumers with O(widget-count) prepared scalar reads."""
    for key, cfg in layout.get("indicators", {}).items():
        channel = metric_channel_name(key, cfg)
        if channel and hasattr(cache, "has_channel") and cache.has_channel(channel):
            data["indicator_values"][key] = cache.get_scalar(channel, frame)
    return data
