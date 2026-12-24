"""Mixin for handling project loading, files selection, and telemetry parsing.

"""



from __future__ import annotations



from src.config_paths import default_layout_path



import json

import os

import subprocess

import tempfile

import threading

import time as _time

from datetime import datetime, timedelta, timezone

from pathlib import Path

from typing import Any



from PySide6.QtCore import QTimer, QUrl

import shiboken6

from PIL import Image



from src.gui.indicator_schemas import BUILTIN_FIELDS

from src.gui.layout_manager import normalize_layout

from src.gui.qt.models import normalize_indicator_decimal_defaults

from src.indicators.gauge import migrate_layout_compass_geometry

from src.multifile import build_timeline_from_paths, format_timeline_diagnostics, timeline_absolute_end

from src.telemetry_processed_cache import (

    apply_processed_cache,

    processed_cache_path,

    read_processed_cache,

    write_processed_cache,

)

from src.telemetry_extract import ensure_records_list, load_json_with_fallback


# Map status of a READY preparation with unavailable tiles (P10.53B).
MAP_STATUS_PARTIAL_PREFIX = "Mapa: niekompletna — "


def _qt_alive(*objects) -> bool:
    """False when any given Qt object's C++ side was already deleted."""
    for obj in objects:
        if obj is None:
            continue
        try:
            if not shiboken6.isValid(obj):
                return False
        except Exception:
            return False
    return True

from src.telemetry_file_validation import (

    TelemetryFileValidationResult,

    TelemetryValidationRequest,

    ValidationState,

    inspect_gpx_structure,

    log_validation,

    normalize_utc,

    sample_time_range,

    validate_telemetry_range,

)

from src.video_helpers import (

    clear_capture_cache,

    extract_frame,

    ffprobe_stream_info,

    find_executable,

    parse_fps,

)

from src.telemetry_compass_hybrid import hybrid_enabled, is_compass_active
from src.local_time import resolve_display_timezone
from src.gui.qt.i18n import tr, tr_text





def _canonical_project_video_paths(paths: list[str | Path]) -> list[Path]:

    """Filter and return canonical project video paths preserving explicit order."""

    out: list[Path] = []

    for p in paths:

        path = Path(p)

        if path.name.lower() in ("output_h265.mp4", "output.mp4"):

            continue

        out.append(path)

    return out





def _parallel_load() -> bool:
    """False with ``SPORTCAMHUD_SEQUENTIAL_LOAD=1``: the former one-after-another
    project load (diagnostic A/B switch for load-time measurements)."""
    return os.environ.get("SPORTCAMHUD_SEQUENTIAL_LOAD", "").strip() != "1"


class _DeferredResult:
    """Sequential stand-in for a background result: computed where it is consumed."""

    def __init__(self, fn: Any) -> None:
        self._fn = fn

    def result(self) -> Any:
        return self._fn()


def _background_result(fn: Any, name: str) -> Any:
    """Run ``fn`` on its own thread; ``.result()`` returns its value or re-raises.

    Project loading starts the steps that do not depend on each other (FIT
    parse, ffprobe reads) this way and joins each one where its result is used.
    """
    from concurrent.futures import Future

    if not _parallel_load():
        return _DeferredResult(fn)

    future: Future = Future()

    def run() -> None:
        try:
            future.set_result(fn())
        except BaseException as exc:  # delivered to the consumer
            future.set_exception(exc)

    threading.Thread(target=run, name=name, daemon=True).start()
    return future


def _lean_indicator_params(layout: Any) -> list:
    """(key, axis, smoothing_s) of every enabled gyro Lean indicator of the layout."""
    inds = (layout or {}).get("indicators", {}) if isinstance(layout, dict) else {}
    result = []
    for key, cfg in inds.items():
        if not (isinstance(cfg, dict) and cfg.get("enabled", True)
                and (cfg.get("form") == "lean" or key == "lean_indicator")
                and str(cfg.get("source", "gyro")).strip().lower() != "grade"):
            continue
        axis = str(cfg.get("axis", "x")).strip().lower()
        result.append((key, axis if axis in ("x", "y", "z") else "x",
                       float(cfg.get("lean_smoothing_s", 0.0) or 0.0)))
    return result


def _discard_hud_model_prewarm() -> None:
    """Release a HUD model process started for a load that no longer needs it."""
    try:
        from src.prepared_hud_process import discard_warm
        discard_warm()
    except Exception:
        pass


def _same_video_paths(a: list, b: list) -> bool:

    """Same video set (order matters), compared as normalized absolute paths."""

    norm = lambda paths: [os.path.normcase(os.path.abspath(str(p))) for p in paths or []]

    return bool(a) and norm(a) == norm(b)





def _map_provider_from_layout(layout: dict) -> str:



    """Return the saved map provider used for the initial preload job."""

    return str(

        (layout or {}).get("indicators", {})

        .get("track_map", {})

        .get("map_style", "light_all")

        or "light_all"

    )





# HUD_PREPARING never waits forever for one indicator (see hud_preparation).

_HUD_MAP_WAIT_S = 20.0

_HUD_FRAME_WAIT_S = 30.0





def _working_layout_copy(layout: Any) -> dict | None:

    """Detached copy of the in-memory session layout for the next project.



    Runtime-only keys of the previous material (availability snapshot, IN/OUT

    regions, presentation window) are dropped, exactly like a disk reload.

    """

    if not isinstance(layout, dict) or not isinstance(layout.get("indicators"), dict):

        return None

    import copy

    working = copy.deepcopy(layout)

    working.pop("_indicator_availability", None)

    working.pop("cut_regions", None)

    for ind in working["indicators"].values():

        if isinstance(ind, dict):

            ind.pop("_presentation_video_start", None)

            ind.pop("_presentation_video_end", None)

    return normalize_indicator_decimal_defaults(working)





def _profile_load_stage(

    stage: str,

    started: float,

    input_path: Path | None = None,

    records: int | None = None,

) -> None:

    """Emit one compact, ASCII-safe loading profile line per major stage."""

    try:

        elapsed_ms = (_time.perf_counter() - started) * 1000.0

        thread = threading.current_thread()

        size = input_path.stat().st_size if input_path and input_path.exists() else None

        from src.project_load_log import infer_category, is_load_logging_active, record_span

        if is_load_logging_active():

            meta = {}

            if input_path is not None:

                meta["file"] = input_path.name

            if size is not None:

                meta["input_bytes"] = size

            if records is not None:

                meta["records"] = records

            record_span(infer_category(stage), f"LoadProfile.{stage}", elapsed_ms, meta=meta)

        fields = [

            f"stage={stage}",

            f"elapsed_ms={elapsed_ms:.2f}",

            f"thread={thread.name}/{thread.ident}",

        ]

        if size is not None:

            fields.append(f"input_bytes={size}")

        if records is not None:

            fields.append(f"records={records}")

        print("[LoadProfile] " + " ".join(fields), flush=True)

    except Exception:

        pass





def _profile_json_stage(stage: str, elapsed: float, path: Path) -> None:

    """Adapter for ``load_json_with_fallback`` read/parse callbacks."""

    try:

        size = path.stat().st_size if path.exists() else None

        from src.project_load_log import is_load_logging_active, record_span

        if is_load_logging_active():

            record_span(

                "Cache", f"LoadProfile.{stage}", elapsed * 1000.0,

                meta={"file": path.name, "input_bytes": size},

            )

        suffix = f" input_bytes={size}" if size is not None else ""

        thread = threading.current_thread()

        print(

            f"[LoadProfile] stage={stage} elapsed_ms={elapsed * 1000.0:.2f} "

            f"thread={thread.name}/{thread.ident}{suffix}",

            flush=True,

        )

    except Exception:

        pass





def _profile_gpmf_substage(

    stage: str, elapsed: float, input_count: int, output_count: int,

) -> None:

    try:

        from src.project_load_log import infer_category, is_load_logging_active, record_span

        if is_load_logging_active():

            record_span(

                infer_category(stage), f"LoadProfile.GPMF.{stage}", elapsed * 1000.0,

                meta={"in": input_count, "out": output_count},

            )

        thread = threading.current_thread()

        print(

            f"[LoadProfile:GPMF] stage={stage} elapsed_ms={elapsed * 1000.0:.2f} "

            f"input_count={input_count} output_count={output_count} "

            f"thread={thread.name}/{thread.ident}",

            flush=True,

        )

    except Exception:

        pass



try:

    from src.telemetry_gpmf_new import gpmf_to_exiftool_json

    _GPMF_AVAILABLE = True

except ImportError:

    _GPMF_AVAILABLE = False



try:

    from telemetry_gpx import find_gpx_for_video, parse_gpx as _parse_gpx, process_gpx

    _GPX_AVAILABLE = True

except ImportError:

    _GPX_AVAILABLE = False

    _parse_gpx = None



try:

    from telemetry_fit import find_fit_for_video, parse_fit as _parse_fit, process_fit

    _FIT_AVAILABLE = True

except ImportError:

    _FIT_AVAILABLE = False

    _parse_fit = None



try:

    from PySide6.QtMultimedia import QMediaPlayer

    _QT_MULTIMEDIA_AVAILABLE = True

except ImportError:

    _QT_MULTIMEDIA_AVAILABLE = False





GPMF_CACHE_VERSION = 5



_PROCESSED_TELEMETRY_FIELDS = (

    "speed_samples", "alt_samples", "track_samples", "gps_track",

    "accelerometer_samples", "gyroscope_samples", "iso_samples",

    "exposure_samples", "temperature_samples",

)





def _processed_cache_has_payload(processed: dict | None) -> bool:

    """Return true when any useful telemetry stream is present in the cache."""

    return bool(

        processed

        and any(bool(processed.get(field)) for field in _PROCESSED_TELEMETRY_FIELDS)

    )





def _print_gpmf_load_diagnostic(

    source_path: Path,

    *,

    cache_hit: bool,

    native_module_available: bool,

    native_parse_ok: bool,

    channel_data: dict | None,

    native_channels: tuple[str, ...] = (),

    python_fallback_channels: tuple[str, ...] = (),

    native_result_accepted: bool = False,

    fallback_reason: str = "",

    parse_ms: float = 0.0,

    cache_load_ms: float = 0.0,

) -> None:

    """Emit one compact diagnostic block per telemetry source load."""

    data = channel_data or {}

    print(

        "[GPMF LOAD]\n"

        f"SOURCE={source_path}\n"

        f"CACHE_HIT={bool(cache_hit)}\n"

        f"NATIVE_MODULE_AVAILABLE={bool(native_module_available)}\n"

        f"NATIVE_PARSE_OK={bool(native_parse_ok)}\n"

        f"GPS_SAMPLES={len(data.get('gps_track') or [])}\n"

        f"ACC_SAMPLES={len(data.get('accelerometer_samples') or [])}\n"

        f"GYRO_SAMPLES={len(data.get('gyroscope_samples') or [])}\n"

        f"ISO_SAMPLES={len(data.get('iso_samples') or [])}\n"

        f"TEMP_SAMPLES={len(data.get('temperature_samples') or [])}\n"

        f"NATIVE_CHANNELS_USED={','.join(native_channels) or '-'}\n"

        f"PYTHON_FALLBACK_CHANNELS={','.join(python_fallback_channels) or '-'}\n"

        f"NATIVE_RESULT_ACCEPTED={bool(native_result_accepted)}\n"

        f"FALLBACK_REASON={fallback_reason or '-'}\n"

        f"PARSE_MS={parse_ms:.2f}\n"

        f"CACHE_LOAD_MS={cache_load_ms:.2f}",

        flush=True,

    )





def _gpmf_cache_metadata_path(cache_path: Path) -> Path:

    """Return the sidecar path kept separate from telemetry JSON consumers."""

    return cache_path.with_name(f"{cache_path.stem}.meta.json")





def _atomic_write_json(path: Path, value: object) -> None:

    """Write JSON and replace the destination atomically."""

    path.parent.mkdir(parents=True, exist_ok=True)

    temp_path: Path | None = None

    try:

        with tempfile.NamedTemporaryFile(

            mode="w", encoding="utf-8", dir=path.parent,

            prefix=f".{path.name}.", suffix=".tmp", delete=False,

        ) as handle:

            temp_path = Path(handle.name)

            json.dump(value, handle, indent=2, ensure_ascii=False)

            handle.flush()

            os.fsync(handle.fileno())

        os.replace(temp_path, path)

    finally:

        if temp_path is not None and temp_path.exists():

            temp_path.unlink()





def _write_gpmf_cache(

    cache_path: Path,

    source_path: Path,

    data: object,

    generator: str,

) -> Path:

    """Atomically write telemetry JSON and its source/version contract to central AppData cache."""

    from src.telemetry_cache_manager import (

        get_gpmf_json_path,

        get_gpmf_metadata_path,

        update_source_metadata,

        log_cache_event,

    )

    target_cache_path = get_gpmf_json_path(source_path)

    target_meta_path = get_gpmf_metadata_path(source_path)

    source_stat = source_path.stat()

    metadata = {

        "_telem_cache": {

            "version": GPMF_CACHE_VERSION,

            "source_file": str(source_path),

            "source_size": source_stat.st_size,

            "source_mtime_ns": source_stat.st_mtime_ns,

            "generator": generator.lower(),

        }

    }

    _atomic_write_json(target_cache_path, data)

    _atomic_write_json(target_meta_path, metadata)

    try:

        update_source_metadata(source_path, "gpmf_json", target_cache_path.stat().st_size)

    except Exception:

        pass

    log_cache_event(source_path, "STORED", target_cache_path, extra="gpmf_json")

    return target_cache_path





def _load_valid_gpmf_cache(

    source_path: Path,

    cache_path: Path | None = None,

) -> tuple[object | None, str | None]:

    """Load cache only when its version and source fingerprint are proven.



    Checks central AppData cache first, with read-only fallback/migration from legacy sidecar.

    """

    from src.telemetry_cache_manager import (

        get_gpmf_json_path,

        get_gpmf_metadata_path,

        get_legacy_gpmf_json_path,

        get_legacy_gpmf_meta_paths,

        log_cache_event,

        update_source_metadata,

    )



    try:

        source_stat = source_path.stat()

    except OSError:

        return None, "source_missing"



    def _verify_and_load(c_path: Path, m_path: Path) -> tuple[object | None, str | None]:

        if not c_path.exists():

            return None, "cache_missing"

        if not m_path.exists():

            return None, "legacy_cache_no_version"

        try:

            metadata = load_json_with_fallback(m_path, profile_cb=_profile_json_stage)

        except Exception:

            return None, "invalid_metadata"

        contract = metadata.get("_telem_cache") if isinstance(metadata, dict) else None

        required = ("version", "source_size", "source_mtime_ns", "generator")

        if not isinstance(contract, dict) or any(key not in contract for key in required):

            return None, "missing_metadata"

        if contract["version"] != GPMF_CACHE_VERSION:

            return None, "cache_version_mismatch"

        if contract["source_size"] != source_stat.st_size:

            return None, "source_size_changed"

        if contract["source_mtime_ns"] != source_stat.st_mtime_ns:

            return None, "source_mtime_changed"

        try:

            data = load_json_with_fallback(c_path, profile_cb=_profile_json_stage)

        except Exception:

            return None, "invalid_json"

        if not data:

            return None, "invalid_payload"

        return data, None



    # 1. Central AppData cache

    appdata_cache = get_gpmf_json_path(source_path)

    appdata_meta = get_gpmf_metadata_path(source_path)

    data, reason = _verify_and_load(appdata_cache, appdata_meta)

    if data is not None:

        log_cache_event(source_path, "HIT", appdata_cache, extra="gpmf_json")

        return data, None



    return None, reason or "cache_missing"





_LEAN_UNAVAILABLE_REPORTED: set = set()





def _report_lean_unavailable(telemetry: Any, key: str) -> None:

    """One explicit log line per indicator while its IMU data stays unavailable."""

    generation = getattr(getattr(telemetry, "_lean_roll_cache", None), "generation", 0)

    marker = (id(telemetry), key, generation)

    if marker not in _LEAN_UNAVAILABLE_REPORTED:

        _LEAN_UNAVAILABLE_REPORTED.add(marker)

        print(f"[LEAN UNAVAILABLE] key={key}: brak użytecznej osi IMU w materiale — "

              f"wskaźnik pominięty, pozostałe wskaźniki bez zmian", flush=True)





class ProjectMixin:

    def _probe_candidate_video_state(

        self,

        video_path: str | Path,

        ffprobe_exe: str,

        *,

        default_fps: float = 30.0,

    ) -> dict[str, Any]:

        """Probe the complete video metadata contract before project commit."""

        from src.telemetry_extract import get_container_rotation



        info = ffprobe_stream_info(ffprobe_exe, Path(video_path))

        streams = info.get("streams", [])

        stream = next((s for s in streams if s.get("codec_type", "video") == "video"), {})

        if not stream or int(stream.get("width", 0)) <= 0 or int(stream.get("height", 0)) <= 0:

            raise ValueError(tr('Nie udało się odczytać prawidłowego strumienia wideo: {0}', f'{video_path}'))

        width = int(stream.get("width", 1920) or 1920)

        height = int(stream.get("height", 1080) or 1080)

        fps = parse_fps(

            stream.get("avg_frame_rate") or stream.get("r_frame_rate")

        ) if stream else default_fps

        rotation = get_container_rotation(ffprobe_exe, Path(video_path))

        return {

            "path": Path(video_path),

            "width": width,

            "height": height,

            "fps": fps,

            "rotation": rotation,

            "video_info": {

                "width": width,

                "height": height,

                "fps": fps,

                "rotation": rotation,

            },

        }



    def _project_video_time_range(

        self,

        video_paths: list[str | Path] | None = None,

        *,

        ffmpeg_exe: str | None = None,

        ffprobe_exe: str | None = None,

    ) -> tuple[object | None, object | None]:

        """Return the absolute UTC range for the current or candidate video set.



        An explicit ``video_paths`` value is a candidate transaction.  It must

        never fall back to the already committed timeline, otherwise selecting

        a new MP4 while an old project is open validates FIT/GPX against the

        old video's timestamps.

        """

        if video_paths is not None:

            paths = [Path(path) for path in video_paths]

            if not paths:

                return None, None

            try:

                from src.multifile import probe_clip_time_interval

                intervals = [

                    probe_clip_time_interval(

                        path,

                        ffmpeg_exe=ffmpeg_exe or "ffmpeg",

                        ffprobe_exe=ffprobe_exe or "ffprobe",

                    )

                    for path in paths

                ]

                known = [

                    (normalize_utc(item[0]), normalize_utc(item[1]))

                    for item in intervals

                    if item[0] is not None and item[1] is not None

                ]

                if known:

                    result = min(item[0] for item in known), max(item[1] for item in known)

                    print(

                        "[TELEMETRY VALIDATION] "

                        f"VALIDATION_VIDEO_TIME_OBJECT=candidate_video_probe "

                        f"VALIDATION_VIDEO_TIME_SOURCE=gpmf_candidate_paths "

                        f"paths={len(paths)} range={result[0]}..{result[1]}",

                        flush=True,

                    )

                    return result

            except Exception as exc:

                print(f"[TELEMETRY VALIDATION] candidate video probe failed: {exc}", flush=True)

            print(

                "[TELEMETRY VALIDATION] VALIDATION_VIDEO_TIME_OBJECT=candidate_video_probe "

                "VALIDATION_VIDEO_TIME_SOURCE=unavailable",

                flush=True,

            )

            return None, None



        """Return the absolute UTC range for the complete current video set."""

        timeline = getattr(self, "video_timeline", None)

        clips = list(getattr(timeline, "clips", []) or []) if timeline else []

        starts = [normalize_utc(getattr(clip, "absolute_start_dt", None)) for clip in clips]

        ends = [normalize_utc(getattr(clip, "absolute_end_dt", None)) for clip in clips]

        starts = [value for value in starts if value is not None]

        ends = [value for value in ends if value is not None]

        if starts and ends:

            return min(starts), max(ends)

        paths = list(getattr(self, "video_paths", []) or [])

        if paths:

            try:

                from src.multifile import probe_clip_time_interval

                intervals = [probe_clip_time_interval(path) for path in paths]

                known = [

                    (normalize_utc(item[0]), normalize_utc(item[1]))

                    for item in intervals

                    if item[0] is not None and item[1] is not None

                ]

                if known:

                    return min(item[0] for item in known), max(item[1] for item in known)

            except Exception as exc:

                print(f"[TELEMETRY VALIDATION] video range probe failed: {exc}", flush=True)

        start = normalize_utc(getattr(getattr(self, "telemetry", None), "start_dt_utc", None))

        duration = getattr(self, "video_duration_s", None)

        if start is not None and duration is not None:

            from datetime import timedelta

            return start, start + timedelta(seconds=float(duration))

        return None, None



    def _request_telemetry_validation(self, result: TelemetryFileValidationResult) -> bool:

        """Synchronously ask the GUI thread for a mismatch/unknown decision."""

        self._last_external_telemetry_validation_result = result

        if result.state is ValidationState.VALID:

            self._last_telemetry_user_override = False

            log_validation(result, user_override=False)

            return True

        request = TelemetryValidationRequest(result)

        try:

            self.signals.sig_telemetry_validation_request.emit(request)

            if not request.completed.wait(timeout=120.0):

                print("[TELEMETRY VALIDATION] GUI decision timeout; rejecting candidate", flush=True)

                return False

        except Exception as exc:

            print(f"[TELEMETRY VALIDATION] GUI request failed: {exc}", flush=True)

            return False

        self._last_telemetry_user_override = bool(request.user_override)

        log_validation(result, user_override=request.user_override)

        return bool(request.accepted)



    def _validate_external_telemetry_candidate(

        self,

        file_type: str,

        file_path: str | Path,

        parsed: Any = None,

        video_time_range: tuple[object | None, object | None] | None = None,

    ) -> tuple[bool, Any]:

        """Parse/validate a candidate without mutating project telemetry state."""

        path = Path(file_path)

        if video_time_range is None:

            video_start, video_end = self._project_video_time_range()

        else:

            video_start, video_end = video_time_range

        kind = str(file_type).upper()

        parse_error = None

        point_count = 0

        telemetry_range = None



        if not path.is_file():

            parse_error = "missing_file"

        elif kind == "FIT":

            try:

                if parsed is None:

                    from telemetry_fit import parse_fit

                    parsed = parse_fit(path)

                point_count = len(parsed or [])

                telemetry_range = sample_time_range(

                    (record.get("timestamp"),) for record in (parsed or [])

                    if record.get("timestamp") is not None

                )

                if not parsed:

                    parse_error = "empty_or_corrupt_fit"

            except Exception as exc:

                import traceback

                traceback.print_exc()

                parse_error = str(exc)

                parsed = None

        elif kind == "GPX":

            point_count, timed_count, telemetry_range, structure_error = inspect_gpx_structure(path)

            if structure_error:

                parse_error = structure_error

            elif parsed is None and timed_count > 0:

                try:

                    from telemetry_gpx import parse_gpx

                    parsed = parse_gpx(path)

                except Exception as exc:

                    import traceback

                    traceback.print_exc()

                    parse_error = str(exc)

                    parsed = None

            if timed_count > 0 and not parsed and not parse_error:

                parse_error = "empty_or_corrupt_gpx"

        else:

            parse_error = "unsupported_file_type"



        result = validate_telemetry_range(

            file_type=kind,

            file_path=path,

            video_start=video_start,

            video_end=video_end,

            telemetry_start=telemetry_range[0] if telemetry_range else None,

            telemetry_end=telemetry_range[1] if telemetry_range else None,

            point_count=point_count,

            parse_error=parse_error,

        )

        self._last_external_telemetry_validation_result = result

        accepted = self._request_telemetry_validation(result)

        return accepted, parsed



    # ── HUD_PREPARING (src/gui/hud_preparation.py) ─────────────────────────

    def _on_map_credentials_changed(self) -> None:

        """Handle credential change/update: reset map prep state, reschedule if map enabled."""

        from src.project_preparation import ProjectMapPreparation

        mgr = ProjectMapPreparation.instance()

        mgr.cancel()

        if hasattr(self, "_project_map_pending_signature"):

            self._project_map_pending_signature = None

        if hasattr(self, "layout") and isinstance(self.layout, dict):

            self.layout.get("_indicator_availability", {}).pop("track_map", None)

        if self._project_map_enabled():

            self._schedule_project_map_preparation(reason="credentials_changed")

        self._render_preview()

    def _on_map_online_tiles_changed(self, allowed: bool) -> None:
        """Apply user online/offline map preference change without touching saved keys or cache."""
        from src.moving_map import set_map_network_allowed
        from src.project_preparation import ProjectMapPreparation

        set_map_network_allowed(bool(allowed))
        mgr = ProjectMapPreparation.instance()
        mgr.cancel()
        if hasattr(self, "_project_map_pending_signature"):
            self._project_map_pending_signature = None
        if not allowed:
            try:
                from src.gui.map_viewport_prefetch import preview_viewport_prefetch
                preview_viewport_prefetch.cancel()
            except Exception:
                pass
        if self._project_map_enabled():
            self._schedule_project_map_preparation(reason="online_tiles_changed")
        self._render_preview()



    def _hud_prep_begin(self, generation: int, stages: tuple = ()) -> Any:

        from src.gui.hud_preparation import HudPreparation

        old = getattr(self, "_hud_prep", None)

        if old is not None:

            old.close()

        prep = HudPreparation(generation, self._hud_prep_emit)

        self._hud_prep = prep

        for key in stages:

            prep.add(key)

        return prep



    def _hud_prep_emit(self, snapshot: dict) -> None:
        """Forward a HUD preparation snapshot; drive the Loading screen from it.

        The preparation is part of project loading: while it runs the Loading
        screen stays up (progress 95..99 from the real stage count) and the
        project becomes "ready" only when the preparation settled.
        """
        self.signals.sig_hud_preparation.emit(snapshot)
        generation = int(snapshot.get("generation", 0))
        if generation != getattr(self, "_project_load_generation", 0):
            return
        if not getattr(self, "_hud_load_pending", False):
            return
        if snapshot.get("cancelled"):
            return
        if snapshot.get("active"):
            stages = snapshot.get("stages") or []
            total = max(1, len(stages))
            done = sum(1 for s in stages if s.get("state") in ("done", "error"))
            label = snapshot.get("stage_label") or "Przygotowywanie HUD"
            self.signals.sig_progress.emit(min(99, 95 + int(4 * done / total)), f"{label}...")
        else:
            self._hud_load_finalize(generation)

    def _maybe_finalize_project_load_log(self, generation: int) -> None:
        """Finalize active project-load log once READY milestones are complete."""
        from src.project_load_log import finalize_project_load_session, get_active_load_log
        sess = get_active_load_log()
        if sess is None or sess.generation != int(generation):
            return
        has_export = "export_ready" in sess.milestones
        has_ui = "ui_interactive" in sess.milestones or not getattr(self, "_hud_load_pending", False)
        if has_export and has_ui:
            finalize_project_load_session(generation, status="READY")
        elif has_export or has_ui:
            sess.write_snapshot(status="PREPARING")

    _interactive_ui_ready_mode = True

    def _active_preview_hud_provider(self) -> Any:
        """Return the active HUD provider for interactive preview (prepared preferred, else live)."""
        if getattr(self, "_project_loading", False) or not getattr(self, "project_ready", False):
            return None
        prep = getattr(self, "_prepared_hud_provider", None)
        if prep is not None and not (hasattr(prep, "is_closed") and prep.is_closed()):
            return prep
        live = getattr(self, "_live_preview_provider", None)
        if (
            live is not None
            and not live.is_closed()
            and getattr(live, "load_generation", None) == getattr(self, "_project_load_generation", 0)
        ):
            return live
        return None

    def _close_live_preview_provider(self) -> None:
        live = getattr(self, "_live_preview_provider", None)
        self._live_preview_provider = None
        if live is not None:
            try:
                live.close()
            except Exception:
                pass

    def _hud_load_finalize(self, generation: int) -> None:
        """HUD ready: publish the single 'ready' state (Loading screen ends, preview shows)."""
        with self._hud_finalize_lock:
            if generation != getattr(self, "_project_load_generation", 0):
                return
            if not getattr(self, "_hud_load_pending", False):
                return
            self._hud_load_pending = False
        from src import hud_profile
        from src.project_load_log import record_milestone
        hud_profile.mark("load.hud_ready", generation=generation)
        has_prepared = getattr(self, "_prepared_hud_provider", None) is not None
        if has_prepared:
            record_milestone("hud_prep_done", detail="HUD data + first composed frame ready", generation=generation)
            record_milestone("ui_interactive", detail="HUD load finalize -> project ready", generation=generation)
        else:
            record_milestone("ui_interactive", detail="Interactive UI ready (LivePreviewFrameProvider)", generation=generation)
        self._publish_project_load_state("ready", generation)
        self.signals.sig_progress.emit(100, "Gotowe")
        # In interactive UI mode, prewarm the HUD worker process right after UI
        # unlocks so it does not compete with ffprobe/FIT/MPV before UI READY.
        if (
            getattr(self, "_interactive_ui_ready_mode", False)
            and not has_prepared
            and _parallel_load()
        ):
            threading.Thread(target=self._prewarm_hud_model, name="HudModelPrewarm", daemon=True).start()
        # Export readiness is evaluated again now that the project is open.
        ProjectMixin._notify_readiness_changed(self)
        ProjectMixin._maybe_finalize_project_load_log(self, generation)

    _hud_finalize_lock = threading.Lock()

    def _hud_prep_current(self) -> Any:

        # HudPreparation overlay is strictly for the project loading sequence.

        # Once the project is ready, runtime indicator edits or background export

        # preparations must never show the modal "Przygotowywanie wskaźników..." overlay.

        if (getattr(self, "project_ready", False) and not getattr(self, "_project_loading", False)
                and not getattr(self, "_hud_load_pending", False)):
            return None

        prep = getattr(self, "_hud_prep", None)

        if prep is None or prep.generation != getattr(self, "_project_load_generation", 0):

            return None

        return prep



    def _hud_prep_close(self) -> None:

        prep = getattr(self, "_hud_prep", None)

        if prep is not None:

            prep.close()

            self._hud_prep = None

        vp = getattr(self, "video_preview_widget", None)

        if vp is not None and hasattr(vp, "set_preparing_state"):

            vp.set_preparing_state({"active": False})



    def _hud_prep_layout_stages(self, prep: Any, *, compass_pending: bool) -> None:

        """Stages that depend on the active layout (known after its selection)."""

        layout = getattr(self, "layout", None)

        inds = layout.get("indicators", {}) if isinstance(layout, dict) else {}

        if compass_pending:

            prep.add("compass")

        has_charts = any(isinstance(c, dict) and c.get("enabled", True) and c.get("form") == "chart"

                         for c in inds.values())

        if has_charts:

            from src.gui.hud_preparation import STAGE_LABELS

            prep.add("hud_frame", STAGE_LABELS["hud_frame_charts"])



    def _hud_prep_finish_compass(self, prep: Any, result: Any) -> None:

        diag = getattr(result, "diagnostics", None) or {}

        if diag.get("status") == "ok":

            prep.finish("compass")

            return

        reasons = [str(diag["reason"])] if diag.get("reason") else []

        reasons += [str(c.get("reason")) for c in diag.get("clips") or []

                    if isinstance(c, dict) and c.get("reason") and str(c.get("reason")) not in reasons]

        prep.finish("compass", error="; ".join(reasons) or "Brak wiarygodnych danych kierunku")



    def _hud_prep_watch_map(self, prep: Any) -> None:

        """Map stage of HUD_PREPARING while the project map preparation runs."""

        from src.project_preparation import ProjectMapPreparation

        if getattr(self, "_interactive_ui_ready_mode", False):
            # The editor opens with telemetry and preview; tiles still download
            # behind it and only the export waits for them (export_readiness_state).
            return

        if not self._project_map_enabled():

            return

        mgr = ProjectMapPreparation.instance()

        state = mgr.snapshot()

        if state["state"] == "ready" and self._project_map_signature() == mgr.signature:

            return

        if state["state"] == "error" and self._project_map_signature() == mgr.signature:

            prep.finish("map", error=state.get("error") or tr("Błąd przygotowania mapy"))

            return

        prep.start("map")

        if state["state"] == "preparing" and state["required"]:

            prep.progress("map", state["prepared"], state["required"])



    # ── Prepare-on-load: project map (src/project_preparation.py) ─────────

    def _project_map_enabled(self) -> bool:

        layout = getattr(self, "layout", None)

        inds = layout.get("indicators", {}) if isinstance(layout, dict) else {}

        configured = any(isinstance(c, dict) and c.get("form") == "map" and c.get("enabled", True)

                         for c in inds.values())

        # No position track means no map to prepare. Waiting for the cancelled

        # (idle) tile job would block READY forever on IMU-only DJI clips.

        if not configured:

            return False

        track = self._project_map_gps_track()

        return track is not None and len(track) >= 2



    def _current_source_key(self) -> tuple:

        from src.project_preparation import source_key

        return source_key(getattr(self, "video_paths", None) or [],

                          getattr(self, "fit_path", None), getattr(self, "gpx_path", None))



    def _project_map_gps_track(self) -> Any:

        layout = getattr(self, "layout", None) or {}

        source = layout.get("indicators", {}).get("track_map", {}).get("gps_source", "auto")

        telemetry = getattr(self, "telemetry", None)

        if telemetry is None:

            return None

        if hasattr(telemetry, "resolve_gps_track"):

            return telemetry.resolve_gps_track(source)[0]

        if hasattr(telemetry, "get_gps_track_for_source"):

            return telemetry.get_gps_track_for_source(source)

        return getattr(telemetry, "gps_track", None)



    def _project_map_export_target(self) -> tuple:

        """Backend, output width, and HUD canvas width currently selected for the export."""

        encoder, resolution = "auto", "source"

        hud_opt = "Auto"

        try:

            rt = (

                getattr(self, "render_tab", None)

                or getattr(getattr(self, "ui", None), "_render_tab", None)

                or getattr(getattr(self, "ui", None), "render_tab", None)

            )

            if rt is not None:

                encoder = rt.cmb_encoder.currentText() or "auto"

                resolution = rt.cmb_resolution.currentText() or "source"

                if hasattr(rt, "cmb_hud_resolution"):

                    hud_opt = rt.cmb_hud_resolution.currentText() or "Auto"

        except Exception:

            pass

        src_w = int(getattr(getattr(self, "video_metadata", None), "width", 0) or 3840)

        src_h = int(getattr(getattr(self, "video_metadata", None), "height", 0) or 2160)

        try:

            from src.ffmpeg.command_builder import RESOLUTION_MAP

            target_res = RESOLUTION_MAP.get(resolution)

            if target_res:

                out_w, out_h = int(target_res[0]), int(target_res[1])

            else:

                out_w, out_h = src_w, src_h

        except Exception:

            out_w, out_h = src_w, src_h

        from src.project_preparation import normalize_backend

        backend = normalize_backend(encoder)

        if backend == "auto":

            cached = getattr(self, "_project_map_auto_backend", None)

            if cached is None:

                try:

                    from src.ffmpeg.backend_capabilities import query_backend_capabilities, resolve_auto_backend

                    cached = normalize_backend(resolve_auto_backend(query_backend_capabilities()))

                except Exception:

                    cached = "cpu"

                self._project_map_auto_backend = cached

            backend = cached

        if backend == "nvidia" and rt is not None:

            try:

                if hasattr(rt, "cmb_nvidia_backend") and rt.cmb_nvidia_backend.currentData() in ("native_d3d11", "NVIDIA Native D3D11"):

                    backend = "nvidia_native"

            except Exception:

                pass

        from src.ffmpeg.streaming import resolve_effective_hud_dimensions

        hud_w, _, _, _ = resolve_effective_hud_dimensions(

            encoder=backend,

            render_w=out_w,

            render_h=out_h,

            user_option=hud_opt,

        )

        return backend, out_w, hud_w



    def _project_map_window(self) -> Any:

        from src.project_preparation import media_window

        return media_window(getattr(self, "video_timeline", None),

                            getattr(getattr(self, "telemetry", None), "start_dt_utc", None),

                            getattr(self, "video_duration_s", None))



    def _project_map_consumers(self) -> list:

        from src.project_preparation import map_consumers

        backend, out_w, hud_w = self._project_map_export_target()

        return map_consumers(getattr(self, "_preview_target_w", None), backend, out_w, hud_w=hud_w)



    def _project_map_signature(self) -> Any:

        from src.project_preparation import map_signature

        return map_signature(self.layout, self._project_map_gps_track(),

                             self._project_map_consumers(), self._project_map_window())



    def _schedule_project_map_preparation(self, reason: str = "") -> None:

        """(Re)prepare exactly the tiles Preview and the selected export draw."""

        import copy

        from src.project_preparation import ProjectMapPreparation, contract as _prep_contract, map_requirements, map_signature

        render_worker = getattr(self, "render_worker_thread", None)
        if (
            _prep_contract.export_active
            or bool(getattr(self, "_rendering", False))
            or (render_worker is not None and render_worker.is_alive())
        ):
            return

        mgr = ProjectMapPreparation.instance()

        gps_track = self._project_map_gps_track()

        if not self._project_map_enabled() or not gps_track or len(gps_track) < 2:

            mgr.cancel()

            prep = self._hud_prep_current()

            if prep is not None and prep.state_of("map") in ("pending", "active"):

                prep.finish("map")

            return

        from src.export_paths import load_map_online_tiles_choice
        from src.gui.qt.map_consent import (
            ensure_map_network_consent_for_layout,
            layout_needs_online_map_connection,
        )
        if load_map_online_tiles_choice() is None and layout_needs_online_map_connection(self.layout, gps_track):
            app = None
            try:
                from PySide6.QtCore import QThread
                from PySide6.QtWidgets import QApplication
                app = QApplication.instance()
                on_gui = app is not None and QThread.currentThread() == app.thread()
            except Exception:
                on_gui = False
            if on_gui:
                ensure_map_network_consent_for_layout(None, self.layout, gps_track)
            else:
                from src.moving_map import set_map_network_allowed
                set_map_network_allowed(False)
                self.signals.sig_map_consent_requested.emit(reason or "map_prepare")

        consumers = self._project_map_consumers()

        window = self._project_map_window()

        layout = copy.deepcopy(self.layout)

        signature = map_signature(layout, gps_track, consumers, window)

        if signature == mgr.signature and mgr.state in ("preparing", "ready"):

            return

        if signature == getattr(self, "_project_map_pending_signature", None):

            return  # requirements for this signature are being computed

        self._project_map_pending_signature = signature

        token = getattr(self, "_project_map_token", 0) + 1

        self._project_map_token = token

        prep = self._hud_prep_current()

        if prep is not None and not getattr(self, "_interactive_ui_ready_mode", False):

            prep.start("map")

        print(f"[PROJECT MAP PREPARE] request reason={reason} "

              f"consumers={[c.label + ':' + str(c.canvas_w) for c in consumers]}", flush=True)



        def progress(done: int, total: int) -> None:

            self.signals.sig_map_progress.emit(done, total)

            self.signals.sig_map_status.emit(f"Mapa: przygotowywanie {done}/{total}")



        def finished(ok: bool, message: str) -> None:

            if ok and message:

                # READY with unavailable tiles: the route and prepared tiles

                # stay; tell the user what is missing (P10.53B).

                self.signals.sig_map_status.emit(f"{MAP_STATUS_PARTIAL_PREFIX}{message}")

            else:

                self.signals.sig_map_status.emit("Mapa: gotowa" if ok else f"Mapa: {message}")

            if hasattr(self, "layout") and isinstance(self.layout, dict) and ok:

                # Only a successful (possibly partial) preparation publishes

                # availability.  A failure must not hide the map: that changed

                # the map signature and re-scheduled the preparation forever.

                self.layout.setdefault("_indicator_availability", {})["track_map"] = True

            self.signals.sig_map_ready.emit()

            self._notify_readiness_changed()



        def work() -> None:

            from src import hud_profile

            _hp = hud_profile.start("map.requirements", points=len(gps_track))

            try:

                reqs = map_requirements(layout, gps_track, consumers, window)

            except Exception as exc:

                hud_profile.stop(_hp, error=str(exc))

                finished(False, tr('nie można wyznaczyć kafelków: {0}', f'{exc}'))

                return

            hud_profile.stop(_hp, tiles=sum(len(r.tiles) for r in reqs))

            if token != getattr(self, "_project_map_token", 0):

                return  # superseded by a newer request

            _rw = getattr(self, "render_worker_thread", None)
            if (
                _prep_contract.export_active
                or bool(getattr(self, "_rendering", False))
                or (_rw is not None and _rw.is_alive())
            ):
                if getattr(self, "_project_map_pending_signature", None) == signature:
                    self._project_map_pending_signature = None
                return

            mgr.schedule(signature, reqs, on_progress=progress, on_done=finished)

            if getattr(self, "_project_map_pending_signature", None) == signature:

                self._project_map_pending_signature = None



        threading.Thread(target=work, name="ProjectMapRequirements", daemon=True).start()



    # ── Prepare-on-load: export HUD data (charts + per-frame telemetry) ───

    def _hud_source_token(self):

        tel = getattr(self, "telemetry", None)

        names = ("speed_samples", "track_samples", "alt_samples", "fit_data", "iso_samples", "exposure_samples",

                 "temperature_samples", "gpx_speed_samples", "gpx_track_samples", "gpx_alt_samples",

                 "gpx_power_samples", "gpx_atemp_samples", "gpx_hr_samples", "gpx_cad_samples",

                 "accelerometer_array", "gyroscope_array")

        return (getattr(self, "_project_load_generation", 0),

                str(getattr(self, "video_path", "")), str(getattr(self, "fit_path", "")),

                id(getattr(self, "video_timeline", None)), getattr(tel, "start_dt_utc", None),

                getattr(tel, "_compass_generation", None),

                tuple((name, id(getattr(tel, name, None))) for name in names))



    def _export_probe(self) -> Any:

        """fps / rotation of the loaded video exactly as an export reads them (cached)."""

        key = str(getattr(self, "video_path", "") or "")

        cached = getattr(self, "_export_probe_cache", None)

        if cached is not None and cached[0] == key:

            return cached[1]

        from src.video_helpers import ffprobe_stream_info, parse_fps, find_executable

        from src.telemetry_extract import get_container_rotation, get_rotation_from_metadata

        ffprobe_exe = getattr(self, "ffprobe_exe", None)

        if not ffprobe_exe:

            from src.runtime_paths import get_common_ffprobe_exe

            common = get_common_ffprobe_exe()

            ffprobe_exe = str(common) if common.exists() else find_executable("ffprobe")

        constants = self._export_project_constants(ffprobe_exe)  # shared with Start

        streams = ffprobe_stream_info(ffprobe_exe, self.video_path).get("streams", [])

        fps_text = (streams[0].get("r_frame_rate") or streams[0].get("avg_frame_rate")) if streams else None

        fps = parse_fps(fps_text) if streams else 30.0

        if constants["records"]:

            rotation = constants["rotation_from_metadata"]

        else:

            rotation = getattr(self.telemetry, "rotation_degrees", 0) or 0

        container = constants["container_rotation"]

        result = {"fps": fps, "rotation_degrees": container if container != 0 else rotation,

                  "container_rotation": container if container != 0 else 0, "ffprobe": ffprobe_exe}

        self._export_probe_cache = (key, result)

        return result



    def _intel_hud_ctx(self) -> Any:

        """The Intel exporter's HUD-data inputs for the current project and options.



        Mirrors render_mixin -> streaming -> export_intel_native_d3d11; a

        mismatch blocks export until the matching model is prepared.

        """

        import copy

        import math

        tel = self.telemetry

        probe = self._export_probe()

        fps = probe["fps"]

        layout = dict(copy.deepcopy(self.layout), cut_regions=list(getattr(self, "_cut_regions", []) or []))

        timeline = getattr(self, "video_timeline", None)

        duration_s = float(getattr(self, "video_duration_s", 0.0) or 0.0)

        if timeline is not None and getattr(timeline, "clip_count", 0) > 0:

            total_frames = max(1, sum(timeline.output_frame_counts(fps)))

            duration_s = total_frames / fps

        else:

            total_frames = max(1, math.ceil(duration_s * fps))

        effective_rotation = int(probe["container_rotation"] or probe["rotation_degrees"] or 0) % 360

        if effective_rotation == 0:

            from src.telemetry_extract import get_container_rotation

            effective_rotation = get_container_rotation(probe["ffprobe"], str(self.video_path))

        speed = getattr(tel, "speed_samples", None)

        track = getattr(tel, "track_samples", None)

        alt = getattr(tel, "alt_samples", None)

        from src.ffmpeg.intel_native_exporter import intel_native_exporter_overlay_size

        overlay_w, overlay_h = intel_native_exporter_overlay_size()

        return dict(

            layout=layout, video_timeline=timeline, start_dt_utc=tel.start_dt_utc, duration_s=duration_s,

            fit_data=getattr(tel, "fit_data", {}), speed_samples=speed,

            speed_3d_samples=getattr(tel, "speed_3d_samples", None),

            track_samples=track, track_3d_samples=getattr(tel, "track_3d_samples", None), alt_samples=alt,

            iso_samples=getattr(tel, "iso_samples", None), exposure_samples=getattr(tel, "exposure_samples", None),

            temperature_samples=getattr(tel, "temperature_samples", None),

            gpx_speed_samples=getattr(tel, "gpx_speed_samples", None),

            gpx_speed_3d_samples=getattr(tel, "gpx_speed_3d_samples", None),

            gpx_track_samples=getattr(tel, "gpx_track_samples", None),

            gpx_track_3d_samples=getattr(tel, "gpx_track_3d_samples", None),

            gpx_alt_samples=getattr(tel, "gpx_alt_samples", None),

            gpx_power_samples=getattr(tel, "gpx_power_samples", None),

            gpx_atemp_samples=getattr(tel, "gpx_atemp_samples", None),

            gpx_hr_samples=getattr(tel, "gpx_hr_samples", None),

            gpx_cad_samples=getattr(tel, "gpx_cad_samples", None),

            gps_track=self._project_map_gps_track(), overlay_w=overlay_w, overlay_h=overlay_h,

            font_path=self.font_path, field_samples=self._export_field_samples(layout, speed, track, alt),

            max_distance_m=track[-1][1] if track else 0, tz_offset_hours=resolve_display_timezone(layout), target_fps=fps,

            total_frames=total_frames, effective_rotation=effective_rotation,

            hud_rotate_180=(effective_rotation == 180),

            prepare_native_states=self._backend_needs_native_states())



    def _backend_needs_native_states(self) -> bool:

        from src.prepared_native_hud import backend_requires_native_states

        try:

            backend, _, _ = self._project_map_export_target()

        except Exception:

            backend = ""

        return backend_requires_native_states(backend)



    def _hud_data_backend_needs_preparation(self) -> bool:

        try:

            target = self._project_map_export_target()

            backend = target[0]

        except Exception:

            return False

        return backend in {"intel", "amd", "nv", "nvidia", "nvidia_native", "cpu", "auto"}



    def _start_export_probe(self) -> None:
        """ffprobe + metadata read off the GUI thread, once per video (idempotent)."""
        key = str(getattr(self, "video_path", "") or "")
        cached = getattr(self, "_export_probe_cache", None)
        if not key or (cached is not None and cached[0] == key):
            return
        with self._export_probe_lock:
            if getattr(self, "_export_probe_running", False):
                return
            self._export_probe_running = True

        def probe() -> None:
            from src import hud_profile
            _hp = hud_profile.start("load.export_probe")
            try:
                self._export_probe()
            except Exception as exc:
                print(f"[PROJECT HUD DATA PREPARE] probe failed: {exc}", flush=True)
            finally:
                hud_profile.stop(_hp)
                self._export_probe_running = False
                # Completion is a readiness event: waiting queue jobs re-check.
                self._notify_readiness_changed()

        threading.Thread(target=probe, name="ExportProbe", daemon=True).start()

    _export_probe_lock = threading.Lock()

    def _prewarm_hud_model(self) -> None:
        """Start the HUD model process beside the MP4 read (see prepared_hud_process.prewarm)."""
        generation = getattr(self, "_project_load_generation", 0)
        try:
            if not self._hud_data_backend_needs_preparation():
                return
            from src.prepared_hud_process import prewarm
            prewarm()
        except Exception as exc:
            print(f"[PROJECT HUD DATA PREPARE] prewarm failed: {exc}", flush=True)
            return
        # The load was cancelled while the process started (and no newer load
        # adopted it): release it instead of leaving it idle.
        if (generation != getattr(self, "_project_load_generation", 0)
                and not getattr(self, "_project_loading", False)):
            _discard_hud_model_prewarm()

    def _start_early_hud_inputs(self) -> None:
        """HUD inputs that depend on the camera telemetry only (called by the load).

        The readiness state machine requests the same preparations after the
        load; started here they are already running (or finished) by then.
        Both requests are idempotent, so nothing is computed twice.
        """
        telemetry = getattr(self, "telemetry", None)
        if telemetry is not None:
            for _key, axis, smoothing in _lean_indicator_params(getattr(self, "layout", None)):
                try:
                    telemetry.request_lean_preparation(axis, smoothing, on_done=self._notify_readiness_changed)
                except Exception as exc:
                    print(f"[LEAN PREPARE] early request failed: {exc}", flush=True)
        try:
            if self._hud_data_backend_needs_preparation():
                self._start_export_probe()
        except Exception as exc:
            print(f"[PROJECT HUD DATA PREPARE] early probe failed: {exc}", flush=True)

    def _maybe_prevalidate_generic_hud_rects(self, ctx: dict) -> None:

        try:

            rt = (

                getattr(self, "render_tab", None)

                or getattr(getattr(self, "ui", None), "_render_tab", None)

                or getattr(getattr(self, "ui", None), "render_tab", None)

            )

            resolution = rt.cmb_resolution.currentText() or "source" if rt is not None else "source"

            src_w = int(getattr(getattr(self, "video_metadata", None), "width", 0) or 3840)

            src_h = int(getattr(getattr(self, "video_metadata", None), "height", 0) or 2160)

            from src.ffmpeg.command_builder import RESOLUTION_MAP

            target_res = RESOLUTION_MAP.get(resolution)

            if target_res:

                out_w, out_h = int(target_res[0]), int(target_res[1])

            else:

                out_w, out_h = src_w, src_h

            if int(ctx.get("effective_rotation") or 0) % 360 in (90, 270):

                out_w, out_h = out_h, out_w

            from src.ffmpeg.generic_d3d11_exporter import maybe_prevalidate_generic_hud_rects_for_ctx

            provider = getattr(self, "_prepared_hud_export_provider", None) or getattr(self, "_prepared_hud_provider", None)

            maybe_prevalidate_generic_hud_rects_for_ctx(ctx, out_w, out_h, provider=provider)

        except Exception:

            pass

    def _hud_data_readiness(self) -> tuple:

        """(state, reason) of the export HUD data: ready | preparing | failed."""

        if not self._hud_data_backend_needs_preparation():

            return "ready", ""

        state = getattr(self, "_hud_data_state", None) or {}

        if state.get("building"):

            return "preparing", "przygotowanie danych HUD (wykresy, telemetria klatek)"

        key = str(getattr(self, "video_path", "") or "")

        cached = getattr(self, "_export_probe_cache", None)

        if cached is None or cached[0] != key:

            # ffprobe + metadata read off the GUI thread, once per video.

            self._start_export_probe()

            return "preparing", tr("odczyt parametrów wideo")

        try:

            ctx = self._intel_hud_ctx()

        except Exception as exc:

            return "failed", f"dane HUD: {exc}"

        if ctx is None:

            return "failed", "brak kompletnych danych osi HUD"

        from src.ffmpeg.intel_native_exporter import intel_hud_data_ready, intel_hud_data_fingerprint

        if intel_hud_data_ready(ctx):

            from src.ffmpeg.intel_native_exporter import prepared_intel_hud_data

            from src.prepared_native_hud import native_states_ready, prepare_native_states

            prepared = prepared_intel_hud_data(ctx)

            if not getattr(self, "_project_loading", False):

                _discard_hud_model_prewarm()  # the model already exists: nothing to hand over

            provider = prepared["provider"]

            export_provider = prepared.get("export_provider", provider)

            if self._backend_needs_native_states():

                ns_ok, _ = native_states_ready(provider)

                if not ns_ok:

                    prepare_native_states(provider)

                if export_provider is not provider:

                    ns_exp_ok, _ = native_states_ready(export_provider)

                    if not ns_exp_ok:

                        prepare_native_states(export_provider)

            from src.ffmpeg.intel_native_exporter import detach_hud_export_provider
            old_export = getattr(self, "_prepared_hud_export_provider", None)
            if export_provider is not provider:
                if old_export is not None and old_export is not provider and old_export is not export_provider:
                    detach_hud_export_provider(old_export)
                    if hasattr(old_export, "cleanup"):
                        old_export.cleanup()
                self._prepared_hud_export_provider = export_provider
            else:
                if old_export is not None and old_export is not provider:
                    detach_hud_export_provider(old_export)
                    if hasattr(old_export, "cleanup"):
                        old_export.cleanup()
                self._prepared_hud_export_provider = provider

            if getattr(self, "_prepared_hud_provider", None) is not provider:

                self._prepared_hud_provider = provider

                self.signals.sig_hud_model_ready.emit()

            self._maybe_prevalidate_generic_hud_rects(ctx)

            return "ready", ""

        if state.get("error") and state.get("fingerprint") == intel_hud_data_fingerprint(ctx):

            return "failed", f"dane HUD: {state['error']}"

        self._start_hud_data_preparation(ctx)

        return "preparing", "przygotowanie danych HUD (wykresy, telemetria klatek)"



    def _start_hud_data_preparation(self, ctx: dict) -> None:

        from src.ffmpeg.intel_native_exporter import intel_hud_data_fingerprint

        from src.prepared_hud_process import prepare_in_process

        fingerprint = intel_hud_data_fingerprint(ctx)

        if getattr(self, "_prepared_hud_provider", None) is not None:

            self._preview_previous_hud_provider = self._prepared_hud_provider

            self._preview_previous_source_token = self._hud_source_token()

        self._prepared_hud_provider = None

        self._prepared_hud_export_provider = None

        from src.ffmpeg.intel_native_exporter import intel_hud_data_layout

        state = {"building": True, "fingerprint": fingerprint,

                 "data_layout": intel_hud_data_layout(ctx["layout"]), "source_token": self._hud_source_token()}

        self._hud_data_state = state

        prep = getattr(self, "_hud_prep", None) if getattr(self, "_project_loading", False) else None

        if prep is not None:

            prep.start("hud_data")

            prep.add("hud_resources", tr("Gotowe zasoby procesów eksportu"))

        print(f"[PROJECT HUD DATA PREPARE] start frames={ctx['total_frames']}", flush=True)

        self._maybe_prevalidate_generic_hud_rects(ctx)



        def work() -> None:

            t0 = _time.perf_counter()

            def progress(done, total, label):

                if prep is None or self._hud_data_state is not state:

                    return

                if label == "export_resources":

                    if done == 0:

                        prep.finish("hud_data")

                        prep.start("hud_resources")

                    prep.progress("hud_resources", done, total)

                else:

                    prep.progress("hud_data", done, total)

            try:

                data = prepare_in_process(ctx, progress_cb=progress,

                    cancelled=lambda: self._hud_data_state is not state or self._hud_source_token() != state["source_token"])

                if self._hud_data_state is state and self._hud_source_token() == state["source_token"]:

                    self._prepared_hud_provider = data["provider"]

                    self._prepared_hud_export_provider = data.get("export_provider", data["provider"])

                    state["building"] = False

                self.signals.sig_hud_data_prepared.emit(dict(state=state, prep=prep, data=data,

                    frames=ctx['total_frames'], elapsed_s=_time.perf_counter() - t0))

            except Exception as exc:

                if self._hud_data_state is state:

                    state["error"] = str(exc)

                    state["building"] = False

                self.signals.sig_hud_data_prepared.emit(dict(state=state, prep=prep, error=str(exc)))



        threading.Thread(target=work, name="ProjectHudDataPrepare", daemon=True).start()



    def _on_hud_data_prepared(self, result: dict) -> None:

        """Commit a worker result atomically with respect to GUI load events."""

        state = result['state']

        def _cleanup_stale_result() -> None:
            data = result.get('data')
            if not isinstance(data, dict):
                return
            prov = data.get('provider')
            eprov = data.get('export_provider')
            active_p = getattr(self, "_prepared_hud_provider", None)
            active_e = getattr(self, "_prepared_hud_export_provider", None)
            for p in (eprov, prov):
                if p is not None and p is not active_p and p is not active_e and hasattr(p, "cleanup"):
                    try:
                        p.cleanup()
                    except Exception:
                        pass

        if self._hud_data_state is not state:

            _cleanup_stale_result()

            return

        if self._hud_source_token() != state['source_token']:

            self._hud_data_state = {}

            _cleanup_stale_result()

            return

        error = result.get('error', '')

        prep = result['prep']

        self._hud_data_state = dict(building=False, fingerprint=state['fingerprint'], error=error)

        if not getattr(self, "_project_loading", False):

            _discard_hud_model_prewarm()  # no-op when this preparation consumed it

        if not error:

            data = result['data']

            self._prepared_hud_provider = data['provider']

            self._prepared_hud_export_provider = data.get('export_provider', data['provider'])

        if prep is not None:

            prep.finish('hud_data', error=error)

            prep.finish('hud_resources', error=error)

        if error:

            print(f"[PROJECT HUD DATA PREPARE] ERROR {error}", flush=True)

        else:

            self.signals.sig_hud_model_ready.emit()

            print(f"[PROJECT HUD DATA PREPARE] READY frames={result['frames']} "

                  f"elapsed_s={result['elapsed_s']:.2f}", flush=True)

        self._notify_readiness_changed()



    def _notify_readiness_changed(self) -> None:

        """A preparation finished (or failed): waiting export jobs re-check READY."""

        try:

            self.signals.sig_export_readiness_changed.emit()

        except Exception:

            pass



    def _advance_project_preparation(self) -> None:

        """Advance prepare-on-load on completion events, also without an export job."""

        if (getattr(self, "_project_loading", False)

                or getattr(self, "_preview_telemetry_loading", False)

                or not getattr(self, "project_ready", False)):

            return

        # In interactive UI mode, let the very first HUD frame reach the Project
        # tab without GIL contention from Compass / PreparedHUDModel startup;
        # _hud_load_finalize() immediately re-triggers _notify_readiness_changed().
        if (
            getattr(self, "_interactive_ui_ready_mode", False)
            and getattr(self, "_hud_load_pending", False)
        ):
            return

        state = self.export_readiness_state()

        if state != getattr(self, "_last_project_preparation_state", None):

            self._last_project_preparation_state = state

            print(f"[PROJECT PREPARATION] state={state[0]} reason={state[1]}", flush=True)

            # While interactive live preview is active (before full PreparedHUDModel
            # lands), refresh preview when Lean / Compass / Map transitions complete
            # so pending indicators ('--°') immediately update to real values.
            if (
                getattr(self, "_prepared_hud_provider", None) is None
                and getattr(self, "_live_preview_provider", None) is not None
                and hasattr(self, "_render_preview")
            ):
                try:
                    self._render_preview()
                except Exception:
                    pass

            if state[0] == "ready":

                from src.project_load_log import is_load_logging_active, record_milestone

                if is_load_logging_active():

                    gen = getattr(self, "_project_load_generation", 0)

                    record_milestone("hud_prep_done", detail="HUD model prepared", generation=gen)

                    record_milestone("export_ready", detail="all export inputs ready", generation=gen)

                    record_milestone("background_tasks_done", detail="prepare-on-load settled", generation=gen)

                    ProjectMixin._maybe_finalize_project_load_log(self, gen)

            elif state[0] == "failed":

                from src.project_load_log import finalize_project_load_session, record_error

                record_error("Preparation", str(state[1]))

                finalize_project_load_session(getattr(self, "_project_load_generation", 0), status="ERROR", reason=str(state[1]))

                self.signals.sig_progress.emit(100, tr('Błąd przygotowania HUD: {0}', tr_text(str(state[1]))))



    def export_readiness_state(self) -> tuple:

        """Network-free READY state of the loaded project: (state, reason).



        state: "ready" | "preparing" | "failed".  Missing preparations are

        scheduled here (idempotent requests); nothing is polled.  A disabled

        indicator is never a reason to wait.

        """

        if getattr(self, "_project_loading", False):

            return "preparing", "projekt jest wczytywany"

        if not getattr(self, "project_ready", False):

            return "failed", "projekt nie jest wczytany"

        if getattr(self, "_preview_telemetry_loading", False):

            return "preparing", "trwa wczytywanie telemetrii"

        if getattr(self, "_sync_bg_debounce_pending", False):

            return "preparing", "synchronizacja telemetrii w toku"

        if (
            getattr(self, "_interactive_ui_ready_mode", False)
            and getattr(self, "_hud_load_pending", False)
        ):
            return "preparing", "przygotowywanie podglądu HUD"

        telemetry = getattr(self, "telemetry", None)

        inds = (getattr(self, "layout", None) or {}).get("indicators", {})

        compass_cfg = inds.get("compass", {})

        from src.telemetry_compass_hybrid import hybrid_enabled

        if (telemetry is not None and isinstance(compass_cfg, dict) and is_compass_active(compass_cfg)):

            if not telemetry.compass_prepared(compass_cfg):

                # Requested once; the completion handler notifies readiness.

                telemetry.request_compass_preparation(compass_cfg, self.signals.sig_compass_prepared.emit)

                return "preparing", "trwa kalibracja kompasu (FIT + IMU)"

        if telemetry is not None:

            lean_params = {key: (axis, smoothing) for key, axis, smoothing in _lean_indicator_params(getattr(self, "layout", None))}

            for key, cfg in inds.items():

                if (getattr(self, "layout", {}) or {}).get("_indicator_availability", {}).get(key) is False:

                    # The common availability engine hides indicators whose

                    # source is absent. Such a Lean cannot block the video's

                    # first frame (e.g. an ordinary MP4 without IMU or FIT).

                    continue

                if key not in lean_params:

                    continue

                lean_axis, smoothing = lean_params[key]

                if telemetry.lean_prepared(lean_axis, smoothing):

                    continue

                lean_state = telemetry.lean_preparation_state(lean_axis, smoothing)

                if lean_state["state"] == "failed":

                    return "failed", f"Lean ({key}): FAILED: {lean_state['error']}"

                if lean_state["state"] == "unavailable":

                    # Missing source data for one indicator hides that indicator only.

                    _report_lean_unavailable(telemetry, key)

                    continue

                telemetry.request_lean_preparation(lean_axis, smoothing, on_done=self._notify_readiness_changed)

                return "preparing", f"trwa przygotowanie osi Lean ({key})"

        # Both Compass and Lean (all async telemetry derivations) are settled.
        from src.project_load_log import is_load_logging_active as _is_ll_active, record_milestone as _rec_ll_ms
        if _is_ll_active():
            _rec_ll_ms("full_telemetry_ready", detail="Compass + Lean settled", generation=getattr(self, "_project_load_generation", 0))

        if self._project_map_enabled():

            from src.project_preparation import ProjectMapPreparation, contract as _prep_contract

            mgr = ProjectMapPreparation.instance()

            state = mgr.snapshot()

            current_sig = self._project_map_signature()

            render_worker = getattr(self, "render_worker_thread", None)
            export_busy = bool(_prep_contract.export_active or (render_worker is not None and render_worker.is_alive()))

            if not export_busy and state["state"] != "preparing" and mgr.signature != current_sig:

                # Inputs changed after the last preparation: prepare again

                # (only missing tiles are fetched).

                self._schedule_project_map_preparation(reason="readiness_resync")

                state = mgr.snapshot()

            if state["state"] != "ready" or mgr.signature != current_sig:

                # Independent verification: if export consumer already has all its tiles,

                # do not let preview resizing/background download block export readiness.

                export_ok = False

                # While the project is still opening no export can start, and
                # the gate's tile scan (~0.5 s on the GUI thread) only delayed
                # the HUD model: the map preparation in flight answers it.
                # A failed map keeps the gate (rare; it may still allow export).
                opening = (bool(getattr(self, "_hud_load_pending", False)) and state["state"] == "preparing"
                           and _parallel_load())

                if not opening and hasattr(self, "_project_map_export_target") and hasattr(self, "_project_map_gps_track"):

                    try:

                        from src.project_preparation import map_export_gate

                        backend, out_w, hud_w = self._project_map_export_target()

                        track = self._project_map_gps_track()

                        win = self._project_map_window() if hasattr(self, "_project_map_window") else None

                        export_ok, _, _ = map_export_gate(

                            getattr(self, "layout", {}), track, backend, out_w, window=win, hud_w=hud_w

                        )

                    except Exception:

                        export_ok = False

                if not export_ok:

                    if state["state"] == "error":

                        return "failed", f"mapa: {state['error']}"

                    # The HUD model uses no map tile (only the GPS track; compass

                    # and Lean are ready at this point): build it while the tiles

                    # download instead of after them. READY still needs both.

                    self._hud_data_readiness()

                    if state["state"] == "preparing" and state["required"]:

                        return "preparing", f"przygotowanie mapy {state['prepared']}/{state['required']}"

                    return "preparing", "przygotowanie mapy w toku"

        res = self._hud_data_readiness()
        if res[0] == "ready":
            from src.project_load_log import is_load_logging_active, record_milestone
            if is_load_logging_active():
                gen = getattr(self, "_project_load_generation", 0)
                record_milestone("hud_prep_done", detail="HUD model ready", generation=gen)
                record_milestone("export_ready", detail="export_readiness_state=ready", generation=gen)
                record_milestone("background_tasks_done", detail="all prepare-on-load tasks ready", generation=gen)
                ProjectMixin._maybe_finalize_project_load_log(self, gen)
        return res



    def export_readiness(self) -> tuple:

        """(ready, reason) for callers that only need the boolean."""

        state, reason = self.export_readiness_state()

        return state == "ready", reason



    def _hud_prep_on_map_progress(self, cur: int, total: int) -> None:

        prep = self._hud_prep_current()

        if prep is not None and prep.state_of("map") == "active":

            prep.progress("map", cur, total)



    def _hud_prep_on_map_status(self, text: str) -> None:

        prep = self._hud_prep_current()

        if prep is None or prep.state_of("map") != "active":

            return

        if text == "Mapa: gotowa" or text.startswith(MAP_STATUS_PARTIAL_PREFIX):

            prep.finish("map")

        elif text and not text.startswith("Mapa: przygotowywanie"):

            prep.finish("map", error=text)



    def _hud_prep_request_frame(self) -> None:

        prep = self._hud_prep_current()

        interactive_mode = bool(getattr(self, "_interactive_ui_ready_mode", False))

        if interactive_mode and hasattr(self, "_active_preview_hud_provider"):
            provider = self._active_preview_hud_provider()
        else:
            provider = getattr(self, "_prepared_hud_provider", None)

        widget = getattr(self, "video_preview_widget", None)

        # Queued map/HUD signals can arrive after closeEvent deleted the
        # preview's C++ widgets (P10.53B): nothing to compose then.
        if widget is not None and not _qt_alive(widget, getattr(widget, "stacked_widget", None)):
            return

        # During project loading the preview is realised off-screen (the Loading
        # screen stays visible); a composed frame only needs a valid geometry.
        try:
            visible = widget is None or (
                widget.is_geometry_ready()
                and (widget.isVisible() or bool(getattr(widget, "_prep_offscreen", False))))
        except RuntimeError:  # C++ object deleted during shutdown
            return

        from src.project_preparation import ProjectMapPreparation

        map_state = ProjectMapPreparation.instance().snapshot()['state']

        map_enabled_fn = getattr(self, "_project_map_enabled", None)
        map_enabled = bool(map_enabled_fn()) if callable(map_enabled_fn) else False
        map_settled = True if interactive_mode else (not map_enabled or map_state in ('ready', 'error'))

        if visible and map_settled and prep is not None and provider is not None and getattr(self, "_hud_frame_wait_provider", None) is not provider:

            self._hud_frame_wait_provider = provider

            prep.start("hud_frame")



            def hud_frame_timeout() -> None:

                cur_provider = (
                    self._active_preview_hud_provider()
                    if (interactive_mode and hasattr(self, "_active_preview_hud_provider"))
                    else getattr(self, "_prepared_hud_provider", None)
                )
                if self._hud_prep_current() is prep and cur_provider is provider:

                    if prep.state_of('hud_frame') != 'active':

                        return

                    self._hud_frame_wait_provider = None

                    if widget is not None and not widget.isVisible():

                        return

                    if not interactive_mode:
                        cur_state = ProjectMapPreparation.instance().snapshot()['state']
                        if map_enabled and cur_state not in ('ready', 'error'):
                            return

                    prep.finish("hud_frame", error=tr('podgląd HUD nie został złożony w {0} s', f'{_HUD_FRAME_WAIT_S:.0f}'))



            # Time the frame composition, never the preceding Lean/HUD computation.

            # This is a watchdog, not a delay before displaying the frame.

            # Its callback also reads widget visibility, so it belongs to Qt.

            QTimer.singleShot(int(_HUD_FRAME_WAIT_S * 1000), hud_frame_timeout)

        self.refresh_preview_geometry_and_hud()

        # An unchanged preview size does not re-render (re-opening a project

        # in the same window left the bare video until a seek). A request

        # while a render runs is coalesced into one follow-up render.

        self._render_preview()



    def _hud_prep_on_frame(self, size: tuple | None = None) -> None:

        """A Preview frame with the composed HUD of the ready project."""

        prep = getattr(self, "_hud_prep", None)

        if prep is None or not getattr(self, "project_ready", False):

            return

        if (prep.state_of("hud_frame") != "active"

                or any(prep.state_of(k) in ("pending", "active")

                       for k in ("telemetry", "fit_sync", "compass", "hud_data", "hud_resources", "map"))):

            return  # e.g. hybrid compass, map or HUD data still preparing: not the full HUD yet

        target = (getattr(self, "_preview_target_w", None), getattr(self, "_preview_target_h", None))

        if size is not None and None not in target and tuple(size) != target:

            return  # stale size; the resize re-render follows (coalesced)

        prep.finish("hud_frame")
        generation = prep.generation
        if not prep.snapshot().get("active"):
            if getattr(self, "_hud_prep", None) is prep:
                self._hud_prep = None
            self._hud_load_finalize(generation)



    def _publish_project_load_state(self, state: str, generation: int) -> None:

        if generation != getattr(self, "_project_load_generation", 0):

            return

        self.signals.sig_project_load_state.emit({

            "state": state, "generation": generation,

            "ready": bool(getattr(self, "project_ready", False)) and not getattr(self, "_hud_load_pending", False),

            "paths": [str(p) for p in getattr(self, "video_paths", [])],

            "auto_switch_tab": bool(getattr(self, "_load_auto_switch_tab", True)),

        })



    def clear_project(self) -> None:

        """Clear project state without touching the user's HUD or preferences."""

        from src.project_load_log import finalize_project_load_session, is_load_logging_active, record_milestone
        if is_load_logging_active():
            record_milestone("cancelled", detail="clear_project invoked")
            finalize_project_load_session(status="CANCELLED", reason="project cleared by user/caller")

        self._project_load_generation = getattr(self, "_project_load_generation", 0) + 1
        cancel = getattr(self, "_load_cancel_event", None)
        if cancel is not None:
            cancel.set()
        if hasattr(self, "_cancel_sync_bg_debounce"):
            self._cancel_sync_bg_debounce()
        self._close_live_preview_provider()
        _discard_hud_model_prewarm()
        self._hud_load_pending = False
        self.project_ready = False

        self._project_loading = False

        self._preview_telemetry_loading = False

        self._hud_prep_close()

        try:

            self._on_playback_stop()

            if self.is_using_mpv():

                self.mpv_player.stop()

            elif getattr(self, "media_player", None) is not None:

                self.media_player.setSource(QUrl())

        except Exception as exc:

            print(f"[ProjectClear] Preview stop failed: {exc}", flush=True)

        self.video_paths = []

        self.video_path = None

        self.video_clips = []

        self.video_timeline = None

        self.video_metadata = None

        self.video_info = {}

        self.video_duration_s = 0.0

        self._active_preview_clip_index = None

        self.reset_cut_state() if hasattr(self, "reset_cut_state") else setattr(self, "_cut_regions", [])

        self.fit_path = self.gpx_path = self.meta_path = None

        self._activity_detached_paths = []

        self._loading_video_paths = []

        self.telemetry.clear_all()

        if hasattr(self, "_reset_telemetry_sync_for_load"):

            self._reset_telemetry_sync_for_load()

            self._publish_sync_state()

        self._clear_caches(clear_telemetry=True)

        self._publish_project_load_state("cleared", self._project_load_generation)

        self.signals.sig_data_streams_ready.emit([])

        self.signals.sig_video_duration_ready.emit(0.0)

        self.signals.sig_video_info_ready.emit("")



    def _on_files_selected(

        self,

        video_paths: list[str],

        gpx_path: str,

        fit_path: str,

        *,

        auto_switch_tab: bool = True,

    ) -> None:

        """Użytkownik wybrał pliki w zakładce Wczytywanie."""

        if not video_paths:

            return

        self._load_auto_switch_tab = bool(auto_switch_tab)

        previous_paths = list(getattr(self, "video_paths", []))

        previous_ready = bool(getattr(self, "project_ready", False))

        self._project_load_generation = getattr(self, "_project_load_generation", 0) + 1

        generation = self._project_load_generation

        from src.project_load_log import begin_project_load_session
        _sel_backend = "N/A"
        try:
            _sel_backend = str(self._project_map_export_target()[0])
        except Exception:
            pass
        _load_log_session = begin_project_load_session(
            generation=generation,
            video_paths=video_paths,
            fit_path=fit_path,
            gpx_path=gpx_path,
            backend=_sel_backend,
            enabled=getattr(self, "project_load_logging_enabled", None),
        )
        if _load_log_session is not None:
            _engine = "mpv" if self.is_using_mpv() else ("qmediaplayer" if (_QT_MULTIMEDIA_AVAILABLE and hasattr(self, "media_player")) else "cpu_fallback")
            _load_log_session.set_preview_info(engine=_engine)

        # A user detach of the FIT/GPX lasts until another activity is chosen

        # or another video set is loaded (the detach reload itself keeps it).

        if fit_path or gpx_path or not _same_video_paths(

                video_paths, getattr(self, "_activity_detached_paths", [])):

            self._activity_detached_paths = []

        self._loading_video_paths = list(video_paths)

        # Any FIT/GPX read still running for an older load must not commit.

        telemetry = getattr(self, "telemetry", None)

        activity_epoch = getattr(telemetry, "activity_epoch", 0) + 1

        if telemetry is not None:

            telemetry.activity_epoch = activity_epoch

        self._close_live_preview_provider()
        self._project_loading = True
        self.project_ready = False
        self._hud_load_pending = False
        self._publish_project_load_state("loading", generation)

        # Suppress decoder callbacks until an explicitly selected FIT has

        # loaded and its presentation plans have been warmed.

        self._preview_telemetry_loading = bool(fit_path)

        if hasattr(self, "_load_cancel_event") and self._load_cancel_event is not None:

            self._load_cancel_event.set()

        self._load_cancel_event = threading.Event()

        load_cancel_event = self._load_cancel_event

        self.signals.sig_progress.emit(0, "Wczytywanie wideo...")

        ui_stages = ("telemetry",) + (("fit_sync",) if fit_path else ()) + ("hud_frame",)
        if not getattr(self, "_interactive_ui_ready_mode", False):
            ui_stages = ("telemetry",) + (("fit_sync",) if fit_path else ()) + ("hud_data", "hud_frame")
        prep = self._hud_prep_begin(generation, ui_stages)

        prep.start("telemetry")



        def bg_load() -> None:

            def current() -> bool:

                return not load_cancel_event.is_set() and generation == self._project_load_generation



            def failed() -> None:

                if current():
                    prep.close()
                    _discard_hud_model_prewarm()
                    self._hud_load_pending = False
                    self.project_ready = previous_ready and list(self.video_paths) == previous_paths

                    self._project_loading = False

                    self._publish_project_load_state("failed", generation)

                    self._notify_readiness_changed()  # a queue job waiting for this load must fail visibly



            try:

                effective_fit_path = fit_path

                effective_gpx_path = gpx_path

                candidate_video_paths = [Path(p) for p in video_paths]

                candidate_video_path = candidate_video_paths[0]

                remote_status_path = None



                def on_remote_status(stage, message, path=None):

                    nonlocal remote_status_path

                    if load_cancel_event.is_set():

                        return

                    if path is not None:

                        remote_status_path = Path(path)

                    self.signals.sig_remote_telemetry_status.emit({

                        "video_paths": [str(p) for p in candidate_video_paths],

                        "stage": stage, "message": message,

                        "path": str(path) if path is not None else "",

                    })



                # Wykryj narzędzia

                from src.runtime_paths import get_ffmpeg_exe, get_ffprobe_exe

                ffprobe_exe = find_executable(

                    str(self.ffprobe_path),

                    [str(get_ffprobe_exe()), str(self.base_dir / "ffprobe.exe"), "ffprobe.exe"],

                )

                ffmpeg_exe = find_executable(

                    "ffmpeg",

                    [str(get_ffmpeg_exe()), str(self.base_dir / "ffmpeg.exe"), "ffmpeg.exe"],

                )

                if not current():

                    return

                if not ffprobe_exe or not ffmpeg_exe:

                    failed()

                    self.signals.sig_error.emit(

                        tr("Nie znaleziono ffprobe.exe / ffmpeg.exe")

                    )

                    self._preview_telemetry_loading = False

                    self.signals.sig_progress.emit(100, "Gotowe")

                    return

                # Candidate preflight must happen before any committed project

                # state is replaced.  In particular, do not let the previous

                # self.video_timeline win over this candidate's GPMF range.

                from src import hud_profile

                hud_profile.mark("load.start", videos=len(candidate_video_paths))

                # ── Independent steps start now and run beside the MP4 read ──
                # None of them touches committed project state; each result is
                # joined exactly where the sequential code used to compute it.
                # * HUD model process: creation + imports need no project data.
                #   In interactive UI mode, deferred until UI READY (_hud_load_finalize)
                #   so it does not contend with ffprobe / FIT / MPV before UI READY.
                # * FIT parse: depends on the FIT file only.
                # * container durations / colour classification: ffprobe reads
                #   of the candidate files only.
                if _parallel_load() and not getattr(self, "_interactive_ui_ready_mode", False):

                    threading.Thread(target=self._prewarm_hud_model, name="HudModelPrewarm", daemon=True).start()

                fit_parse = None

                if _parallel_load() and effective_fit_path and _FIT_AVAILABLE and Path(effective_fit_path).is_file():

                    def parse_fit_early() -> Any:
                        from src.gui import telemetry_manager as _telemetry_manager
                        _hp_fit = hud_profile.start("load.fit_parse_parallel")
                        try:
                            return _telemetry_manager.parse_fit(Path(effective_fit_path))
                        finally:
                            hud_profile.stop(_hp_fit)

                    fit_parse = _background_result(parse_fit_early, "LoadFitParse")

                def probe_durations() -> list:
                    _hp_dur = hud_profile.start("load.ffprobe_duration")
                    try:
                        return [float(ffprobe_stream_info(ffprobe_exe, p).get("format", {}).get("duration", 0) or 0)
                                for p in candidate_video_paths]
                    finally:
                        hud_profile.stop(_hp_dur)

                def classify_color() -> Any:
                    from src.ffmpeg.hdr_color import classify_sources
                    _hp_color = hud_profile.start("load.color_classify")
                    try:
                        return classify_sources([str(p) for p in candidate_video_paths], ffprobe_exe)
                    finally:
                        hud_profile.stop(_hp_color)

                durations = _background_result(probe_durations, "LoadProbeDurations")

                color_classification = _background_result(classify_color, "LoadColorClassify")

                _hp = hud_profile.start("load.ffprobe_candidate")

                candidate_video_range = self._project_video_time_range(

                    candidate_video_paths,

                    ffmpeg_exe=ffmpeg_exe,

                    ffprobe_exe=ffprobe_exe,

                )

                candidate_state = self._probe_candidate_video_state(

                    candidate_video_path, ffprobe_exe,

                    default_fps=self.fps if hasattr(self, "fps") else 30.0,

                )

                hud_profile.stop(_hp)

                if not current():

                    return

                self.video_paths = candidate_video_paths

                self.video_path = candidate_video_path

                self.ffprobe_exe = ffprobe_exe

                self.ffmpeg_exe = ffmpeg_exe

                self._clear_caches()

                if getattr(self, "telemetry", None) is not None:

                    self.telemetry.video_path = candidate_video_path

                    self.telemetry.video_paths_to_process = list(candidate_video_paths)

                try:

                    from src.indicators.moving_map import clear_moving_map_cache

                    clear_moving_map_cache()

                except Exception:

                    pass



                # Ustaw źródło odtwarzacza

                from src.project_load_log import load_span as _load_span
                if _QT_MULTIMEDIA_AVAILABLE and hasattr(self, "media_player"):

                    with _load_span("Preview", "qmediaplayer.setSource", file=candidate_video_path.name):

                        self.media_player.setSource(

                            QUrl.fromLocalFile(str(candidate_video_path))

                        )



                if self.is_using_mpv():

                    self._source_transition_in_progress = True

                    self._expected_source_path = str(candidate_video_path)

                    self._mpv_pending_seek_s = 0.0

                    with _load_span("Preview", "mpv.play", file=candidate_video_path.name):

                        self.mpv_player.play(str(candidate_video_path))

                        self.mpv_player.pause = True



                # Analiza wideo

                self.signals.sig_progress.emit(15, "Analiza strumienia...")

                w = candidate_state["width"]

                h = candidate_state["height"]

                self.video_width = w

                self.video_height = h

                self.video_info = dict(candidate_state["video_info"])

                self.video_rotation_degrees = candidate_state["rotation"]

                self.fps = float(candidate_state["fps"])

                self.video_info["fps"] = self.fps

                # The preview gets its Project-tab geometry now (GUI thread), so
                # the map tiles and the first HUD frame are prepared once, at
                # the final preview size, while the rest of the load runs.
                if _parallel_load():

                    self._publish_project_load_state("video_ready", generation)

                total_dur = sum(durations.result())  # started beside the candidate probe

                self.video_duration_s = total_dur



                self.signals.sig_video_info_ready.emit(

                    f"{w}x{h} @ {self.fps:.1f} fps, {total_dur:.1f}s"

                )

                # ETAP 5Z.2: klasyfikacja HDR/SDR każdego segmentu (HLG tylko z metadanych strumienia).

                try:

                    color_summary = color_classification.result()  # started beside the candidate probe

                    self.source_color_summary = color_summary.to_dict()

                    print(f"[HDR] source color kind={color_summary.kind} error={color_summary.error or '-'}", flush=True)

                    self.signals.sig_source_color_ready.emit(self.source_color_summary)

                    from src.project_load_log import get_active_load_log
                    _sess_mi = get_active_load_log()
                    if _sess_mi is not None and _sess_mi.generation == generation:
                        first_c = color_summary.clips[0] if getattr(color_summary, "clips", None) else None
                        _sess_mi.set_media_info(
                            width=w,
                            height=h,
                            fps=self.fps,
                            duration_s=total_dur,
                            rotation=self.video_rotation_degrees,
                            color_kind=getattr(color_summary, "kind", "unknown"),
                            codec=getattr(first_c, "codec", "N/A") if first_c else "N/A",
                            pix_fmt=getattr(first_c, "pix_fmt", "N/A") if first_c else "N/A",
                        )

                except Exception as exc:

                    self.source_color_summary = {"kind": "unknown", "error": f"Klasyfikacja koloru nieudana: {exc}", "clips": []}

                    self.signals.sig_source_color_ready.emit(self.source_color_summary)



                # Layout — priorytet:
                if getattr(self, "_explicit_layout_override", False) and isinstance(self.layout, dict):
                    normalize_indicator_decimal_defaults(self.layout)
                    migrate_layout_compass_geometry(self.layout)
                    print("[ProjectLayout] Zachowano jawny layout testowy/override (bez nadpisania z projektu ani def_layout.json)", flush=True)
                else:
                    proj_layout = Path(self.video_paths[0]).with_suffix(".layout.json")

                    if proj_layout.exists():

                        try:

                            self.layout = json.loads(proj_layout.read_text(encoding="utf-8"))

                            normalize_indicator_decimal_defaults(self.layout)

                            migrate_layout_compass_geometry(self.layout)

                            print(f"[ProjectLayout] Wczytano istniejący layout filmu z {proj_layout}", flush=True)

                        except Exception as e:

                            print(f"[ProjectLayout] Błąd odczytu {proj_layout}: {e}", flush=True)

                            proj_layout = None

                    if not proj_layout or not proj_layout.exists():

                        preset_path = self._startup_preset_path or (self.layout.get("_startup_preset", "") if isinstance(self.layout, dict) else "")

                        working = _working_layout_copy(self.layout) if getattr(self, "_working_layout_active", False) else None

                        if working is not None:

                            # The layout edited in this app session (properties,

                            # loaded preset, reset) is the user's current HUD.

                            # Re-reading def_layout.json here silently discarded

                            # every edit that was not explicitly saved yet.

                            self.layout = working

                            print("[ProjectLayout] Zachowano roboczy layout sesji (bez ponownego odczytu z dysku)", flush=True)

                        elif preset_path and Path(preset_path).exists():

                            print(f"[ProjectLayout] Wczytano układ ze Startowego presetu: {preset_path}", flush=True)

                            self.layout = json.loads(

                                Path(preset_path).read_text(encoding="utf-8")

                            )

                            normalize_indicator_decimal_defaults(self.layout)

                            migrate_layout_compass_geometry(self.layout)

                        else:

                            def_layout = default_layout_path(self.base_dir)

                            self.layout = normalize_layout(def_layout, w, h)

                self._working_layout_active = True

                apply_font = getattr(self, "_apply_layout_font", None)  # PresetMixin; absent in ProjectMixin-only test owners
                if apply_font is not None:
                    apply_font()

                if hasattr(self, "_apply_global_chart_preferences"):

                    self._apply_global_chart_preferences()

                render_tab = getattr(getattr(self, "ui", None), "render_tab", None)

                if render_tab is not None and hasattr(render_tab, "apply_export_settings"):

                    render_tab.apply_export_settings(self.layout.get("export_settings", {}))

                self._selected_stream_key = ""

                self.src_img = Image.new("RGB", (w, h), (0, 0, 0))



                # Wczytaj/wygeneruj metadane (GPMF)

                self.signals.sig_progress.emit(30, "Sprawdzanie metadanych...")

                _hp = hud_profile.start("load.camera_telemetry")

                self._load_or_generate_telemetry()

                hud_profile.stop(_hp)

                if not current():

                    return

                from src.project_load_log import record_milestone as _rec_ms
                _rec_ms(
                    "basic_telemetry_ready",
                    detail=(
                        f"gps={len(getattr(self.telemetry, 'gps_track', None) or ())} "
                        f"acc={len(getattr(self.telemetry, 'accelerometer_samples', None) or ())} "
                        f"gyro={len(getattr(self.telemetry, 'gyroscope_samples', None) or ())}"
                    ),
                    generation=generation,
                )

                # Camera telemetry is final: Lean axes (IMU only) and the export
                # probe (video + camera metadata) no longer wait for FIT, sync,
                # compass and the end of the load.
                if _parallel_load():

                    self._start_early_hud_inputs()

                prep.finish("telemetry")

                if effective_fit_path:

                    prep.start("fit_sync")



                # New material starts from the file timestamps; the saved sync

                # of this video set + activity is restored after the timeline.

                if hasattr(self, "_reset_telemetry_sync_for_load"):

                    self._reset_telemetry_sync_for_load()



                # Wczytaj GPX (jeśli podano)

                if effective_gpx_path and _GPX_AVAILABLE:

                    gpx_loaded = self.telemetry.load_gpx(

                        self.video_path, self.telemetry.start_dt_utc,

                        manual_path=Path(effective_gpx_path),

                        epoch=activity_epoch,

                    )

                    if not current():

                        return

                    if gpx_loaded:

                        self.gpx_path = Path(effective_gpx_path)

                        if remote_status_path == self.gpx_path:

                            on_remote_status("loaded", f"Wczytano automatycznie GPX: {self.gpx_path.name}", self.gpx_path)

                    elif remote_status_path == Path(effective_gpx_path):

                        on_remote_status("error", tr("Pobrano GPX, ale nie udało się wczytać telemetrii."), remote_status_path)



                # Wczytaj FIT (jeśli podano)

                if effective_fit_path and _FIT_AVAILABLE:

                    _hp = hud_profile.start("load.fit", path=str(effective_fit_path))

                    # Records parsed beside the MP4/GPMF read; a failed early
                    # parse falls back to load_fit's own (same error path).
                    fit_records = None

                    if fit_parse is not None:

                        try:

                            fit_records = fit_parse.result()

                        except Exception:

                            fit_records = None

                    fit_loaded = self.telemetry.load_fit(

                        self.video_path, self.telemetry.start_dt_utc,

                        manual_path=Path(effective_fit_path),

                        preparsed=fit_records,

                        epoch=activity_epoch,

                    )

                    hud_profile.stop(_hp, loaded=bool(fit_loaded))

                    if not current():

                        return

                    if fit_loaded:

                        self.fit_path = Path(effective_fit_path)

                        if remote_status_path == self.fit_path:

                            on_remote_status("loaded", f"Wczytano automatycznie FIT: {self.fit_path.name}", self.fit_path)

                    elif remote_status_path == Path(effective_fit_path):

                        on_remote_status("error", tr("Pobrano FIT, ale nie udało się wczytać telemetrii."), remote_status_path)



                # ── Multi-file timeline (ETAP MULTIFILE) ──────────────────

                # Build the per-clip model + global timeline now that

                # telemetry.start_dt_utc (project absolute start) is final.

                # The timeline maps global_time -> clip -> local -> absolute.

                # For a single clip it reduces exactly to legacy behavior

                # (global_to_absolute(t) == start_dt_utc + t).

                _hp = hud_profile.start("load.timeline_build")

                try:

                    timeline = build_timeline_from_paths(

                        self.video_paths,

                        ffmpeg_exe=ffmpeg_exe,

                        ffprobe_exe=ffprobe_exe,

                        base_dt=self.telemetry.start_dt_utc,

                        default_fps=self.fps or 30.0,

                    )

                    self.video_timeline = timeline

                    self.video_clips = list(timeline.clips)

                    self.video_duration_s = timeline.project_duration_s

                    if timeline.clips and timeline.clips[0].absolute_start_dt is not None:

                        proj_start = timeline.clips[0].absolute_start_dt

                        if getattr(self, "telemetry", None) is not None:

                            self.telemetry.start_dt_utc = proj_start

                            self.telemetry._coverage_start = proj_start

                    # Warm global multi-file battery presentation plan

                    try:

                        self.telemetry.invalidate_compass()

                        self.telemetry.timeline = timeline

                        self.telemetry.update_battery_coverage(

                            self.telemetry.start_dt_utc,

                            timeline_absolute_end(timeline),

                            timeline=timeline,

                        )

                    except Exception:

                        pass

                    # FIX A: emit the canonical project duration (video-stream

                    # frame-count based) so the seek bar receives the correct

                    # value.  This replaces the earlier provisional emission of

                    # format.duration sum (which was architecturally wrong even

                    # though numerically only ~0.47 s off for this dataset).

                    self.signals.sig_video_duration_ready.emit(

                        timeline.project_duration_s

                    )

                    print(

                        f"[MultiFile] project_duration={timeline.project_duration_s:.6f} s"

                        f" clip_count={timeline.clip_count} (canonical, emitted to seek bar)",

                        flush=True,

                    )

                    # Full per-clip + gap diagnostics (ETAP 3).

                    for line in format_timeline_diagnostics(timeline):

                        print(line, flush=True)

                    missing = [

                        c.path.name for c in timeline.clips

                        if c.absolute_start_dt is None

                    ]

                    if missing:

                        print(

                            f"[MultiFile] WARNING: no reliable absolute start for "

                            f"{missing}; they are marked "

                            f"timestamp_source=continuous_fallback and "

                            f"FIT/GPMF synchronization may be incorrect.", flush=True,

                        )

                except Exception as exc:

                    print(

                        f"[MultiFile] Timeline build failed, keeping summed "

                        f"duration: {exc}", flush=True,

                    )

                    self.video_timeline = None

                    self.video_clips = []

                    # FIX A fallback: emit provisional total_dur when timeline

                    # build failed (better than no emit at all).

                    self.signals.sig_video_duration_ready.emit(total_dur)

                hud_profile.stop(_hp)

                # The decoder is loaded with clip 0 (first file) at this point.

                self._active_preview_clip_index = 0

                self._pending_seek_ms = None



                if hasattr(self, "_restore_telemetry_sync_for_project"):

                    _hp = hud_profile.start("load.sync_restore")

                    try:

                        self._restore_telemetry_sync_for_project()

                    except Exception as exc:

                        print(f"[TelemetrySync] restore failed: {exc}", flush=True)

                    hud_profile.stop(_hp, offset_s=getattr(self.telemetry, "telemetry_sync_offset_s", None))

                if effective_fit_path:

                    prep.finish("fit_sync", error="" if self.fit_path else tr("nie udało się wczytać FIT"))



                # P0-FIX: cut_regions from the layout file are stale IN/OUT

                # boundaries that were incorrectly persisted by a previous

                # version of _save_project_layout.  Loading them would lock

                # scrubbing to the previously-set range and cap the render

                # duration.  Always start a fresh session with no cuts; the

                # RenderTab manages IN/OUT per-session only.

                self.reset_cut_state() if hasattr(self, "reset_cut_state") else setattr(self, "_cut_regions", [])



                # Zarejestruj pola FIT; clear dynamic availability when the

                # newly selected file has no FIT data.

                self.fit_ext_fields = []

                if self.telemetry.fit_data:

                    fit_keys = self.telemetry.register_fit_fields(

                        self.layout, BUILTIN_FIELDS,

                    )

                    self.fit_ext_fields = list(fit_keys)

                    if not self.telemetry.speed_samples and not self.telemetry.records:

                        self.telemetry.auto_switch_source(self.layout, "fit")



                from src.indicators.availability import compute_indicator_availability, log_indicator_availability

                avail = compute_indicator_availability(self.layout, telemetry=self.telemetry)

                self.layout["_indicator_availability"] = {k: v[0] for k, v in avail.items()}

                log_indicator_availability(avail)

                # Start map preparation immediately alongside compass calibration:
                # map tiles depend only on GPS track, layout, and media window — never compass.
                if _parallel_load() and self._project_map_enabled():
                    try:
                        self._schedule_project_map_preparation(reason="early_after_telemetry")
                    except Exception:
                        pass

                compass_active = is_compass_active(self.layout)

                if not getattr(self, "_interactive_ui_ready_mode", False):
                    self._hud_prep_layout_stages(prep, compass_pending=compass_active)

                if compass_active:

                    compass_cfg = (self.layout or {}).get("indicators", {}).get("compass", {})
                    if not compass_cfg:
                        for k, v in (self.layout or {}).get("indicators", {}).items():
                            if isinstance(v, dict) and is_compass_active(v):
                                compass_cfg = v
                                break

                    if getattr(self, "_interactive_ui_ready_mode", False):
                        # P10.61E2: run hybrid compass calibration asynchronously in the
                        # background. For interactive GUI loads, defer kicking off the
                        # GIL-heavy compass thread until _hud_load_finalize() (~150 ms
                        # later) so first_hud_frame & UI READY finish with zero GIL
                        # contention; headless/queue loads start it immediately.
                        will_wait_ui_frame = (
                            getattr(self, "video_preview_widget", None) is not None
                            and bool(getattr(self, "_load_auto_switch_tab", True))
                        )
                        if not will_wait_ui_frame:
                            try:
                                self.telemetry.request_compass_preparation(
                                    compass_cfg, self.signals.sig_compass_prepared.emit
                                )
                            except Exception as exc:
                                print(f"[Compass Load] Async compass request error: {exc}", flush=True)
                    else:
                        ref_name = str(compass_cfg.get("compass_reference_source", "fit")).upper()

                        self.signals.sig_progress.emit(78, f"Kalibracja kompasu z {ref_name}...")

                        prep.start("compass")

                        try:

                            _hp = hud_profile.start("load.compass_sync_call")

                            _compass = self.telemetry.prepare_compass(compass_cfg)

                            hud_profile.stop(_hp)

                            self._hud_prep_finish_compass(prep, _compass)

                        except Exception as exc:

                            print(f"[Compass Load] Hybrid compass precompute error: {exc}", flush=True)

                            prep.finish("compass", error=str(exc))

                if not getattr(self, "_interactive_ui_ready_mode", False):
                    prep.start("hud_data")



                # Odkryj strumienie danych

                self.signals.sig_progress.emit(75, "Przygotowywanie danych...")

                self.signals.sig_progress.emit(80, "Budowa interfejsu...")

                _hp = hud_profile.start("load.discover_streams")

                streams = self._discover_data_streams()

                hud_profile.stop(_hp)

                if not current():

                    return

                self.signals.sig_data_streams_ready.emit(streams)

                self.signals.sig_progress.emit(85, tr("Przygotowywanie podglądu..."))



                self.signals.sig_progress.emit(90, "Pobieranie klatki...")

                target_w = getattr(self, "_preview_target_w", 960)

                target_h = getattr(self, "_preview_target_h", None)

                w = getattr(self.video_metadata, "width", 0) if getattr(self, "video_metadata", None) else 0

                if not w and getattr(self, "video_clips", None) and self.video_clips:

                    w = getattr(self.video_clips[0], "width", 0)

                h = getattr(self.video_metadata, "height", 0) if getattr(self, "video_metadata", None) else 0

                if not h and getattr(self, "video_clips", None) and self.video_clips:

                    h = getattr(self.video_clips[0], "height", 0)

                if target_h is None or target_h <= 0:

                    target_h = max(1, int(round(target_w * h / w))) if w > 0 else 540



                if self.is_using_mpv():

                    first_frame = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))

                elif _QT_MULTIMEDIA_AVAILABLE and hasattr(self, "media_player"):

                    # QMediaPlayer is loaded — first frame will arrive via

                    # _on_video_frame callback (hardware-accelerated).

                    # Use placeholder until then.

                    first_frame = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))

                else:

                    clear_capture_cache()

                    first_frame = extract_frame(

                        self.video_paths, 0, ffmpeg_exe, ffprobe_exe, target_w=target_w, preferred_encoder=self.ui.render_tab.cmb_encoder.currentText() if getattr(self, "ui", None) and getattr(self.ui, "render_tab", None) else ""

                    )

                if first_frame:

                    if not self.is_using_mpv():

                        # Skaluj do rozdzielczości podglądu

                        fw, fh = first_frame.size

                        if (fw, fh) != (target_w, target_h):

                            first_frame = first_frame.resize(

                                (target_w, target_h), Image.LANCZOS,

                            )

                    self.src_img = first_frame

                    self.last_src_pil = first_frame

                    self.last_preview_ts = 0.0



                self.signals.sig_progress.emit(95, tr("Składanie podglądu..."))

                if not current():

                    return

                self._preview_telemetry_loading = False

                # Geometry belongs to Qt's GUI thread, including a cache hit.

                self.signals.sig_hud_model_ready.emit()



                # ── Hwdec diagnostics (deferred, needs main thread) ────



                if self.is_using_mpv():

                    # bg_load has no Qt event dispatcher. Request the timer

                    # on the controller's GUI thread through a queued signal.

                    self.signals.sig_schedule_mpv_hwdec_check.emit()



                # ── Auto export filename (CEL 6) ──────────────────────

                try:

                    start_dt = None

                    if getattr(self, "video_timeline", None) and self.video_timeline.clips:

                        start_dt = self.video_timeline.clips[0].absolute_start_dt

                    if start_dt is None and getattr(self, "telemetry", None):

                        start_dt = getattr(self.telemetry, "start_dt_utc", None)

                    if start_dt is not None:

                        from src.video_helpers import generate_auto_export_filename

                        out_dir = Path(self.video_paths[0]).parent if self.video_paths else None

                        fit_data = getattr(self.telemetry, "fit_data", None) if getattr(self, "telemetry", None) else None

                        auto_name = generate_auto_export_filename(

                            start_dt,

                            target_dir=out_dir,

                            fit_data=fit_data,

                            tz_offset_hours=resolve_display_timezone(getattr(self, "layout", None)),

                        )

                        self.signals.sig_default_export_name_ready.emit(auto_name)

                except Exception as e:

                    print(f"[AutoExportName] Failed to generate default name: {e}", flush=True)



                if not current():

                    return

                if getattr(self, "_interactive_ui_ready_mode", False):
                    _hp_live = hud_profile.start("load.live_preview_init")
                    try:
                        from src.live_preview_provider import LivePreviewFrameProvider
                        live_prov = LivePreviewFrameProvider.from_controller(
                            self,
                            load_generation=generation,
                            source_token=self._hud_source_token(),
                        )
                        if current():
                            self._live_preview_provider = live_prov
                        else:
                            live_prov.close()
                    except Exception as exc:
                        print(f"[LivePreview] init failed, falling back to prepared model: {exc}", flush=True)
                    finally:
                        hud_profile.stop(_hp_live)
                else:
                    prep.finish("hud_data")

                prep.start("hud_frame")

                hud_profile.mark("load.bg_load_done")

                # No preview widget (headless controller) or queue background load:
                # do not block readiness on the Project tab's off-screen HUD frame.
                self._hud_load_pending = (
                    getattr(self, "video_preview_widget", None) is not None
                    and bool(getattr(self, "_load_auto_switch_tab", True))
                )
                self.project_ready = True
                self._loaded_source_key = self._current_source_key()
                self._project_loading = False
                # The Loading screen stays up until the first interactive HUD
                # frame is composed; export preparation continues in background.
                if self._hud_load_pending:
                    self._publish_project_load_state("hud_preparing", generation)
                    self.signals.sig_progress.emit(95, "Przygotowywanie podglądu HUD...")
                else:
                    prep.finish("hud_frame")
                    if getattr(self, "_hud_prep", None) is prep:
                        self._hud_prep = None
                    # P10.57D: the detached tracker must not be restarted
                    # below: its map stage could only be finished through
                    # _hud_prep_current(), which no longer returns it, so the
                    # Preview kept "Przygotowanie mapy (etap 6 z 6)" forever
                    # after a queue background load.
                    prep.close()
                    from src.project_load_log import record_milestone as _rec_ms2
                    _rec_ms2("ui_interactive", detail="headless/queue project ready", generation=generation)
                    self._publish_project_load_state("ready", generation)
                    self.signals.sig_progress.emit(100, "Przygotowywanie eksportu w tle...")

                try:

                    self._trigger_map_background_prefetch(reason="telemetry_loaded")

                except Exception:

                    pass

                if not getattr(self, "_interactive_ui_ready_mode", False) and getattr(self, "_hud_prep", None) is prep:
                    self._hud_prep_watch_map(prep)



                # A render started before project_ready could not complete

                # the HUD stage; request the first ready frame now.

                self.signals.sig_hud_model_ready.emit()

                # Preview consumes prepared data; loading must start the producer.

                self._notify_readiness_changed()



            except Exception as e:

                if not current():

                    return

                from src.project_load_log import finalize_project_load_session, record_error
                record_error("ProjectLoad", f"{type(e).__name__}: {e}")
                finalize_project_load_session(generation, status="ERROR", reason=f"{type(e).__name__}: {e}")

                failed()

                import traceback

                traceback.print_exc()

                self._preview_telemetry_loading = False

                self.signals.sig_error.emit(str(e))

                self.signals.sig_progress.emit(100, tr('Błąd wczytywania: {0}', f'{e}'))



        threading.Thread(target=bg_load, daemon=True).start()



    def _schedule_mpv_hwdec_check(self) -> None:

        """Start the MPV diagnostic timer on the GUI thread only."""

        QTimer.singleShot(1500, self._check_mpv_hwdec)



    # ── Map preload (ETAP MAP PRELOAD) ────────────────────────────────────

    # The coarse/overview map is prepared on a background thread, parallel

    # with GPMF parsing.  GPS for the bounds comes from FIT (preferred), GPX,

    # or GPMF — never changing the user-selected source of other indicators.



    def _ensure_map_context(self):

        if getattr(self, "map_context", None) is None:

            from src.gui.map_context import MapContext

            self.map_context = MapContext()

        return self.map_context



    def _start_map_preload(self, gps_track, source: str, provider: str = "light_all") -> None:

        """Start a MapPreload worker on a background thread (non-blocking)."""

        from src.gui.map_preload import MapPreloadWorker

        ctx = self._ensure_map_context()

        if not gps_track or len(gps_track) < 2:

            return

        from src.export_paths import load_map_online_tiles_choice
        from src.gui.qt.map_consent import layout_needs_online_map_connection
        if load_map_online_tiles_choice() is None and layout_needs_online_map_connection(getattr(self, "layout", None), gps_track):
            from src.moving_map import set_map_network_allowed
            set_map_network_allowed(False)
            self.signals.sig_map_consent_requested.emit("map_preload")

        generation = ctx.generation_id + 1

        ctx.gps_source = source

        ctx.reset(provider=provider, generation=generation)



        def _on_progress(loaded: int, total: int) -> None:

            try:

                self.signals.sig_progress.emit(

                    32, tr('Mapa: {0}/{1} kafelków', f'{loaded}', f'{total}'),

                )

            except Exception:

                pass



        def _on_done(ok: bool, message: str) -> None:

            try:

                # Marshal to the GUI thread (queued signal) so the preview

                # can refresh with the ready overview map.

                self.signals.sig_map_ready.emit()

                t0 = getattr(self, "_map_preload_t0", {}).get(generation, _time.perf_counter())

                if ok:

                    print(

                        f"[MapPreload] overview ready provider={provider} "

                        f"elapsed={_time.perf_counter() - t0:.2f}s",

                        flush=True,

                    )

                else:

                    print(

                        f"[MapPreload] error provider={provider}: {message}",

                        flush=True,

                    )

            except Exception:

                pass



        # Track start time for diagnostics (keyed by generation).

        if not hasattr(self, "_map_preload_t0"):

            self._map_preload_t0 = {}

        self._map_preload_t0[generation] = _time.perf_counter()



        worker = MapPreloadWorker(

            ctx, list(gps_track), provider=provider, generation=generation,

            done_cb=_on_done, progress_cb=_on_progress,

        )

        self._map_preload_worker = worker

        worker.start()

        # Trigger full route tile prefetch in background (non-blocking)

        self._trigger_map_background_prefetch(reason="map_preload_start")



    def _trigger_map_background_prefetch(self, reason: str = "") -> None:

        """Project map preparation (prepare-on-load contract) for this change."""

        try:

            self._schedule_project_map_preparation(reason=reason)

        except Exception as exc:

            print(f"[PROJECT MAP PREPARE] request failed: {exc}", flush=True)



    def _map_preload_provider_switch(self, provider: str) -> None:

        """Re-run the preload for a different provider/style (Satellite).



        Same MapContext geometry — only the tile provider/cache namespace

        changes; the GPS/FIT data is NOT re-parsed (generation bumps so a

        stale previous job can never overwrite the new result).

        """

        ctx = self._ensure_map_context()

        snap = ctx.snapshot()

        if not snap["gps_track"] or snap["status"] in ("idle", "error"):

            return

        # ASCII-safe arrow: the U+2192 glyph is not encodable on the Windows

        # cp1250 console and would crash the provider switch before it starts.

        print(

            f"[MapPreload] provider {snap.get('provider')} -> {provider} "

            f"generation={ctx.generation_id + 1}",

            flush=True,

        )

        self._start_map_preload(snap["gps_track"], snap.get("gps_source") or "gps", provider=provider)

        self._trigger_map_background_prefetch(reason="provider_switch")



    def _load_single_clip_telemetry(self, video_path: Path, clip_idx: int = 0, total_clips: int = 1) -> tuple[dict, list]:

        """Wczytaj cache procesowany (.telemetry.npz) lub wygeneruj metadane dla jednego klipu."""

        t0 = _time.perf_counter()

        ffprobe_exe = getattr(self, "ffprobe_exe", None)

        if ffprobe_exe:

            from src.telemetry_dji import detect_camera_telemetry, load_dji_telemetry



            source = detect_camera_telemetry(video_path, ffprobe_exe)

            if source in ("dji_djmd", "insta360"):

                camera_label = "Insta360" if source == "insta360" else "DJI"

                clip_label = f"({clip_idx + 1}/{total_clips})"

                pct_clip_start = 30 + int(35 * (clip_idx / total_clips))

                pct_clip_end = 30 + int(35 * ((clip_idx + 1) / total_clips))

                clip_span = max(1, pct_clip_end - pct_clip_start)



                try:

                    self.signals.sig_progress.emit(

                        pct_clip_start,

                        f"Analiza {camera_label} {clip_label} — przygotowanie...",

                    )

                except Exception:

                    pass



                from src.media_probe_cache import probe_media_container
                metadata = probe_media_container(video_path, ffprobe_exe)

                dates = [

                    (stream.get("tags") or {}).get("creation_time")

                    for stream in metadata.get("streams", [])

                ]

                dates.append((metadata.get("format", {}).get("tags") or {}).get("creation_time"))

                creation = next((date for date in dates if date), None)

                if creation is None:

                    raise RuntimeError(f"{camera_label} clip has no absolute creation time: {video_path}")

                anchor = datetime.fromisoformat(creation.replace("Z", "+00:00"))



                stage_frac_map = {

                    "init": 0.05,

                    "parser_init": 0.20,

                    "telemetry": 0.70,

                    "normalized_imu": 0.80,

                    "convert": 0.90,

                    "cache_write": 0.95,

                    "done": 1.0,

                }



                def _dji_progress(stage: str, elapsed: float, msg: str) -> None:

                    frac = stage_frac_map.get(stage, 0.5)

                    p = pct_clip_start + int(frac * clip_span)

                    try:

                        self.signals.sig_progress.emit(

                            min(p, pct_clip_end - 1),

                            f"Analiza {camera_label} {clip_label} — {msg}",

                        )

                    except Exception:

                        pass



                cancel_evt = getattr(self, "_load_cancel_event", None)

                try:

                    fields = load_dji_telemetry(

                        video_path,

                        anchor,

                        progress_cb=_dji_progress,

                        cancel_event=cancel_evt,

                    )

                except Exception as exc:

                    print(f"[DJI LOAD] ERROR: Failed loading {camera_label} telemetry: {exc}", flush=True)

                    raise



                fields["_dji"] = True

                from src.mp4_edit_list import telemetry_lead_s
                first_frame = anchor + timedelta(seconds=telemetry_lead_s(video_path))
                fields["start_dt_utc"] = first_frame.astimezone(timezone.utc).replace(tzinfo=None)

                _profile_load_stage("dji_decode_ms", t0, video_path, len(fields["gyroscope_samples"]))

                return fields, []

            if source == "gopro_gpmf":

                print(f"[Telemetry] camera source: GoPro GPMF file={video_path.name}", flush=True)

        from src.telemetry_cache_manager import get_gpmf_json_path

        meta = get_gpmf_json_path(video_path)

        processed = read_processed_cache(video_path)

        if _processed_cache_has_payload(processed):

            print(

                f"[Telemetry Cache] PROCESSED HIT file="

                f"{processed_cache_path(video_path).name}",

                flush=True,

            )

            data, _ = _load_valid_gpmf_cache(video_path, meta)

            records = ensure_records_list(data) if data else []

            try:

                from src.telemetry_native_gpmf import is_native_gpmf_available

                cached_native_available = is_native_gpmf_available()

            except Exception:

                cached_native_available = False

            _print_gpmf_load_diagnostic(

                video_path,

                cache_hit=True,

                native_module_available=cached_native_available,

                native_parse_ok=False,

                channel_data=processed,

                fallback_reason="processed_cache",

                cache_load_ms=(_time.perf_counter() - t0) * 1000.0,

            )

            from src.project_load_log import is_load_logging_active, record_parser
            if is_load_logging_active():
                record_parser(
                    "GPMF",
                    "processed_cache(.telemetry.npz)",
                    samples=len(processed.get("gps_track") or ()),
                    detail=(
                        f"cache_hit=True native_avail={cached_native_available} "
                        f"acc={len(processed.get('accelerometer_samples') or ())} "
                        f"gyro={len(processed.get('gyroscope_samples') or ())}"
                    ),
                )

            _profile_load_stage("gpmf_decode_ms", t0, video_path, len(records))

            return processed, records



        pct_clip_start = 30 + int(35 * (clip_idx / total_clips))

        pct_clip_end = 30 + int(35 * ((clip_idx + 1) / total_clips))

        clip_span = max(1, pct_clip_end - pct_clip_start)

        native_data = None

        native_module_available = False

        native_parse_ok = False



        def _gpmf_subprogress(phase: str, done: int, tot: int) -> None:

            if phase == "extract":

                p = pct_clip_start + int(0.05 * clip_span)

                msg = f"Analiza GPMF ({clip_idx + 1}/{total_clips}) — ekstrakcja strumienia..."

            elif phase == "parse":

                ratio = (done / tot) if tot > 0 else 0.0

                p = pct_clip_start + int((0.10 + 0.40 * ratio) * clip_span)

                msg = f"Analiza GPMF ({clip_idx + 1}/{total_clips}) — parsowanie {done // 1024}/{tot // 1024} KB ({int(ratio * 100)}%)..."

            elif phase == "convert":

                ratio = (done / tot) if tot > 0 else 0.0

                p = pct_clip_start + int((0.50 + 0.30 * ratio) * clip_span)

                msg = tr('Analiza GPMF ({0}/{1}) — konwersja rekordów ({2}%)...', f'{clip_idx + 1}', f'{total_clips}', f'{int(ratio * 100)}')

            else:

                p = pct_clip_start + int(0.85 * clip_span)

                msg = f"Analiza GPMF ({clip_idx + 1}/{total_clips}) — {phase}..."

            try:

                self.signals.sig_progress.emit(min(p, pct_clip_end - 1), msg)

            except Exception:

                pass



        # 1b. Szybka ekstrakcja C++ GPMF bezpośrednio z MP4 (sc_h_gpmf_native)

        try:

            from src.telemetry_native_gpmf import (

                is_native_gpmf_available,

                extract_gpmf_native,

                populate_telemetry_from_native,

                missing_native_channels,

                native_channels_used,

                native_result_usable,

                extract_missing_gpmf_channels,

                merge_native_channel_data,

            )

            native_module_available = is_native_gpmf_available()

            if native_module_available:

                t_native = _time.perf_counter()

                try:

                    self.signals.sig_progress.emit(

                        pct_clip_start + int(0.2 * clip_span),

                        f"Natywna analiza GPMF C++ ({clip_idx + 1}/{total_clips})...",

                    )

                except Exception:

                    pass



                native_data = extract_gpmf_native(video_path)

                native_parse_ok = bool(native_data and native_data.get("success"))

                if native_result_usable(native_data) and not missing_native_channels(native_data):

                    from src.gui.telemetry_manager import TelemetryDataManager

                    from src.telemetry_extract import (

                        extract_speed_samples, extract_altitude_samples, extract_track_samples,

                        extract_iso_samples, extract_exposure_samples, extract_temperature_samples,

                        smooth_speed_samples, interpolate_value, extract_gps_track,

                        smooth_speed_values, extract_accelerometer_samples, extract_gyroscope_samples

                    )

                    temp_telem = TelemetryDataManager(

                        extract_speed_fn=getattr(self.telemetry, "_extract_speed", None) or extract_speed_samples,

                        extract_altitude_fn=getattr(self.telemetry, "_extract_altitude", None) or extract_altitude_samples,

                        extract_track_fn=getattr(self.telemetry, "_extract_track", None) or extract_track_samples,

                        extract_iso_fn=getattr(self.telemetry, "_extract_iso", None) or extract_iso_samples,

                        extract_exposure_fn=getattr(self.telemetry, "_extract_exposure", None) or extract_exposure_samples,

                        extract_temperature_fn=getattr(self.telemetry, "_extract_temperature", None) or extract_temperature_samples,

                        smooth_fn=getattr(self.telemetry, "_smooth_speed", None) or smooth_speed_samples,

                        interpolate_fn=getattr(self.telemetry, "_interpolate", None) or interpolate_value,

                        extract_gps_track_fn=getattr(self.telemetry, "_extract_gps_track", None) or extract_gps_track,

                        smooth_values_fn=getattr(self.telemetry, "_smooth_values", None) or smooth_speed_values,

                        extract_accelerometer_fn=getattr(self.telemetry, "_extract_accelerometer", None) or extract_accelerometer_samples,

                        extract_gyroscope_fn=getattr(self.telemetry, "_extract_gyroscope", None) or extract_gyroscope_samples,

                    )

                    populate_telemetry_from_native(video_path, native_data, temp_telem)

                    processed = write_processed_cache(video_path, temp_telem, return_processed=True)

                    if not isinstance(processed, dict):

                        processed = read_processed_cache(video_path)

                    if processed:

                        _profile_load_stage("gpmf_decode_ms", t0, video_path, len(native_data.get("gps_track", [])))

                        print(f"[GPMF] parser=NATIVE file={video_path.name}", flush=True)

                        print(f"[Telemetry Native] Extracted {video_path.name} in {(_time.perf_counter() - t_native)*1000.0:.1f}ms", flush=True)

                        _print_gpmf_load_diagnostic(

                            video_path,

                            cache_hit=False,

                            native_module_available=True,

                            native_parse_ok=True,

                            channel_data=processed,

                            native_channels=native_channels_used(native_data),

                            native_result_accepted=True,

                            fallback_reason="none",

                            parse_ms=(_time.perf_counter() - t_native) * 1000.0,

                        )

                        from src.project_load_log import is_load_logging_active, record_parser
                        if is_load_logging_active():
                            record_parser(
                                "GPMF",
                                "native_cpp(sc_h_gpmf_native)",
                                samples=len(processed.get("gps_track") or ()),
                                detail=(
                                    f"channels={','.join(native_channels_used(native_data)) or '-'} "
                                    f"acc={len(processed.get('accelerometer_samples') or ())} "
                                    f"gyro={len(processed.get('gyroscope_samples') or ())}"
                                ),
                            )

                        return processed, []

        except Exception as exc:

            print(f"[Telemetry Native] Fallback to legacy parser: {exc}", flush=True)

            # Keep the legacy path functional if the optional helper module

            # itself cannot be imported.

            native_result_usable = lambda _data: False

            native_channels_used = lambda _data: ()

            missing_native_channels = lambda _data: ()

            extract_missing_gpmf_channels = lambda _records, _missing: {}

            merge_native_channel_data = lambda data, _fallback: data



        # Sprawdź cache GPMF JSON

        data, cache_reason = _load_valid_gpmf_cache(video_path, meta)

        records = ensure_records_list(data) if data else None



        # Accept native data per channel. A single legacy pass supplies only

        # missing families; valid native ACC/GYRO/etc. are never re-parsed.

        if native_result_usable(native_data):

            missing = missing_native_channels(native_data)

            if missing and records:

                fallback_native = extract_missing_gpmf_channels(records, missing)

                native_data = merge_native_channel_data(native_data, fallback_native)

                print(

                    "[GPMF partial fallback] "

                    f"native={','.join(native_channels_used(native_data)) or '-'} "

                    f"fallback={','.join(k for k in missing if fallback_native.get(k)) or '-'}",

                    flush=True,

                )

            if not missing or native_channels_used(native_data):

                from src.gui.telemetry_manager import TelemetryDataManager

                temp_telem = TelemetryDataManager()

                populate_telemetry_from_native(video_path, native_data, temp_telem)

                temp_telem.records = records or []

                write_processed_cache(video_path, temp_telem)

                processed = read_processed_cache(video_path)

                if processed:

                    _profile_load_stage(

                        "gpmf_decode_ms", t0, video_path,

                        len(native_data.get("gps_track") or []),

                    )

                    _print_gpmf_load_diagnostic(

                        video_path,

                        cache_hit=False,

                        native_module_available=True,

                        native_parse_ok=True,

                        channel_data=processed,

                        native_channels=native_channels_used(native_data),

                        python_fallback_channels=tuple(

                            k for k in missing if k not in native_channels_used(native_data)

                        ),

                        native_result_accepted=True,

                        fallback_reason="partial_channels_only",

                        parse_ms=(_time.perf_counter() - t0) * 1000.0,

                    )

                    return processed, []

        if not records:

            # Generuj bezpośrednio z GPMF (FFmpeg) lub ExifTool (emergency fallback only)

            print(f"[GPMF] native parser failed -> ExifTool fallback ({video_path.name})", flush=True)

            t_extract = _time.perf_counter()

            data = None

            method = ""

            if _GPMF_AVAILABLE and self.ffmpeg_exe and self.ffprobe_exe:

                try:

                    data = gpmf_to_exiftool_json(

                        str(video_path), self.ffmpeg_exe, self.ffprobe_exe,

                        progress_cb=_gpmf_subprogress

                    )

                    if data:

                        method = "GPMF"

                except Exception as exc:

                    print(f"[GPMF] Błąd czytania {video_path.name}: {exc}", flush=True)

            if not data:

                exe = find_executable(str(self.exiftool_path), [str(self.base_dir / "exiftool.exe"), "exiftool.exe"])

                if exe:

                    _gpmf_subprogress("ExifTool", 0, 1)

                    from src.project_load_log import is_load_logging_active, record_mp4_open, record_subprocess
                    _act_et = is_load_logging_active()
                    _t_et_ns = _time.perf_counter_ns() if _act_et else 0
                    if _act_et:
                        record_mp4_open(video_path, "project_mixin._load_single_clip_telemetry", "exiftool_gpmf_fallback", parser="exiftool")

                    proc = subprocess.run([exe, "-ee", "-j", "-G3", str(video_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

                    if _act_et:
                        record_subprocess(
                            str(exe), "exiftool_gpmf_fallback",
                            (_time.perf_counter_ns() - _t_et_ns) / 1_000_000.0,
                            rc=proc.returncode, target=str(video_path), t_start_ns=_t_et_ns,
                        )

                    if proc.returncode == 0:

                        data = json.loads(proc.stdout)

                        method = "ExifTool"

            if data:

                flat = data[0] if isinstance(data, list) else data

                _write_gpmf_cache(meta, video_path, flat, method)

                records = ensure_records_list([flat])

                from src.project_load_log import is_load_logging_active, record_parser
                if is_load_logging_active():
                    record_parser(
                        "GPMF",
                        "ffmpeg+python(telemetry_gpmf_new)" if method == "GPMF" else f"{method}",
                        fallback_from="native_cpp",
                        fallback_reason="native_unavailable_or_rejected",
                        samples=len(records),
                    )

            _profile_load_stage("gpmf_extract_ms", t_extract, video_path)



        if records:

            from src.gui.telemetry_manager import TelemetryDataManager

            from src.telemetry_extract import (

                extract_speed_samples, extract_altitude_samples, extract_track_samples,

                extract_iso_samples, extract_exposure_samples, extract_temperature_samples,

                smooth_speed_samples, interpolate_value, extract_gps_track,

                smooth_speed_values, extract_accelerometer_samples, extract_gyroscope_samples

            )

            temp_telem = TelemetryDataManager(

                extract_speed_fn=getattr(self.telemetry, "_extract_speed", None) or extract_speed_samples,

                extract_altitude_fn=getattr(self.telemetry, "_extract_altitude", None) or extract_altitude_samples,

                extract_track_fn=getattr(self.telemetry, "_extract_track", None) or extract_track_samples,

                extract_iso_fn=getattr(self.telemetry, "_extract_iso", None) or extract_iso_samples,

                extract_exposure_fn=getattr(self.telemetry, "_extract_exposure", None) or extract_exposure_samples,

                extract_temperature_fn=getattr(self.telemetry, "_extract_temperature", None) or extract_temperature_samples,

                smooth_fn=getattr(self.telemetry, "_smooth_speed", None) or smooth_speed_samples,

                interpolate_fn=getattr(self.telemetry, "_interpolate", None) or interpolate_value,

                extract_gps_track_fn=getattr(self.telemetry, "_extract_gps_track", None) or extract_gps_track,

                smooth_values_fn=getattr(self.telemetry, "_smooth_values", None) or smooth_speed_values,

                extract_accelerometer_fn=getattr(self.telemetry, "_extract_accelerometer", None) or extract_accelerometer_samples,

                extract_gyroscope_fn=getattr(self.telemetry, "_extract_gyroscope", None) or extract_gyroscope_samples,

            )

            temp_telem.records = records

            flat_dict = data[0] if (data and isinstance(data, list)) else (data if isinstance(data, dict) else None)

            temp_telem.load_gpmf_from_exiftool(video_path, flat=flat_dict)



            def _records_subprogress(stage, done, tot, label):

                p = pct_clip_start + int(0.80 * clip_span)

                msg = f"Analiza GPMF ({clip_idx + 1}/{total_clips}) — {label or stage}..."

                try:

                    self.signals.sig_progress.emit(min(p, pct_clip_end - 1), msg)

                except Exception:

                    pass



            temp_telem.load_gpmf_records(records, profile_cb=_profile_gpmf_substage, progress_cb=_records_subprogress)

            temp_telem.load_gps_track(records, profile_cb=_profile_gpmf_substage)



            try:

                self.signals.sig_progress.emit(pct_clip_start + int(0.95 * clip_span), f"Analiza GPMF ({clip_idx + 1}/{total_clips}) — zapis cache...")

            except Exception:

                pass



            write_processed_cache(video_path, temp_telem)

            processed = read_processed_cache(video_path)

            if processed:

                _profile_load_stage("gpmf_decode_ms", t0, video_path, len(records))

                _print_gpmf_load_diagnostic(

                    video_path,

                    cache_hit=False,

                    native_module_available=native_module_available,

                    native_parse_ok=native_parse_ok,

                    channel_data=processed,

                    python_fallback_channels=_PROCESSED_TELEMETRY_FIELDS,

                    fallback_reason="native_unavailable_or_rejected",

                    parse_ms=(_time.perf_counter() - t0) * 1000.0,

                )

                return processed, records

            # Fallback when processed cache read failed but records were extracted

            fallback_fields = {

                "speed_samples": getattr(temp_telem, "speed_samples", []),

                "alt_samples": getattr(temp_telem, "alt_samples", []),

                "track_samples": getattr(temp_telem, "track_samples", []),

                "iso_samples": getattr(temp_telem, "iso_samples", []),

                "exposure_samples": getattr(temp_telem, "exposure_samples", []),

                "temperature_samples": getattr(temp_telem, "temperature_samples", []),

                "slope_samples": getattr(temp_telem, "slope_samples", []),

                "heading_samples": getattr(temp_telem, "heading_samples", []),

                "gps_track": getattr(temp_telem, "gps_track", []),

                "accelerometer_samples": getattr(temp_telem, "accelerometer_samples", []),

                "gyroscope_samples": getattr(temp_telem, "gyroscope_samples", []),

                "start_dt_utc": getattr(temp_telem, "start_dt_utc", None),

            }

            return fallback_fields, records



        return {}, records or []



    def _merge_clip_telemetry(self, fields: dict, records: list | None) -> None:

        """Połącz próbki telemetrii kolejnego klipu z self.telemetry."""

        if not fields:

            return

        self.telemetry.invalidate_compass()

        t0 = _time.perf_counter()

        # 1. Dystans kumulacyjny (track_samples)

        new_track = fields.get("track_samples") or []

        if new_track:

            last_dist = self.telemetry.track_samples[-1][1] if getattr(self.telemetry, "track_samples", None) else 0.0

            first_new = new_track[0][1] if new_track else 0.0

            offset = last_dist if first_new < last_dist - 10.0 else 0.0

            merged_track = [(t, d + offset) for t, d in new_track]

            if not self.telemetry.track_samples:

                self.telemetry.track_samples = list(merged_track)

            else:

                self.telemetry.track_samples.extend(merged_track)



        # 2. Serie próbek z czasem bezwzględnym

        sample_attrs = (

            "speed_samples", "alt_samples", "iso_samples", "exposure_samples",

            "temperature_samples", "slope_samples", "accelerometer_samples",

            "gyroscope_samples", "quaternion_samples", "heading_samples", "gps_track",

        )

        for attr in sample_attrs:

            incoming = fields.get(attr) or []

            if incoming:

                curr = getattr(self.telemetry, attr, None)

                if curr is None:

                    setattr(self.telemetry, attr, list(incoming))

                else:

                    curr.extend(incoming)

                    try:

                        # Cache-backed IMU series remain NumPy-backed after

                        # concatenation.  A generic ``key=lambda`` forces

                        # LazySampleList to create every datetime/tuple just

                        # to sort an already numeric timestamp column.

                        sort_by_timestamp = getattr(curr, "sort_by_timestamp", None)

                        if callable(sort_by_timestamp):

                            sort_by_timestamp()

                        else:

                            curr.sort(key=lambda x: x[0])

                    except Exception:

                        pass



        # 3. Rekordy

        if records:

            if self.telemetry.records is None:

                self.telemetry.records = list(records)

            else:

                self.telemetry.records.extend(records)



        # 4. Re-derive vector series (accel, gyro) after concatenation so

        # that scalar streams (accel_x_samples, gyro_x_samples, etc.), NumPy arrays,

        # and lean timelines cover all clips rather than freezing at clip 1.

        if getattr(self.telemetry, "accelerometer_samples", None):

            self.telemetry.accelerometer_array = getattr(self.telemetry.accelerometer_samples, "_arr", None)

            if hasattr(self.telemetry, "_set_vector_series"):

                self.telemetry._set_vector_series(self.telemetry.accelerometer_samples, "accel")

        if getattr(self.telemetry, "gyroscope_samples", None):

            self.telemetry.gyroscope_array = getattr(self.telemetry.gyroscope_samples, "_arr", None)

            if hasattr(self.telemetry, "_set_vector_series"):

                self.telemetry._set_vector_series(self.telemetry.gyroscope_samples, "gyro")

        # Camera attitude (DJI Action 4/5/6, Insta360): lean prefers this array over the samples.

        if fields.get("quaternion_samples") and hasattr(self.telemetry, "_rebuild_quaternion_array"):

            self.telemetry._rebuild_quaternion_array(fields.get("quaternion_array"))



        if hasattr(self.telemetry, "_lean_roll_cache"):

            self.telemetry._lean_roll_cache.clear()

        if hasattr(self.telemetry, "_raw_gyro_cache"):

            self.telemetry._raw_gyro_cache.clear()

        _profile_load_stage("telemetry_merge_ms", t0)



    def _load_or_generate_telemetry(self) -> None:

        """Wczytaj lub wygeneruj telemetrię dla wszystkich klipów projektu."""

        if not self.video_path:

            return

        load_start = _time.perf_counter()

        paths = getattr(self, "video_paths", None) or [self.video_path]

        total_clips = len(paths)

        print(f"[MultiFile Load] Rozpoczynanie wczytywania telemetrii dla {total_clips} klip(ów)...", flush=True)



        prep = self._hud_prep_current()

        for idx, p in enumerate(paths):

            if prep is not None and total_clips > 1:

                prep.progress("telemetry", idx, total_clips)

            pct_clip_start = 30 + int(35 * (idx / total_clips))

            self.signals.sig_progress.emit(pct_clip_start, f"Analiza telemetrii ({idx + 1}/{total_clips})...")

            t_clip_0 = _time.perf_counter()

            fields, records = self._load_single_clip_telemetry(p, clip_idx=idx, total_clips=total_clips)

            _profile_load_stage(f"clip_load_{idx + 1}_ms", t_clip_0, p, len(records) if records else 0)



            if idx == 0:

                if fields:

                    if fields.get("_dji"):

                        self.telemetry.load_dji_telemetry(fields)

                        self.telemetry.start_dt_utc = fields["start_dt_utc"]

                    else:

                        apply_processed_cache(self.telemetry, fields)

                self.telemetry.records = records or []

                from src.telemetry_cache_manager import get_gpmf_json_path

                self.meta_path = get_gpmf_json_path(p)

            else:

                self._merge_clip_telemetry(fields, records)



        if getattr(self.telemetry, "start_dt_utc", None) is None and self.ffprobe_exe and paths:

            try:

                from src.media_probe_cache import probe_media_container

                info = probe_media_container(paths[0], self.ffprobe_exe, timeout=5.0)

                ct = info.get("format", {}).get("tags", {}).get("creation_time")

                if ct:

                    from datetime import timezone as _tz

                    dt = datetime.fromisoformat(ct.replace("Z", "+00:00"))

                    self.telemetry.start_dt_utc = dt.astimezone(_tz.utc).replace(tzinfo=None)

                    print(f"[start_dt_utc] Fallback from video creation_time: {self.telemetry.start_dt_utc}", flush=True)

            except Exception as exc:

                print(f"[start_dt_utc] Fallback failed: {exc}", flush=True)



        self.signals.sig_progress.emit(70, "Metadane gotowe")



    def _generate_meta_json(self) -> None:

        """Generuje metadata JSON dla wideo (GPMF → ExifTool fallback)."""

        if not self.video_path:

            return



        self.signals.sig_progress.emit(45, "Generowanie metadanych...")



        def worker() -> None:

            try:

                data = None

                method = ""

                # Próbuj GPMF

                if _GPMF_AVAILABLE and self.ffmpeg_exe and self.ffprobe_exe:

                    try:

                        data = gpmf_to_exiftool_json(

                            str(self.video_paths[0]),

                            self.ffmpeg_exe, self.ffprobe_exe,

                        )

                        if data:

                            method = "GPMF"

                    except Exception:

                        pass



                # Fallback: ExifTool

                if not data:

                    exe = find_executable(

                        str(self.exiftool_path),

                        [str(self.base_dir / "exiftool.exe"), "exiftool.exe"],

                    )

                    if not exe:

                        raise RuntimeError("Nie znaleziono exiftool")

                    proc = subprocess.run(

                        [exe, "-ee", "-j", "-G3", str(self.video_paths[0])],

                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,

                        text=True,

                    )

                    if proc.returncode != 0:

                        raise RuntimeError(proc.stderr or "ExifTool error")

                    data = json.loads(proc.stdout)

                    method = "ExifTool"



                if data:

                    flat = data[0] if isinstance(data, list) else data

                    from src.telemetry_cache_manager import get_gpmf_json_path

                    json_path = get_gpmf_json_path(self.video_path)

                    _write_gpmf_cache(json_path, self.video_path, flat, method)

                    print(

                        f"[Telemetry Cache] REGENERATED file={json_path.name}",

                        flush=True,

                    )

                    self.meta_path = json_path



                    records = ensure_records_list([flat])

                    self.telemetry.records = records

                    self.telemetry.load_gpmf_from_exiftool(self.video_path)

                    self.telemetry.load_gpmf_records(records)

                    self.telemetry.load_gps_track(records)



                    # Ponownie odkryj strumienie danych i odśwież UI

                    streams = self._discover_data_streams()

                    self.signals.sig_data_streams_ready.emit(streams)



                self.signals.sig_progress.emit(70, "Metadane gotowe")



            except Exception as e:

                self.signals.sig_error.emit(tr('Błąd generowania metadanych: {0}', f'{e}'))



        threading.Thread(target=worker, daemon=True).start()



    def detach_activity_telemetry(self, video_paths: list[str]) -> None:

        """User removed the FIT/GPX ("×"): rebuild the project without it.



        The FIT/GPX file on disk, the MP4 and its GPMF cache are untouched.

        The FIT/GPX-derived streams are dropped and the project goes through

        LOAD -> PREPARE again from the remaining (camera) sources, so sync,

        Lean, compass, HUD data and READY are all recomputed; the new load

        generation and activity epoch reject every late worker result.

        """

        # Defend the controller too: a queued/direct detach signal must never

        # supersede the project owned by an export or its finalization worker.

        render_state = getattr(self, "_render_latest_state", None)

        if str(getattr(render_state, "state", "")).lower() in {

            "running", "rendering", "preparing", "waiting_ready", "finalizing", "cancelling",

        }:

            return

        worker = getattr(self, "render_worker_thread", None)

        if worker is not None and worker.is_alive():

            return

        loading = bool(getattr(self, "_project_loading", False))

        project_paths = getattr(self, "_loading_video_paths", None) if loading else None

        if not project_paths:

            project_paths = [str(p) for p in getattr(self, "video_paths", []) or []]

        if not project_paths or not _same_video_paths(video_paths, project_paths):

            return  # the project holds other videos (or none): nothing attached

        had_activity = bool(getattr(self, "fit_path", None) or getattr(self, "gpx_path", None))

        print(f"[ActivityDetach] user detached FIT/GPX loading={loading} "

              f"had_activity={had_activity} videos={len(project_paths)}", flush=True)

        self._activity_detached_paths = [str(p) for p in project_paths]

        self.telemetry.detach_activity()

        self.fit_path = None

        self.gpx_path = None

        self.fit_ext_fields = []

        if hasattr(self, "_reset_telemetry_sync_for_load"):

            self._reset_telemetry_sync_for_load()

            self._publish_sync_state()

        self._on_files_selected([str(p) for p in project_paths], "", "")



    def late_attach_telemetry(self, telem_path: str) -> None:

        """Późne podłączenie telemetrii (late-attach) po zakończeniu preflightu."""

        if not getattr(self, "video_path", None):

            return

        if _same_video_paths(getattr(self, "video_paths", []), getattr(self, "_activity_detached_paths", [])):

            print(f"[ActivityDetach] late attach ignored (user detached): {telem_path}", flush=True)

            return

        

        from pathlib import Path

        ext = Path(telem_path).suffix.lower()

        if ext == ".fit" and (not getattr(self, "fit_path", None) or Path(telem_path) != getattr(self, "fit_path", None)):

            fit_loaded = self.telemetry.load_fit(

                self.video_path, getattr(self.telemetry, "start_dt_utc", None),

                manual_path=Path(telem_path)

            )

            if fit_loaded:

                self.fit_path = Path(telem_path)

                if hasattr(self, "_clear_caches"):

                    self._clear_caches(clear_telemetry=True)

                compass_active = is_compass_active(self.layout)
                compass_cfg = (self.layout or {}).get("indicators", {}).get("compass", {})

                if (getattr(self, "project_ready", False) and not getattr(self, "_project_loading", False)
                        and not getattr(self, "_hud_load_pending", False)):
                    # P10.57D: the project is already ready, so no callback
                    # reaches this tracker through _hud_prep_current(); a
                    # published active snapshot would never be finished.
                    from src.gui.hud_preparation import HudPreparation
                    prep = HudPreparation(getattr(self, "_project_load_generation", 0), lambda _snap: None)
                    prep.close()
                else:
                    prep = self._hud_prep_begin(getattr(self, "_project_load_generation", 0), ("fit_sync",))

                prep.start("fit_sync")

                self._hud_prep_layout_stages(prep, compass_pending=compass_active)

                prep.add("hud_frame")

                if hasattr(self, "_restore_telemetry_sync_for_project"):

                    self._restore_telemetry_sync_for_project()

                prep.finish("fit_sync")

                if getattr(self.telemetry, "fit_data", None):

                    fit_keys = self.telemetry.register_fit_fields(

                        self.layout, BUILTIN_FIELDS,

                    )

                    self.fit_ext_fields = list(fit_keys)

                    if not getattr(self.telemetry, "speed_samples", None) and not getattr(self.telemetry, "records", None):

                        self.telemetry.auto_switch_source(self.layout, "fit")

                from src.indicators.availability import compute_indicator_availability, log_indicator_availability

                avail = compute_indicator_availability(self.layout, telemetry=self.telemetry)

                self.layout["_indicator_availability"] = {k: v[0] for k, v in avail.items()}

                log_indicator_availability(avail)

                if self._project_map_gps_track():

                    map_provider = _map_provider_from_layout(self.layout) if hasattr(self, "layout") else "light_all"

                    track, source = self.telemetry.resolve_gps_track(self.layout.get('indicators', {}).get('track_map', {}).get('gps_source', 'auto'))

                    self._start_map_preload(track, source=source, provider=map_provider)

                if compass_active:

                    prep.start("compass")

                    self.telemetry.invalidate_compass()

                    self.telemetry.request_compass_preparation(compass_cfg, self.signals.sig_compass_prepared.emit)

                streams = self._discover_data_streams()

                self.signals.sig_data_streams_ready.emit(streams)

                prep.start("hud_frame")

                self._hud_prep_watch_map(prep)

                self.refresh_preview_geometry_and_hud()

        elif ext == ".gpx" and (not getattr(self, "gpx_path", None) or Path(telem_path) != getattr(self, "gpx_path", None)):

            gpx_loaded = self.telemetry.load_gpx(

                self.video_path, getattr(self.telemetry, "start_dt_utc", None),

                manual_path=Path(telem_path)

            )

            if gpx_loaded:

                self.gpx_path = Path(telem_path)

                if hasattr(self, "_clear_caches"):

                    self._clear_caches(clear_telemetry=True)

                if hasattr(self, "_restore_telemetry_sync_for_project"):

                    self._restore_telemetry_sync_for_project()

                from src.indicators.availability import compute_indicator_availability, log_indicator_availability

                avail = compute_indicator_availability(self.layout, telemetry=self.telemetry)

                self.layout["_indicator_availability"] = {k: v[0] for k, v in avail.items()}

                log_indicator_availability(avail)

                if self._project_map_gps_track():

                    map_provider = _map_provider_from_layout(self.layout) if hasattr(self, "layout") else "light_all"

                    track, source = self.telemetry.resolve_gps_track(self.layout.get('indicators', {}).get('track_map', {}).get('gps_source', 'auto'))

                    self._start_map_preload(track, source=source, provider=map_provider)

                streams = self._discover_data_streams()

                self.signals.sig_data_streams_ready.emit(streams)

                self.refresh_preview_geometry_and_hud()

