"""Source-only rebinding of a prepared HUD model (FIT / GPX / GPMF switch without a full rebuild).

A prepared provider is bound to the indicator sources it was prepared with: the per-frame
``ind_<key>`` and primary ``speed`` / ``alt`` columns, the static availability and the auto
ranges all follow ``provider.prepared_data_layout``.  Reusing that provider for a layout in which
``speed_text`` (etc.) now reads another source left those values stale; only consumers that read
the keyed ``metric_*`` channels (NVIDIA ``#value``) followed the switch.

``rebind_prepared_hud_data`` derives a provider for the new bindings.  It recomputes only the
affected columns with the same resolver ``telemetry_precompute.build_telemetry_cache`` uses
(``telemetry_presentation_batch.resolve_column`` on the same target grid), so the result equals a
fresh preparation; every other column is shared by reference.  Cases it does not cover (distance,
cut-region export views, providers without on-disk columns) return ``None`` and keep the existing
full rebuild.
"""
from __future__ import annotations

import copy
import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Optional

import numpy as np

from src.indicators.contract import indicator_metric

# Keys whose values build_telemetry_cache stores as per-frame columns (ind_<key>) and that feed the
# primary speed/alt columns (first present key wins, like build_telemetry_cache).
_COLUMN_KEYS = ("speed_visual", "dist_visual", "alt_visual", "speed_text", "dist_text", "alt_text")
_PRIMARY = {"speed": ("speed_visual", "speed_text"), "alt": ("alt_visual", "alt_text"), "dist": ("dist_visual", "dist_text")}


def prepared_binding_layout(provider: Any) -> Optional[dict]:
    """The data layout a provider's values were prepared for (``None`` when unknown)."""
    layout = getattr(provider, "prepared_data_layout", None)
    if layout is None:
        layout = getattr(provider, "data_layout", None)
    return layout if isinstance(layout, dict) else None


def _bindings(layout: Optional[dict]) -> dict[str, tuple]:
    """Source and mode binding of every value-carrying indicator that a switch can change."""
    out: dict[str, tuple] = {}
    for key, cfg in ((layout or {}).get("indicators") or {}).items():
        if not isinstance(cfg, dict) or not cfg.get("enabled", True):
            continue
        cfg_source = str(cfg.get("source") or "auto").strip().lower()
        res_source = str(cfg.get("_resolved_source") or "").strip().lower()
        effective_source = res_source if res_source and res_source != "none" else cfg_source
        speed_mode = str(cfg.get("speed_mode", "2d")).lower()
        dist_mode = str(cfg.get("distance_mode", "2d")).lower()
        if key in _COLUMN_KEYS:
            if "speed" in key:
                out[key] = ("column", cfg_source, effective_source, speed_mode)
            elif "dist" in key:
                out[key] = ("column", cfg_source, effective_source, dist_mode)
            else:
                out[key] = ("column", cfg_source, effective_source)
        elif cfg.get("form") != "chart" and indicator_metric(key, cfg) is not None:
            metric = indicator_metric(key, cfg)
            field = str(cfg.get("field") or "")
            if metric == "speed":
                out[key] = (metric, cfg_source, effective_source, field, speed_mode)
            elif metric == "distance":
                out[key] = (metric, cfg_source, effective_source, field, dist_mode)
            else:
                out[key] = (metric, cfg_source, effective_source, field)
    return out


def source_binding_changes(provider: Any, data_layout: dict) -> set[str]:
    """Indicator keys whose source binding differs from what ``provider`` was prepared with."""
    prepared = prepared_binding_layout(provider)
    if prepared is None or not isinstance(data_layout, dict):
        return set()
    old, new = _bindings(prepared), _bindings(data_layout)
    return {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}


def _source_samples(ctx: dict, source: str, ftype: str, mode: str = "2d"):
    """Exactly build_telemetry_cache's per-key sample selection (speed / alt / dist), respecting 2D/3D mode."""
    fit = ctx.get("fit_data") or {}
    mode = str(mode or "2d").lower()
    if ftype == "speed":
        if source == "fit":
            return (fit.get("speed_3d") if mode == "3d" else (fit.get("enhanced_speed") or fit.get("speed"))) or []
        elif source == "gpx":
            return (ctx.get("gpx_speed_3d_samples") if mode == "3d" else ctx.get("gpx_speed_samples")) or []
        else:
            return (ctx.get("speed_3d_samples") if mode == "3d" else ctx.get("speed_samples")) or []
    elif ftype == "alt":
        if source == "fit":
            return (fit.get("enhanced_altitude") or fit.get("alt") or fit.get("altitude")) or []
        elif source == "gpx":
            return ctx.get("gpx_alt_samples") or []
        else:
            return ctx.get("alt_samples") or []
    elif ftype in ("dist", "distance"):
        from src.telemetry_resolver import resolve_distance_samples
        return resolve_distance_samples(
            source,
            gpmf_track=ctx.get("track_samples"),
            gpmf_track_3d=ctx.get("track_3d_samples"),
            fit_data=fit,
            gpx_track=ctx.get("gpx_track_samples"),
            gpx_track_3d=ctx.get("gpx_track_3d_samples"),
            mode=mode,
        ) or []
    return []


def _column(values) -> np.ndarray:
    return np.array([float(v) if v is not None else np.nan for v in values], dtype=np.float64)


def _save_derived_columns(old_manifest: str, cache, written: set[str], root: Path) -> str:
    """Manifest for export children: new files only for ``written`` columns, the rest by reference."""
    old_path = Path(old_manifest)
    old = json.loads(old_path.read_text(encoding="utf-8"))
    old_files = old.get("channel_files", {})
    ch_dir = root / "channels"
    ch_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    for name, arr in cache.columns.items():
        if name in written or name not in old_files:
            np.save(ch_dir / f"{name}.npy", np.asarray(arr))
            files[name] = f"channels/{name}.npy"
        else:
            files[name] = str((old_path.parent / old_files[name]).resolve())
    manifest = dict(old, string_tables=cache.string_tables, static=cache.static.to_dict(),
                    channel_files=files, npz_file=None)
    path = root / "manifest.json"
    path.write_text(json.dumps(manifest, separators=(",", ":")), encoding="utf-8")
    return str(path)


def rebind_prepared_hud_data(data: dict, ctx: dict) -> Optional[dict]:
    """Prepared HUD data for ``ctx`` derived from ``data`` (same telemetry, other indicator sources).

    Returns ``data`` itself when no binding changed and ``None`` when this change needs the full
    rebuild.
    """
    from src.ffmpeg.intel_native_exporter import intel_hud_data_layout
    from src.prepared_hud_frames import PreparedHUDFrameProvider
    from src.render_telemetry_cache import RenderTelemetryCache

    t0 = time.perf_counter()
    provider = data.get("provider")
    req_layout = intel_hud_data_layout(ctx["layout"])
    changed = source_binding_changes(provider, req_layout)
    if not changed:
        return data
    both = {**_bindings(prepared_binding_layout(provider)), **_bindings(req_layout)}
    if data.get("export_provider", provider) is not provider:
        return None  # cut-region export view: full rebuild
    cache = getattr(provider, "cache", None)
    manifest = getattr(provider, "columnar_manifest", None)
    if not isinstance(cache, RenderTelemetryCache) or not manifest or "target_ts" not in cache.columns:
        return None
    full_layout = ctx["layout"]
    availability = full_layout.get("_indicator_availability")
    if availability is None:
        return None

    indicators = full_layout.get("indicators") or {}
    enabled = {k for k, cfg in indicators.items() if isinstance(cfg, dict) and cfg.get("enabled", True)}
    column_changes = {k for k in changed if k in _COLUMN_KEYS}
    columns = dict(cache.columns)
    written: set[str] = set()
    ind_keys = set(cache.string_tables.get("ind_keys", []))

    if column_changes:
        from src.telemetry_presentation_batch import BatchContext, resolve_column
        base = cache.base_dt
        # Same naive-UTC grid build_telemetry_cache resolved on (record target_dt == base + target_ts),
        # built once as int64 microseconds: rint(ts * 1e6) is exact for these magnitudes and rounds like
        # timedelta(seconds=ts).
        base_us = np.array([base.replace(tzinfo=None)], dtype="datetime64[us]").astype(np.int64)[0]
        grid_us = base_us + np.rint(np.asarray(cache.columns["target_ts"], dtype=np.float64) * 1e6).astype(np.int64)
        target_dts = grid_us.astype("datetime64[us]").tolist()
        if base.tzinfo is not None:
            target_dts = [d.replace(tzinfo=base.tzinfo) for d in target_dts]
        batch = BatchContext(target_dts)
        if base.tzinfo is None:
            batch._us = grid_us
        fit = ctx.get("fit_data") or {}
        timeline = ctx.get("video_timeline")
        fit_mapper = timeline if (timeline is not None and getattr(timeline, "clip_count", 0)) else getattr(
            fit, "active_time_mapper", None)
        for key in sorted(column_changes):
            name = f"ind_{key}"
            if key not in enabled:
                columns.pop(name, None)
                ind_keys.discard(key)
                written.add(name)
                continue
            if availability.get(key) is False:
                columns[name] = np.full(cache.frames, np.nan)
                ind_keys.add(key)
                written.add(name)
                continue
            cfg = indicators[key]
            from src.indicators.availability import get_resolved_indicator_source
            source = get_resolved_indicator_source(key, cfg, **ctx)
            if "speed" in key:
                ftype = "speed"
                mode = str(cfg.get("speed_mode") or "2d").lower()
            elif "dist" in key:
                ftype = "dist"
                mode = str(cfg.get("distance_mode") or "2d").lower()
            else:
                ftype = "alt"
                mode = "2d"
            samples = _source_samples(ctx, source, ftype, mode=mode)
            values = resolve_column(batch, samples, ftype, cfg,
                                    active_time_mapper=fit_mapper if source == "fit" else None,
                                    timeline=timeline) if samples else [None] * batch.n
            columns[name] = _column(values)
            ind_keys.add(key)
            written.add(name)
        for primary, keys in _PRIMARY.items():
            if not column_changes & set(keys):
                continue
            present = [k for k in keys if k in enabled and k in indicators and availability.get(k) is not False]
            if present:
                columns[primary] = columns.get(f"ind_{present[0]}", np.full(cache.frames, np.nan))
            else:
                any_avail = any(availability.get(k) is not False for k in keys if k in indicators and k in enabled)
                if not any_avail and any(k in indicators and k in enabled for k in keys):
                    columns[primary] = np.full(cache.frames, np.nan)
                else:
                    from src.telemetry_precompute import _vectorize_linear_altitude, _vectorize_linear_speed
                    from src.telemetry_presentation_batch import target_seconds
                    start = ctx.get("start_dt_utc") or base
                    ref_dt = start.replace(tzinfo=None) if start.tzinfo is not None else start
                    if primary == "speed":
                        src = "fit" if fit.get("speed") else ("gpx" if ctx.get("gpx_speed_samples") else "gpmf")
                        vec = _vectorize_linear_speed(_source_samples(ctx, src, "speed"), target_dts,
                                                      target_seconds(batch, ref_dt), ref_dt)
                    elif primary == "alt":
                        src = "fit" if fit.get("alt") else ("gpx" if ctx.get("gpx_alt_samples") else "gpmf")
                        vec = _vectorize_linear_altitude(_source_samples(ctx, src, "alt"), target_dts,
                                                         target_seconds(batch, ref_dt), ref_dt)
                    else:
                        from src.telemetry_precompute import _vectorize_linear_distance
                        src = "fit" if fit.get("track") or fit.get("distance") else ("gpx" if ctx.get("gpx_track_samples") else "gpmf")
                        vec = _vectorize_linear_distance(_source_samples(ctx, src, "dist"), target_dts,
                                                         target_seconds(batch, ref_dt), ref_dt)
                    columns[primary] = _column(vec)
            written.add(primary)

    static = cache.static
    avail = dict(static.indicator_availability or {})
    ranges = dict(static.auto_ranges or {})
    for key in changed:
        ranges.pop(key, None)
        if key in availability:
            avail[key] = availability[key]
        else:
            avail.pop(key, None)
    if "dist" in written and "dist" in columns:
        valid_dist = columns["dist"][np.isfinite(columns["dist"])]
        new_max_dist = float(np.max(valid_dist)) if len(valid_dist) > 0 else static.max_distance_m
        static = replace(static, max_distance_m=new_max_dist)
    auto_layout = {"indicators": {k: indicators[k] for k in changed if k in enabled}}
    if auto_layout["indicators"]:
        from src.indicators.frame_data import compute_indicator_auto_ranges
        ranges.update(compute_indicator_auto_ranges(
            auto_layout,
            speed_samples=ctx.get("speed_samples") or [], speed_3d_samples=ctx.get("speed_3d_samples") or [],
            track_samples=ctx.get("track_samples") or [], track_3d_samples=ctx.get("track_3d_samples") or [],
            alt_samples=ctx.get("alt_samples") or [], iso_samples=ctx.get("iso_samples") or [],
            exposure_samples=ctx.get("exposure_samples") or [],
            temperature_samples=ctx.get("temperature_samples") or [],
            gpx_speed_samples=ctx.get("gpx_speed_samples") or [], gpx_speed_3d_samples=ctx.get("gpx_speed_3d_samples") or [],
            gpx_track_samples=ctx.get("gpx_track_samples") or [], gpx_track_3d_samples=ctx.get("gpx_track_3d_samples") or [],
            gpx_alt_samples=ctx.get("gpx_alt_samples") or [], gpx_power_samples=ctx.get("gpx_power_samples") or [],
            gpx_atemp_samples=ctx.get("gpx_atemp_samples") or [], gpx_hr_samples=ctx.get("gpx_hr_samples") or [],
            gpx_cad_samples=ctx.get("gpx_cad_samples") or [], fit_data=ctx.get("fit_data")))
    string_tables = dict(cache.string_tables, ind_keys=sorted(ind_keys))
    new_cache = RenderTelemetryCache(
        frames=cache.frames, fps=cache.fps, base_dt=cache.base_dt, tz_offset_hours=cache.tz_offset_hours,
        columns=columns, string_tables=string_tables,
        static=replace(static, indicator_availability=avail, auto_ranges=ranges),
        build_ms=cache.build_ms, memory_bytes=sum(getattr(v, "nbytes", 0) for v in columns.values()))
    derived = None
    try:
        derived = PreparedHUDFrameProvider(new_cache, provider.fps, provider.timeline)
        derived.data_layout = req_layout
        derived.prepared_data_layout = copy.deepcopy(req_layout)
        # The derived columns still map the source provider's unchanged files.
        derived._source_provider = provider
        provider.retain(f"view_{id(derived)}")
        root = Path(derived.prepare_snapshot()).parent / "columns"
        derived.columnar_manifest = _save_derived_columns(manifest, new_cache, written, root)
        from src.prepared_native_hud import derive_native_states
        derive_native_states(provider, derived, "speed" in written, "alt" in written, "dist" in written)
        print(f"[HUD DATA] DATA_REBIND: {sorted(changed)} columns={sorted(written)} "
              f"ms={(time.perf_counter() - t0) * 1000:.1f}", flush=True)
        return dict(data, provider=derived, export_provider=derived, telemetry_cache=new_cache)
    except Exception:
        if derived is not None and hasattr(derived, "cleanup"):
            derived.cleanup()
        raise
