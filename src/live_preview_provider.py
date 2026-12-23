"""Lightweight per-frame preview HUD provider (P10.61E2).

Decouples interactive Project-tab readiness (UI READY) from full-timeline
PreparedHUDModel export precomputation (EXPORT READY).

Design invariants:
- ZERO duplicated telemetry interpolation: delegates every single frame
  evaluation to the exact same ``build_telemetry_cache(..., frame_start=idx,
  frame_stop=idx+1, return_columnar=True)`` + ``prepare_metric_columns`` +
  ``bind_metric_values`` + ``build_chart_data`` pipeline used by export.
- Thread-safe and side-effect-free: passes ``field_samples`` directly into
  ``build_telemetry_cache`` instead of mutating global ``WORKER_CACHE``.
- Pending heavy channels (async Compass, async Lean) never display fake zeros,
  stale values from a previous project, or raw GPS fallbacks that jump when
  the calibrated result arrives; they expose explicit ``pending_indicators``
  with ``value=None`` until ready, then transition seamlessly to exact values.
- NEVER used for export: export strictly requires a full
  ``PreparedHUDFrameProvider`` satisfying ``PrepareContract``.
"""

from __future__ import annotations

import copy
import math
import threading
from collections import OrderedDict
from contextlib import contextmanager
from datetime import timedelta
from typing import Any, Optional

from src.prepared_hud_frames import HUDProviderClosed


class LivePreviewFrameProvider:
    """On-demand single-frame HUD provider for interactive editor preview."""

    is_live: bool = True

    def __init__(
        self,
        *,
        telemetry: Any,
        layout: dict[str, Any],
        fps: float,
        duration_s: float,
        total_frames: int,
        video_timeline: Any = None,
        gps_track: Optional[list] = None,
        tz_offset_hours: Any = "system",
        load_generation: int = 0,
        source_token: Any = None,
        max_frame_cache: int = 32,
    ) -> None:
        self._lock = threading.RLock()
        self._closed = False
        self._telemetry = telemetry
        self.fps = float(fps) if fps and float(fps) > 0 else 29.97
        self.duration_s = float(duration_s or 0.0)
        self.frames = max(1, int(total_frames or 1))
        self.timeline = video_timeline
        self._gps_track_raw = (
            gps_track if gps_track is not None
            else (getattr(telemetry, "gps_track", None) or [])
        )
        self._tz_offset_hours = tz_offset_hours
        self.load_generation = int(load_generation)
        self.source_token = source_token
        self._max_frame_cache = max(4, int(max_frame_cache))
        self._frame_cache: OrderedDict[tuple[int, Any], dict[str, Any]] = OrderedDict()

        # Prepared static state (rebuilt only on data-layout change, never on visual edit)
        self._layout: dict[str, Any] = {}
        self.data_layout: dict[str, Any] = {}
        self._data_layout_sig: Any = None
        self._chart_data: dict[str, Any] = {}
        self._range_cache: dict[str, Any] = {}
        self._auto_ranges: dict[str, tuple[float, float]] = {}
        self._map_headings_by_smooth: dict[float, list] = {}
        self._gps_trk_map: list = []
        self._source_view_ctx: dict[str, Any] = {}

        self.refresh_for_layout(layout, force=True)

    @classmethod
    def from_controller(
        cls,
        ctrl: Any,
        *,
        load_generation: Optional[int] = None,
        source_token: Any = None,
    ) -> "LivePreviewFrameProvider":
        """Create a live preview provider directly from controller state (no ffprobe)."""
        tel = getattr(ctrl, "telemetry", None)
        timeline = getattr(ctrl, "video_timeline", None)
        fps = 0.0
        cached_probe = getattr(ctrl, "_export_probe_cache", None)
        if cached_probe is not None and isinstance(cached_probe, tuple) and len(cached_probe) >= 2:
            if isinstance(cached_probe[1], dict) and cached_probe[1].get("fps"):
                fps = float(cached_probe[1]["fps"])
        if fps <= 0.0:
            fps = float(getattr(ctrl, "fps", 0.0) or 0.0)
        if fps <= 0.0 and getattr(ctrl, "video_metadata", None) is not None:
            fps = float(getattr(ctrl.video_metadata, "fps", 0.0) or 0.0)
        if fps <= 0.0:
            fps = 29.97

        duration_s = float(getattr(ctrl, "video_duration_s", 0.0) or 0.0)
        if timeline is not None and getattr(timeline, "clip_count", 0) > 0:
            total_frames = max(1, sum(timeline.output_frame_counts(fps)))
            duration_s = total_frames / fps
        else:
            total_frames = max(1, int(math.ceil(duration_s * fps))) if duration_s > 0 else 1

        gps_track = (
            ctrl._project_map_gps_track()
            if hasattr(ctrl, "_project_map_gps_track")
            else list(getattr(tel, "gps_track", None) or ())
        )
        from src.local_time import resolve_display_timezone
        layout = getattr(ctrl, "layout", None) or {}
        tz = resolve_display_timezone(layout)
        gen = int(load_generation if load_generation is not None else getattr(ctrl, "_project_load_generation", 0))
        tok = source_token if source_token is not None else (
            ctrl._hud_source_token() if hasattr(ctrl, "_hud_source_token") else (gen,)
        )
        return cls(
            telemetry=tel,
            layout=layout,
            fps=fps,
            duration_s=duration_s,
            total_frames=total_frames,
            video_timeline=timeline,
            gps_track=gps_track,
            tz_offset_hours=tz,
            load_generation=gen,
            source_token=tok,
        )

    def is_closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._frame_cache.clear()
            self._chart_data.clear()
            self._map_headings_by_smooth.clear()

    def cleanup(self, force: bool = False) -> bool:
        del force
        self.close()
        return True

    @contextmanager
    def lease(self, owner: str = "preview"):
        del owner
        with self._lock:
            if self._closed:
                raise HUDProviderClosed("NOT READY: live preview provider zostal zamkniety")
        yield self

    def frame_index(self, seconds: float) -> int:
        """Exact mirror of PreparedHUDFrameProvider.frame_index."""
        seconds = max(0.0, float(seconds))
        if self.timeline is not None and getattr(self.timeline, "clip_count", 0):
            clip, local = self.timeline.global_to_clip(seconds)
            counts = self.timeline.output_frame_counts(self.fps)
            index = (
                sum(counts[:clip])
                + int(math.floor(local * self.fps + 0.5))
                - round(self.timeline.clips[clip].local_start_s * self.fps)
            ) if clip is not None else 0
        else:
            index = int(math.floor(seconds * self.fps + 0.5))
        return min(self.frames - 1, max(0, index))

    def refresh_for_layout(self, layout: dict[str, Any], *, force: bool = False, source_token: Any = None) -> bool:
        """Update layout snapshot; rebuild static charts/ranges ONLY on data-layout change."""
        from src.ffmpeg.intel_native_exporter import intel_hud_data_layout
        from src.local_time import resolve_display_timezone
        import json

        with self._lock:
            if self._closed:
                return False
            layout_copy = copy.deepcopy(layout or {})
            data_layout = intel_hud_data_layout(dict(layout_copy, cut_regions=[]))
            tz = resolve_display_timezone(layout_copy)
            new_tok = self.source_token if source_token is None else source_token
            sig = (
                json.dumps(data_layout, sort_keys=True, default=str),
                str(tz),
                new_tok,
            )
            if not force and sig == self._data_layout_sig:
                # Purely visual edit (x/y/size/color/font/icon/etc.) -> zero recomputation!
                self._layout = layout_copy
                return False

            self._layout = layout_copy
            self.data_layout = data_layout
            self._tz_offset_hours = tz
            self.source_token = new_tok
            self._data_layout_sig = sig
            self._frame_cache.clear()
            self._rebuild_static_state_locked()
            return True

    def invalidate_frames(self, *, source_token: Any = None, gps_track: Optional[list] = None) -> None:
        """Invalidate cached frames & static state (e.g. after telemetry sync change)."""
        with self._lock:
            if self._closed:
                return
            if source_token is not None:
                self.source_token = source_token
            if gps_track is not None:
                self._gps_track_raw = gps_track
            self._frame_cache.clear()
            self._map_headings_by_smooth.clear()
            self._data_layout_sig = None
            self._rebuild_static_state_locked()

    def _rebuild_static_state_locked(self) -> None:
        from src.overlay_renderer import build_chart_data
        from src.telemetry_resolver import resolve_distance_samples, distance_max_m
        from src.indicators.frame_data import compute_indicator_auto_ranges
        from src.map_gps import map_track

        tel = self._telemetry
        layout = self._layout
        fit_data = getattr(tel, "fit_data", None) or {}
        speed_samples = getattr(tel, "speed_samples", None) or []
        speed_3d_samples = getattr(tel, "speed_3d_samples", None) or []
        track_samples = getattr(tel, "track_samples", None) or []
        track_3d_samples = getattr(tel, "track_3d_samples", None) or []
        alt_samples = getattr(tel, "alt_samples", None) or []
        iso_samples = getattr(tel, "iso_samples", None) or []
        exposure_samples = getattr(tel, "exposure_samples", None) or []
        temperature_samples = getattr(tel, "temperature_samples", None) or []
        gpx_speed_samples = getattr(tel, "gpx_speed_samples", None) or []
        gpx_speed_3d_samples = getattr(tel, "gpx_speed_3d_samples", None) or []
        gpx_track_samples = getattr(tel, "gpx_track_samples", None) or []
        gpx_track_3d_samples = getattr(tel, "gpx_track_3d_samples", None) or []
        gpx_alt_samples = getattr(tel, "gpx_alt_samples", None) or []
        gpx_power_samples = getattr(tel, "gpx_power_samples", None) or []
        gpx_atemp_samples = getattr(tel, "gpx_atemp_samples", None) or []
        gpx_hr_samples = getattr(tel, "gpx_hr_samples", None) or []
        gpx_cad_samples = getattr(tel, "gpx_cad_samples", None) or []
        start_dt_utc = getattr(tel, "start_dt_utc", None)

        self._source_view_ctx = {
            "speed_samples": speed_samples,
            "speed_3d_samples": speed_3d_samples,
            "track_samples": track_samples,
            "track_3d_samples": track_3d_samples,
            "alt_samples": alt_samples,
            "gpx_speed_samples": gpx_speed_samples,
            "gpx_speed_3d_samples": gpx_speed_3d_samples,
            "gpx_track_samples": gpx_track_samples,
            "gpx_track_3d_samples": gpx_track_3d_samples,
            "gpx_alt_samples": gpx_alt_samples,
            "fit_data": fit_data,
        }

        self._gps_trk_map = map_track(self._gps_track_raw)

        end_dt_utc = None
        if self.timeline is not None and getattr(self.timeline, "clip_count", 0):
            from src.multifile import timeline_absolute_end
            end_dt_utc = timeline_absolute_end(self.timeline)
        if end_dt_utc is None and start_dt_utc and self.duration_s:
            end_dt_utc = start_dt_utc + timedelta(seconds=self.duration_s)

        source_ranges: dict[str, tuple[Any, Any]] = {}
        if fit_data:
            if isinstance(fit_data, dict):
                all_fit_pts = [s for s in fit_data.values() if s]
            elif hasattr(fit_data, "field_catalog"):
                all_fit_pts = [e["samples"] for e in fit_data.field_catalog.values() if e.get("samples")]
            else:
                all_fit_pts = []
            if all_fit_pts:
                source_ranges["fit"] = (min(s[0][0] for s in all_fit_pts), max(s[-1][0] for s in all_fit_pts))

        def _get_src_samples(src_name: str) -> tuple[list, list, list]:
            if src_name == "gpx":
                return (gpx_speed_samples, gpx_track_samples, gpx_alt_samples)
            if src_name == "fit":
                fit_d = fit_data or {}
                def _g(k):
                    if isinstance(fit_d, dict):
                        return fit_d.get(k, [])
                    if hasattr(fit_d, "field_catalog") and k in fit_d.field_catalog:
                        return fit_d.field_catalog[k].get("samples", [])
                    return fit_d.get(k, []) if hasattr(fit_d, "get") else []
                return (_g("speed"), resolve_distance_samples("fit", fit_data=fit_d), _g("alt"))
            return (speed_samples, track_samples, alt_samples)

        def _resolve_stream_samples(field_name: str, source: str = "fit", indicator_key: str | None = None) -> list:
            del indicator_key
            if source == "fit":
                fit_d = fit_data or {}
                if field_name in ("distance", "dist", "track"):
                    return resolve_distance_samples("fit", fit_data=fit_d)
                aliases = {
                    "power": ("power", "curVpower"), "hr": ("hr", "heart_rate"),
                    "cad": ("cad", "cadence"),
                    "temperature": ("temperature", "atemp", "garmin_temperature", "device_temperature"),
                    "atemp": ("atemp", "temperature", "garmin_temperature", "device_temperature"),
                    "battery": ("battery", "battery_soc", "garmin_battery_percent", "battery_pct"),
                    "speed": ("speed", "enhanced_speed"), "alt": ("alt", "altitude", "enhanced_altitude"),
                }.get(field_name, (field_name,))
                for alias in aliases:
                    if isinstance(fit_d, dict) and fit_d.get(alias):
                        return fit_d[alias]
                return []
            if source == "gpx":
                return list({
                    "distance": gpx_track_samples, "dist": gpx_track_samples, "track": gpx_track_samples,
                    "speed": gpx_speed_samples, "alt": gpx_alt_samples, "altitude": gpx_alt_samples,
                    "power": gpx_power_samples, "atemp": gpx_atemp_samples,
                    "hr": gpx_hr_samples, "cad": gpx_cad_samples,
                }.get(field_name, []) or [])
            if source == "gpmf":
                return list({
                    "distance": track_samples, "dist": track_samples, "track": track_samples,
                    "speed": speed_samples, "alt": alt_samples, "altitude": alt_samples,
                    "iso": iso_samples, "exposure": exposure_samples, "temperature": temperature_samples,
                }.get(field_name, []) or [])
            return []

        act_mapper = getattr(fit_data, "active_time_mapper", None) if fit_data else None
        self._chart_data = build_chart_data(
            layout,
            _get_src_samples,
            _resolve_stream_samples,
            start_dt_utc=start_dt_utc,
            end_dt_utc=end_dt_utc,
            source_activity_ranges=source_ranges,
            active_time_mapper=act_mapper,
        )

        indic = layout.get("indicators", {})
        dist_ind = indic.get("dist_visual") or indic.get("dist_text") or indic.get("fit_distance_text") or {}
        dist_src = dist_ind.get("source", "fit" if "fit_distance_text" in indic else "gpmf")
        distance_stream = resolve_distance_samples(
            dist_src, gpmf_track=track_samples, fit_data=fit_data, gpx_track=gpx_track_samples,
        )
        self._range_cache = {"max_distance_m": distance_max_m(distance_stream)}

        self._auto_ranges = compute_indicator_auto_ranges(
            layout,
            speed_samples=speed_samples,
            speed_3d_samples=speed_3d_samples,
            track_samples=track_samples,
            track_3d_samples=track_3d_samples,
            alt_samples=alt_samples,
            iso_samples=iso_samples,
            exposure_samples=exposure_samples,
            temperature_samples=temperature_samples,
            gpx_speed_samples=gpx_speed_samples,
            gpx_speed_3d_samples=gpx_speed_3d_samples,
            gpx_track_samples=gpx_track_samples,
            gpx_track_3d_samples=gpx_track_3d_samples,
            gpx_alt_samples=gpx_alt_samples,
            gpx_power_samples=gpx_power_samples,
            gpx_atemp_samples=gpx_atemp_samples,
            gpx_hr_samples=gpx_hr_samples,
            gpx_cad_samples=gpx_cad_samples,
            fit_data=fit_data,
        )

    def _collect_live_field_samples_and_pending(self) -> tuple[dict[str, Any], frozenset[str], tuple]:
        """Snapshot currently-ready async channels (Lean, Compass) and identify pending ones."""
        from src.telemetry_compass_hybrid import hybrid_enabled
        from src.gui.qt._mixins.project_mixin import is_compass_active, _lean_indicator_params

        tel = self._telemetry
        layout = self._layout
        inds = layout.get("indicators", {}) if isinstance(layout, dict) else {}
        avail = layout.get("_indicator_availability") or {}

        pending: set[str] = set()
        fs: dict[str, Any] = {
            "speed_samples": getattr(tel, "speed_samples", None) or [],
            "track_samples": getattr(tel, "track_samples", None) or [],
            "alt_samples": getattr(tel, "alt_samples", None) or [],
            "iso_samples": getattr(tel, "iso_samples", None) or [],
            "exposure_samples": getattr(tel, "exposure_samples", None) or [],
            "temperature_samples": getattr(tel, "temperature_samples", None) or [],
            "slope_samples": getattr(tel, "slope_samples", None) or [],
            "heading_samples": getattr(tel, "heading_samples", None) or [],
            "gpx_heading_samples": getattr(tel, "gpx_heading_samples", None) or [],
            "gpx_slope_samples": getattr(tel, "gpx_slope_samples", None) or [],
            "gpx_battery_samples": getattr(tel, "gpx_battery_samples", None) or [],
            "accel_x_samples": getattr(tel, "accel_x_samples", None) or [],
            "accel_y_samples": getattr(tel, "accel_y_samples", None) or [],
            "accel_z_samples": getattr(tel, "accel_z_samples", None) or [],
            "accel_magnitude_samples": getattr(tel, "accel_magnitude_samples", None) or [],
            "gyro_x_samples": getattr(tel, "gyro_x_samples", None) or [],
            "gyro_y_samples": getattr(tel, "gyro_y_samples", None) or [],
            "gyro_z_samples": getattr(tel, "gyro_z_samples", None) or [],
            "gyro_magnitude_samples": getattr(tel, "gyro_magnitude_samples", None) or [],
        }

        # Hybrid compass readiness
        compass_ready_sig: Any = None
        compass_cfg = inds.get("compass", {})
        if isinstance(compass_cfg, dict) and is_compass_active(compass_cfg) and hybrid_enabled(compass_cfg):
            if tel is not None and tel.compass_prepared(compass_cfg):
                res = getattr(tel, "_compass_result", None)
                hyb = getattr(res, "samples", None)
                if hyb is not None and len(hyb):
                    fs["compass_hybrid_samples"] = hyb
                compass_ready_sig = ("ready", getattr(tel, "_compass_token", None), id(hyb))
            else:
                pending.add("compass")
                compass_ready_sig = ("pending",)

        # Lean readiness (use already-cached timelines; never block preview thread computing Lean!)
        lean_timelines: dict[str, Any] = {}
        lean_ready_sig: list[tuple[str, Any]] = []
        lt_cache = getattr(tel, "_lean_roll_cache", None) or {}
        for key, axis, smooth_s in _lean_indicator_params(layout):
            if avail.get(key) is False:
                continue
            cache_k = f"{axis}_{smooth_s:.2f}"
            if tel is not None and tel.lean_prepared(axis, smooth_s):
                tl = lt_cache.get(cache_k)
                if tl is not None:
                    lean_timelines[cache_k] = tl
                    lean_timelines[key] = tl
                lean_ready_sig.append((key, ("ready", id(tl))))
            else:
                st = tel.lean_preparation_state(axis, smooth_s) if tel is not None else {"state": "unavailable"}
                if st.get("state") in ("unavailable", "failed"):
                    lean_ready_sig.append((key, (st.get("state"),)))
                else:
                    pending.add(key)
                    lean_ready_sig.append((key, ("pending",)))

        # Raw gyro lean timelines if configured
        for key, cfg in inds.items():
            if not isinstance(cfg, dict) or not cfg.get("enabled", True):
                continue
            if str(cfg.get("form", "")).strip().lower() != "lean" and key != "lean_indicator":
                continue
            lsrc = str(cfg.get("source", "gyro")).strip().lower()
            if lsrc.startswith("raw_gyro"):
                raw_axis = lsrc.split("_")[-1]
                if raw_axis not in ("x", "y", "z"):
                    raw_axis = "z"
                smooth_s = float(cfg.get("lean_smoothing_s", 0.0) or 0.0)
                rk = f"raw_gyro_{raw_axis}_{smooth_s:.2f}"
                if rk in lt_cache:
                    lean_timelines[rk] = lt_cache[rk]
                    lean_timelines[key] = lt_cache[rk]
                    lean_ready_sig.append((key, ("raw_ready", id(lt_cache[rk]))))
                elif tel is not None and hasattr(tel, "get_raw_gyro_timeline"):
                    tl = tel.get_raw_gyro_timeline(raw_axis, smooth_s)
                    if tl:
                        lean_timelines[rk] = tl
                        lean_timelines[key] = tl
                        lean_ready_sig.append((key, ("raw_ready", id(tl))))

        fs["lean_timelines"] = lean_timelines
        readiness_key = (compass_ready_sig, tuple(lean_ready_sig))
        return fs, frozenset(pending), readiness_key

    def _get_map_headings_locked(self) -> Optional[list]:
        inds = self._layout.get("indicators", {}) if isinstance(self._layout, dict) else {}
        tm_cfg = inds.get("track_map")
        if not isinstance(tm_cfg, dict) or not tm_cfg.get("enabled", True):
            return None
        smooth_s = float(tm_cfg.get("map_rotation_smoothing_s", 0.0) or 0.0)
        if smooth_s not in self._map_headings_by_smooth:
            from src.map_gps import map_headings
            self._map_headings_by_smooth[smooth_s] = map_headings(self._gps_trk_map, smooth_s)
        return self._map_headings_by_smooth[smooth_s]

    def frame(self, frame_index: int, channels=None) -> dict[str, Any]:
        """Resolve exact HUD frame data for *frame_index* via the shared precompute pipeline."""
        idx = int(frame_index)
        if not 0 <= idx < self.frames:
            raise IndexError(idx)

        with self._lock:
            if self._closed:
                raise HUDProviderClosed("NOT READY: live preview provider zostal zamkniety")
            fs, pending, readiness_key = self._collect_live_field_samples_and_pending()
            cache_key = (idx, readiness_key)
            cached = self._frame_cache.get(cache_key)
            if cached is not None:
                self._frame_cache.move_to_end(cache_key)
                # Return shallow copy of dict with fresh indicator_values so callers cannot mutate cache
                out = dict(cached)
                if "indicator_values" in out and isinstance(out["indicator_values"], dict):
                    out["indicator_values"] = dict(out["indicator_values"])
                return out

            tel = self._telemetry
            start_dt_utc = getattr(tel, "start_dt_utc", None)
            if start_dt_utc is None:
                from datetime import datetime, timezone
                start_dt_utc = datetime(1970, 1, 1, tzinfo=timezone.utc)

            map_headings_cached = self._get_map_headings_locked()

            from src.telemetry_precompute import build_telemetry_cache
            from src.indicators.prepared_metrics import (
                prepare_metric_columns,
                bind_metric_values,
                metric_channels,
            )

            needed_channels = {ch for _, ch in (metric_channels(self.data_layout) if channels is None else channels)}
            one_cache = build_telemetry_cache(
                layout=self._layout,
                base_dt=start_dt_utc,
                tz_offset_hours=self._tz_offset_hours,
                start_dt_utc=start_dt_utc,
                speed_samples=getattr(tel, "speed_samples", None) or [],
                speed_3d_samples=getattr(tel, "speed_3d_samples", None) or [],
                track_samples=getattr(tel, "track_samples", None) or [],
                track_3d_samples=getattr(tel, "track_3d_samples", None) or [],
                alt_samples=getattr(tel, "alt_samples", None) or [],
                iso_samples=getattr(tel, "iso_samples", None) or [],
                exposure_samples=getattr(tel, "exposure_samples", None) or [],
                temperature_samples=getattr(tel, "temperature_samples", None) or [],
                gpx_speed_samples=getattr(tel, "gpx_speed_samples", None) or [],
                gpx_speed_3d_samples=getattr(tel, "gpx_speed_3d_samples", None) or [],
                gpx_track_samples=getattr(tel, "gpx_track_samples", None) or [],
                gpx_track_3d_samples=getattr(tel, "gpx_track_3d_samples", None) or [],
                gpx_alt_samples=getattr(tel, "gpx_alt_samples", None) or [],
                gpx_power_samples=getattr(tel, "gpx_power_samples", None) or [],
                gpx_atemp_samples=getattr(tel, "gpx_atemp_samples", None) or [],
                gpx_hr_samples=getattr(tel, "gpx_hr_samples", None) or [],
                gpx_cad_samples=getattr(tel, "gpx_cad_samples", None) or [],
                fit_data=getattr(tel, "fit_data", None) or {},
                gps_track=self._gps_track_raw,
                chart_data=self._chart_data,
                _range_cache=self._range_cache,
                total_frames=self.frames,
                target_fps=self.fps,
                video_timeline=self.timeline,
                update_rate_step=1,
                frame_start=idx,
                frame_stop=idx + 1,
                return_columnar=True,
                field_samples=fs,
                precomputed_auto_ranges=self._auto_ranges,
                precomputed_map_headings=map_headings_cached,
                pending_indicators=pending,
                skip_prepare_contract_note=True,
            )
            if needed_channels:
                one_cache.columns.update(
                    prepare_metric_columns(self._source_view_ctx, one_cache, only_channels=needed_channels)
                )
            one_cache._batch_ctx = None
            data = one_cache.lookup(0)
            data = bind_metric_values(data, self.data_layout, one_cache, 0, channels)
            data["pending_indicators"] = pending

            self._frame_cache[cache_key] = data
            while len(self._frame_cache) > self._max_frame_cache:
                self._frame_cache.popitem(last=False)

            out = dict(data)
            if "indicator_values" in out and isinstance(out["indicator_values"], dict):
                out["indicator_values"] = dict(out["indicator_values"])
            return out

    def at_time(self, seconds: float) -> dict[str, Any]:
        return self.frame(self.frame_index(seconds))
