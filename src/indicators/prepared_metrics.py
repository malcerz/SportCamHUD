"""Small reusable source channels, prepared once outside the GUI interpreter."""
from types import SimpleNamespace
import numpy as np
from src.indicators.contract import indicator_metric
from src.telemetry_resolver import canonical_telemetry_field, resolve_samples_from_sources, resolve_current_presentation


def metric_channel_name(key, cfg):
    if indicator_metric(key, cfg) is None:
        return None
    source = str(cfg.get("_resolved_source") or cfg.get("source") or ("fit" if key.startswith("fit_") else "gpx" if key.endswith("_gpx") else "gpmf"))
    field = str(cfg.get("field") or canonical_telemetry_field(key[:-4] if key.endswith("_gpx") else key))
    field = {"altitude": "alt", "dist": "distance", "ground_speed": "speed"}.get(field, field)
    if source != "fit":
        field = {"enhanced_speed": "speed", "enhanced_altitude": "alt"}.get(field, field)
    speed_mode = str(cfg.get("speed_mode") or "2d").lower()
    dist_mode = str(cfg.get("distance_mode") or "2d").lower()
    if field == "speed" and speed_mode == "3d":
        return f"metric_{source}_{field}_3d"
    if field == "distance" and dist_mode == "3d":
        return f"metric_{source}_{field}_3d"
    return f"metric_{source}_{field}"


def prepare_metric_columns(ctx, records, *, only_channels=None):
    source_view = SimpleNamespace(**{k: ctx.get(k) for k in (
        "speed_samples", "speed_3d_samples", "track_samples", "track_3d_samples", "alt_samples",
        "gpx_speed_samples", "gpx_speed_3d_samples", "gpx_track_samples", "gpx_track_3d_samples", "gpx_alt_samples")})
    fit = ctx.get("fit_data") or {}
    result = {}
    # One vectorised column per channel (same values as the per-frame scalar
    # resolver; unsupported inputs fall back to it inside resolve_column).
    from src.telemetry_presentation_batch import BatchContext, resolve_column
    batch = getattr(records, "_batch_ctx", None)
    if batch is None:
        if hasattr(records, "columns") and hasattr(records, "base_dt") and "target_ts" in records.columns:
            base = records.base_dt.replace(tzinfo=None) if records.base_dt.tzinfo is not None else records.base_dt
            base_us = int(np.array([base], dtype="datetime64[us]").astype(np.int64)[0])
            ts_us = base_us + np.rint(np.asarray(records.columns["target_ts"], dtype=np.float64) * 1_000_000.0).astype(np.int64)
            batch = BatchContext(None, target_us=ts_us)
        else:
            batch = BatchContext([record.target_dt for record in records])
    mapper = getattr(fit, "active_time_mapper", None)
    for source in ("fit", "gpx", "gpmf"):
        fields = ["speed", "alt", "distance", "speed_3d", "distance_3d"]
        if source == "fit":
            fields.extend(["enhanced_speed", "enhanced_altitude"])
        for field in fields:
            channel_name = f"metric_{source}_{field}"
            if only_channels is not None and channel_name not in only_channels:
                continue
            base_field = field[:-3] if field.endswith("_3d") else field
            mode = "3d" if field.endswith("_3d") else "2d"
            if field == "speed_3d":
                if source == "fit":
                    samples = fit.get("speed_3d") or []
                elif source == "gpx":
                    samples = ctx.get("gpx_speed_3d_samples") or []
                else:
                    samples = ctx.get("speed_3d_samples") or []
            elif field == "distance_3d":
                from src.telemetry_resolver import resolve_distance_samples
                samples = resolve_distance_samples(
                    source, gpmf_track=ctx.get("track_samples"), gpmf_track_3d=ctx.get("track_3d_samples"),
                    fit_data=fit, gpx_track=ctx.get("gpx_track_samples"), gpx_track_3d=ctx.get("gpx_track_3d_samples"),
                    mode="3d"
                ) or []
            else:
                samples = resolve_samples_from_sources(field, source, gpmf=source_view, fit_data=fit, gpx=source_view)
            if not samples:
                continue
            cfg = {"source": source, "field": base_field}
            result[channel_name] = np.array(
                resolve_column(batch, samples, base_field, cfg,
                    active_time_mapper=mapper if source == "fit" else None),
                dtype=np.float64)
    return result


def metric_channels(layout):
    """(indicator key, channel) of every metric consumer; depends on the layout only."""
    return [(key, channel) for key, cfg in layout.get("indicators", {}).items()
            if (channel := metric_channel_name(key, cfg))]


def bind_metric_values(data, layout, cache, frame, channels=None):
    """Attach new visual consumers with O(widget-count) prepared scalar reads.

    ``channels`` is ``metric_channels(layout)`` computed once by a caller that
    binds many frames of the same layout (prepare_native_states).
    """
    if not hasattr(cache, "has_channel"):
        return data
    avail = data.get("indicator_availability") or {}
    for key, channel in (metric_channels(layout) if channels is None else channels):
        if avail.get(key) is False:
            continue
        if cache.has_channel(channel):
            data["indicator_values"][key] = cache.get_scalar(channel, frame)
    return data
