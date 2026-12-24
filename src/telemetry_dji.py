"""DJI and Insta360 camera IMU adapter for AdrianEddy/telemetry-parser.

Only camera motion enters SportCamHUD here. FIT/GPX remain responsible for GPS,
speed, altitude and other activity streams.  Insta360 clips (recognised by
their MP4 trailer, see ``src.telemetry_insta360``) share this worker, cache and
loader; their cache file is ``insta360_imu.npz``.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.machinery
import json
import math
import os
import queue
import re
import struct
import subprocess
import sys
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import numpy as np

from src.process_lifecycle import RenderProcessRegistry
from src.telemetry_cache_manager import get_media_cache_dir
from src import telemetry_dji_ac20x as ac20x
from src import telemetry_insta360 as insta360


from src.runtime_paths import get_telemetry_parser_dir

UPSTREAM_COMMIT = "d45ebf2afce85fa691838fd32b3da8ae2fcac773"
# 2: parser build and ac20x decoder version in the identity, the ac20x
#    (Osmo Action 4/5/6) decoder, camera exposure series, channel counts.
DJI_CACHE_SCHEMA = 2
DJI_RUNTIME = get_telemetry_parser_dir()
# Quaternion as written by dvtm_ac20x: (w, x, y, z), body -> world, world z
# down (specific force at rest maps to (0, 0, -1)). Verified on two Action 6
# rides against GPS course (Raporty/RAPORT_DJI_ACTION6_TELEMETRY_FIX.md).
AC20X_QUATERNION_FRAME = "dji_ac20x_body_to_world_z_down"
_SCHEMA_PATTERN = re.compile(rb"dvtm_[a-z0-9_]+\.proto", re.IGNORECASE)
_parser_build_cache: dict[str, str] = {}


def _ffprobe_streams(path: Path | str, ffprobe_exe: str, timeout: float | None = None) -> tuple[list[dict], dict]:
    from src.media_probe_cache import is_unpatched_subprocess, probe_media_container
    if is_unpatched_subprocess(subprocess) and Path(str(path)).is_file():
        data = probe_media_container(path, ffprobe_exe, timeout=timeout)
        return data.get("streams", []), (data.get("format") or {}).get("tags") or {}
    from src.project_load_log import is_load_logging_active, record_mp4_open, record_subprocess, load_span
    _active = is_load_logging_active()
    _t0_ns = time.perf_counter_ns() if _active else 0
    if _active:
        record_mp4_open(path, "telemetry_dji._ffprobe_streams", "detect_camera_telemetry", parser="ffprobe")
    with load_span("MP4", "detect_camera_telemetry_ffprobe", file=Path(str(path)).name):
        proc = subprocess.run(
            [ffprobe_exe, "-v", "error", "-show_entries",
             "stream=index,codec_type,codec_tag_string:stream_tags:format_tags=encoder",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=timeout, check=True,
        )
    if _active:
        record_subprocess(
            str(ffprobe_exe), "detect_camera_telemetry",
            (time.perf_counter_ns() - _t0_ns) / 1_000_000.0,
            rc=proc.returncode, target=str(path), t_start_ns=_t0_ns,
        )
    data = json.loads(proc.stdout or "{}")
    return data.get("streams", []), (data.get("format") or {}).get("tags") or {}


def _classify_streams(streams: list[dict], format_tags: dict) -> str | None:
    """One rule for load detection and capability probing.

    GPMF wins by its codec tag. DJI is identified by the ``djmd`` sample
    entry; a data track whose handler names metadata counts only when the
    container encoder also names DJI (handler text varies by model and
    firmware: "CAM meta" on Osmo Action 6, "DJI meta" on drones).
    """
    for stream in streams:
        if str(stream.get("codec_tag_string", "")).lower() == "gpmd":
            return "gopro_gpmf"
    encoder = str(format_tags.get("encoder", "")).lower()
    for stream in streams:
        tag = str(stream.get("codec_tag_string", "")).lower()
        handler = str((stream.get("tags") or {}).get("handler_name", "")).lower()
        if tag == "djmd":
            return "dji_djmd"
        if stream.get("codec_type") == "data" and "meta" in handler and "dji" in encoder:
            return "dji_djmd"
    return None


def detect_camera_telemetry(path: Path | str, ffprobe_exe: str) -> str | None:
    """Use MP4 stream tags, never the camera filename."""
    print("[DJI LOAD] stage=detect start", flush=True)
    t0 = time.perf_counter()
    streams, format_tags = _ffprobe_streams(path, ffprobe_exe)
    detected = _classify_streams(streams, format_tags)
    if detected is None and insta360.has_insta360_trailer(path):
        # Insta360 writes no telemetry track: the trailer magic is the content mark.
        detected = "insta360"

    detect_ms = (time.perf_counter() - t0) * 1000.0
    print(f"[DJI LOAD] stage=detect end wall_time={detect_ms:.1f}ms source={detected}", flush=True)
    return detected


def detect_dji_schema(path: Path | str) -> str | None:
    """Protobuf schema named by the clip header (e.g. ``dvtm_ac206``).

    Reads the first ``djmd`` sample through the MP4 sample table; falls back
    to a bounded 2 MiB header window when the table cannot be read.
    """
    try:
        name = ac20x.read_header(path).get("proto_file_name")
        if name:
            return str(name).strip().lower().removesuffix(".proto")
    except (OSError, ValueError, IndexError, struct.error):
        pass
    try:
        with Path(path).open("rb") as source_file:
            match = _SCHEMA_PATTERN.search(source_file.read(2 * 1024 * 1024))
        if match:
            return match.group(0).decode("ascii").lower().removesuffix(".proto")
    except OSError:
        pass
    return None


def parser_build_id() -> str:
    """SHA-256 of the bundled native parser; a rebuilt binary invalidates caches."""
    cached = _parser_build_cache.get("id")
    if cached is not None:
        return cached
    digest = "unavailable"
    for runtime in (DJI_RUNTIME, Path(__file__).resolve().parents[1] / "runtime" / "telemetry_parser"):
        package = runtime / "telemetry_parser"
        binaries = sorted(package.glob("telemetry_parser*.pyd")) + sorted(package.glob("telemetry_parser*.so"))
        if binaries:
            h = hashlib.sha256()
            with binaries[0].open("rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
            digest = h.hexdigest()
            break
    _parser_build_cache["id"] = digest
    return digest


def _channel_counts(data: dict[str, Any]) -> dict[str, int]:
    counts = {name: int(len(data.get(key, ()))) for name, key in (
        ("gyro", "gyro"), ("accel", "accel"), ("quaternion", "quaternion"),
        ("iso", "iso"), ("shutter", "shutter_s"),
        ("color_temperature", "color_temperature_k"), ("gps", "gps"),
    )}
    if "camera_gps_abs" in data:
        counts["camera_gps"] = int(len(data["camera_gps_abs"]))
    return counts


def _parser_module() -> Any:
    suffixes = importlib.machinery.EXTENSION_SUFFIXES
    runtime_candidates = [
        DJI_RUNTIME,
        Path(__file__).resolve().parents[1] / "runtime" / "telemetry_parser",
    ]
    checked: set[Path] = set()
    import_errors: list[str] = []
    for runtime in runtime_candidates:
        runtime = runtime.resolve()
        if runtime in checked:
            continue
        checked.add(runtime)
        package = runtime / "telemetry_parser"
        compatible = any(any(package.glob(f"telemetry_parser{suffix}")) for suffix in suffixes)
        if not compatible:
            continue
        if str(runtime) not in sys.path:
            sys.path.insert(0, str(runtime))
        try:
            module = importlib.import_module("telemetry_parser")
            module_path = Path(module.__file__).resolve()
            if not module_path.is_relative_to(runtime):
                raise RuntimeError("DJI telemetry parser was loaded outside the bundled runtime")
            return module
        except (ImportError, RuntimeError) as exc:
            import_errors.append(str(exc))
            sys.modules.pop("telemetry_parser", None)

    detail = f": {'; '.join(import_errors)}" if import_errors else ""
    raise RuntimeError(
        f"DJI telemetry parser is unavailable for Python {sys.version_info.major}.{sys.version_info.minor}; "
        f"checked: {', '.join(str(path) for path in checked)}{detail}"
    )


_default_parser_module = _parser_module


def _is_insta360(source: Path) -> bool:
    return insta360.has_insta360_trailer(source)


def _cache_path(source: Path) -> Path:
    name = "insta360_imu.npz" if _is_insta360(source) else "dji_imu.npz"
    return get_media_cache_dir(source) / name


def _cleanup_temp_cache(source: Path) -> None:
    """Safely remove leftover temporary cache files for this source."""
    try:
        parent = _cache_path(source).parent
        if parent.is_dir():
            for tmp in parent.glob("dji_imu_*.tmp.npz"):
                try:
                    tmp.unlink(missing_ok=True)
                except Exception:
                    pass
    except Exception:
        pass


def _identity(source: Path) -> dict[str, Any]:
    stat = source.stat()
    identity = {
        "schema": DJI_CACHE_SCHEMA,
        "upstream_commit": UPSTREAM_COMMIT,
        "parser_build": parser_build_id(),
        "ac20x_decoder": ac20x.DECODER_VERSION,
        "path": str(source.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }
    if _is_insta360(source):
        identity["insta360_decoder"] = insta360.DECODER_VERSION
    return identity


def _read_cache(source: Path) -> dict[str, Any] | None:
    path = _cache_path(source)
    if not path.is_file():
        return None
    try:
        with np.load(path, allow_pickle=False) as archive:
            meta = json.loads(archive["meta"].tobytes().decode("utf-8"))
            if any(meta.get(k) != v for k, v in _identity(source).items()):
                return None
            files = set(archive.files)
            empty = np.empty((0, 2), dtype=np.float64)
            return {
                "gyro": archive["gyro"], "accel": archive["accel"],
                "quaternion": archive["quaternion"],
                "iso": archive["iso"] if "iso" in files else empty,
                "shutter_s": archive["shutter_s"] if "shutter_s" in files else empty,
                "color_temperature_k": (archive["color_temperature_k"]
                                        if "color_temperature_k" in files else empty),
                "gps": archive["gps"] if "gps" in files else np.empty((0, 4), dtype=np.float64),
                **({"camera_gps_abs": archive["camera_gps_abs"]} if "camera_gps_abs" in files else {}),
                "quaternion_frame": meta.get("quaternion_frame"),
                "channel_counts": meta.get("channel_counts") or {},
                "decoder": meta.get("decoder"),
                "camera": meta.get("camera"), "model": meta.get("model"),
                "camera_metadata": meta.get("camera_metadata") or {},
                "schema_name": meta.get("schema_name") or meta.get("dji_schema"),
                "schema": meta.get("dji_schema") or meta.get("schema_name"),
                "channels": meta.get("channels") or [],
                "has_useful_telemetry": meta.get("has_useful_telemetry"),
                "cache_hit": True,
            }
    except (OSError, ValueError, KeyError, TypeError, EOFError, zipfile.BadZipFile):
        return None  # damaged cache: decode the file again


def _write_cache(source: Path, data: dict[str, Any], cache_path: Path | None = None) -> Path:
    path = cache_path or _cache_path(source)
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        **_identity(source),
        "camera": data["camera"], "model": data["model"],
        "camera_metadata": data["camera_metadata"],
        "schema_name": data.get("schema_name"),
        "dji_schema": data.get("schema") or data.get("schema_name"),
        "channels": data.get("channels", []),
        "channel_counts": _channel_counts(data),
        "has_useful_telemetry": data.get("has_useful_telemetry"),
        "quaternion_frame": data.get("quaternion_frame"),
        "decoder": data.get("decoder"),
    }
    empty = np.empty((0, 2), dtype=np.float64)
    temporary = path.with_name(f"dji_imu_{os.getpid()}_{time.time_ns()}.tmp.npz")
    try:
        np.savez_compressed(
            temporary,
            gyro=data["gyro"], accel=data["accel"],
            quaternion=data["quaternion"],
            iso=data.get("iso", empty), shutter_s=data.get("shutter_s", empty),
            color_temperature_k=data.get("color_temperature_k", empty),
            gps=data.get("gps", np.empty((0, 4), dtype=np.float64)),
            **({"camera_gps_abs": data["camera_gps_abs"]} if "camera_gps_abs" in data else {}),
            meta=np.frombuffer(json.dumps(meta, default=str).encode("utf-8"), dtype=np.uint8),
        )
        os.replace(temporary, path)
        return path
    finally:
        temporary.unlink(missing_ok=True)


def _write_capability_cache(source: Path | str, schema: str) -> Path:
    """Cache a capability result in the normal, source-identity-bound DJI cache.

    ``dvtm_ac103`` is the Action 2 metadata-only protocol used by the bundled
    parser; it carries camera metadata but no normalized IMU samples. Unknown
    schemas are never cached as negative, since that could discard useful data.
    """
    source_path = Path(source)
    normalized = str(schema or "").strip().lower().removesuffix(".proto")
    if normalized != "dvtm_ac103":
        raise ValueError(f"Cannot cache negative DJI capability for unknown schema: {schema!r}")
    return _write_cache(source_path, {
        "gyro": np.empty((0, 4), dtype=np.float64),
        "accel": np.empty((0, 4), dtype=np.float64),
        "quaternion": np.empty((0, 5), dtype=np.float64),
        "camera": "DJI", "model": None, "camera_metadata": {"proto": "dvtm_ac103.proto"},
        "schema_name": normalized, "schema": normalized,
        "channels": [], "has_useful_telemetry": False, "decoder": "telemetry_parser",
    })


def probe_dji_telemetry_capabilities(source: Path | str, ffprobe_exe: str = "ffprobe") -> dict[str, Any]:
    """Lightly inspect MP4 stream metadata and cache only known no-IMU schemas.

    The probe does not parse camera payloads. A known metadata-only DJI schema
    can safely skip the expensive native parser; unknown DJMD remains unknown
    and is parsed normally so FIT and possible camera channels are preserved.
    ``dvtm_ac203/204/206`` (Osmo Action 4/5/6) carry accelerometer and
    attitude samples and are never treated like ``dvtm_ac103``.
    """
    path = Path(source)
    cached = _read_cache(path) if path.is_file() else None
    if cached is not None and cached.get("has_useful_telemetry") is not None:
        return {
            "is_dji": cached.get("camera") == "DJI",
            "schema": cached.get("schema_name"),
            "has_useful_telemetry": bool(cached["has_useful_telemetry"]),
            "channels": list(cached.get("channels") or []),
            "channel_counts": dict(cached.get("channel_counts") or {}),
            "decoder": cached.get("decoder"), "cache_hit": True,
        }

    result = {"is_dji": False, "schema": None, "has_useful_telemetry": None,
              "channels": [], "channel_counts": {}, "decoder": None, "cache_hit": False}
    try:
        streams, format_tags = _ffprobe_streams(path, ffprobe_exe, timeout=2.0)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return result

    is_dji = _classify_streams(streams, format_tags) == "dji_djmd"
    # The schema name lives in the first djmd sample, not in stream tags.
    schema = detect_dji_schema(path) if is_dji else None
    result["is_dji"] = is_dji
    result["schema"] = schema
    if schema == "dvtm_ac103":
        # This protocol is metadata-only in the parser contract. No motion
        # channel is inferred for other DJI cameras or unknown schemas.
        result["has_useful_telemetry"] = False
        result["decoder"] = "telemetry_parser"
        if path.is_file():
            try:
                _write_capability_cache(path, schema)
            except (OSError, ValueError):
                pass
    elif ac20x.is_supported_schema(schema):
        # Availability is decided only by the decoded sample counts.
        result["decoder"] = "ac20x"
    return result


def _quaternions(groups: list[Any]) -> np.ndarray:
    rows: list[tuple[float, float, float, float, float]] = []
    for group in groups:
        if not isinstance(group, dict):
            continue
        quat_group = group.get("Quaternion") or {}
        samples = quat_group.get("Data") or quat_group.get("Quaternion data") or []
        for sample in samples if isinstance(samples, list) else []:
            if not isinstance(sample, dict):
                continue
            value = sample.get("v") or sample.get("value") or {}
            if isinstance(value, dict):
                components = [value.get(k) for k in ("w", "x", "y", "z")]
            elif isinstance(value, (list, tuple)) and len(value) == 4:
                components = list(value)
            else:
                continue
            stamp = sample.get("t", sample.get("timestamp"))
            if stamp is None or any(v is None for v in components):
                continue
            rows.append((float(stamp), *(float(v) for v in components)))
    return np.asarray(rows, dtype=np.float64).reshape(-1, 5)


def _data_from_parser(parser: Any, groups: list[Any], imu: list[Any]) -> dict[str, Any]:
    """Canonical arrays from telemetry-parser output (non-ac20x DJI schemas)."""
    gyro_rows = []
    accel_rows = []
    for sample in imu:
        if not isinstance(sample, dict):
            continue
        stamp = float(sample["timestamp_ms"]) / 1000.0
        gyro = sample.get("gyro")
        accel = sample.get("accl")
        if gyro is not None and len(gyro) == 3:
            gyro_rows.append((stamp, *(math.radians(float(v)) for v in gyro)))
        if accel is not None and len(accel) == 3:
            accel_rows.append((stamp, *(float(v) for v in accel)))
    metadata = {}
    for group in groups:
        if isinstance(group, dict):
            metadata = (group.get("Default") or {}).get("Metadata") or {}
            if metadata:
                break
    header = metadata.get("clip_meta_header") or {}
    schema_name = str(header.get("proto_file_name") or "").removesuffix(".proto") or None
    quaternion_rows = _quaternions(groups)
    channels = [
        name for name, rows in (
            ("gyro", gyro_rows), ("accel", accel_rows),
            ("quaternion", quaternion_rows),
        ) if len(rows) > 0
    ]
    return {
        "gyro": np.asarray(gyro_rows, dtype=np.float64).reshape(-1, 4),
        "accel": np.asarray(accel_rows, dtype=np.float64).reshape(-1, 4),
        "quaternion": quaternion_rows,
        "camera": parser.camera, "model": parser.model,
        "camera_metadata": metadata, "cache_hit": False,
        "schema_name": schema_name,
        "channels": channels,
        "has_useful_telemetry": bool(channels),
        # telemetry-parser rotates DJI attitude for Gyroflow; not the ac20x frame.
        "quaternion_frame": "telemetry_parser_gyroflow" if len(quaternion_rows) else None,
        "decoder": "telemetry_parser",
    }


def _data_from_ac20x(source: Path, schema: str, cancel_check: Callable[[], bool] | None = None) -> dict[str, Any]:
    """Canonical arrays from the djmd-only Osmo Action 4/5/6 decoder."""
    decoded = ac20x.parse_ac20x(source, cancel_check=cancel_check)
    header = decoded["header"]
    product = str(header.get("product_name") or "")
    shutter = decoded["shutter_s"]
    metadata = {
        "clip_meta_header": {k: header.get(k) for k in (
            "proto_file_name", "library_proto_version", "product_proto_version",
            "product_firmware_version", "product_name")},
        "video_fps": header.get("video_fps"),
        "eis_status": header.get("eis_status"),
        "djmd_samples": decoded["sample_count"],
        "djmd_frames": decoded["frame_count"],
        "djmd_skipped": decoded["skipped_samples"],
        "gps_status_counts": {str(k): v for k, v in decoded["gps_status_counts"].items()},
        "units": {"accel": "m/s^2 (camera g x 9.80665)", "quaternion": "unitless w,x,y,z",
                  "iso": "ISO", "shutter_s": "s", "color_temperature_k": "K",
                  "gps": "deg, deg, m", "time": "s from first frame_timestamp (us clock)"},
        "origin": f"djmd {schema} decoded by src.telemetry_dji_ac20x v{ac20x.DECODER_VERSION}",
    }
    data = {
        "gyro": np.empty((0, 4), dtype=np.float64),  # not present in dvtm_ac20x
        "accel": decoded["accel"],
        "quaternion": decoded["quaternion"],
        "iso": decoded["iso"],
        "shutter_s": shutter,
        "color_temperature_k": decoded["color_temperature_k"],
        "gps": decoded["gps"],
        "camera": "DJI",
        "model": product.replace("DJI ", "") or None,
        "camera_metadata": metadata, "cache_hit": False,
        "schema_name": schema,
        "quaternion_frame": AC20X_QUATERNION_FRAME if len(decoded["quaternion"]) else None,
        "decoder": "ac20x",
    }
    data["channels"] = [name for name, key in (
        ("gyro", "gyro"), ("accel", "accel"), ("quaternion", "quaternion"),
        ("iso", "iso"), ("shutter", "shutter_s"), ("color_temperature", "color_temperature_k"),
        ("gps", "gps")) if len(data[key])]
    data["has_useful_telemetry"] = bool(len(data["accel"]) or len(data["quaternion"]))
    return data


def parse_dji_source(
    source: Path,
    stage_cb: Callable[[str, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Parse one DJI clip in-process (worker process or unit tests).

    ``stage_cb(stage, "start"|"end")`` reports the worker stages.
    """
    def stage(name: str, edge: str) -> None:
        if stage_cb is not None:
            stage_cb(name, edge)

    if insta360.has_insta360_trailer(source):
        return insta360.parse_insta360(
            source, _parser_module(), stage_cb=stage_cb, cancel_check=cancel_check,
        )

    timings: dict[str, float] = {}
    t0 = time.perf_counter()
    schema = detect_dji_schema(source)
    timings["schema_detect_ms"] = (time.perf_counter() - t0) * 1000.0
    if ac20x.is_supported_schema(schema):
        stage("telemetry", "start")
        t0 = time.perf_counter()
        data = _data_from_ac20x(source, str(schema).removesuffix(".proto"), cancel_check)
        timings["ac20x_decode_ms"] = (time.perf_counter() - t0) * 1000.0
        stage("telemetry", "end")
        data["_timings_ms"] = timings
        return data

    stage("parser_init", "start")
    t0 = time.perf_counter()
    parser = _parser_module().Parser(str(source))
    timings["parser_init_ms"] = (time.perf_counter() - t0) * 1000.0
    stage("parser_init", "end")
    if parser.camera != "DJI":
        raise RuntimeError(f"Expected DJI metadata, parser reported {parser.camera!r}")

    stage("telemetry", "start")
    t0 = time.perf_counter()
    groups = parser.telemetry()
    timings["telemetry_ms"] = (time.perf_counter() - t0) * 1000.0
    stage("telemetry", "end")

    stage("normalized_imu", "start")
    t0 = time.perf_counter()
    imu = parser.normalized_imu()
    timings["normalized_imu_ms"] = (time.perf_counter() - t0) * 1000.0
    stage("normalized_imu", "end")

    stage("convert", "start")
    t0 = time.perf_counter()
    data = _data_from_parser(parser, groups, imu)
    timings["convert_ms"] = (time.perf_counter() - t0) * 1000.0
    stage("convert", "end")
    data["_timings_ms"] = timings
    return data


def _parse(source: Path) -> dict[str, Any]:
    """In-process parsing (used by worker process or unit tests)."""
    return parse_dji_source(source)


def spawn_dji_worker(
    video_path: Path | str,
    cache_path: Path | str | None = None,
    progress_cb: Callable[[str, float, str], None] | None = None,
    cancel_event: Any = None,
    timeout_s: float = 300.0,
) -> dict[str, Any]:
    """Execute heavy DJI telemetry parsing in an isolated worker process.

    This ensures the Qt GUI process is NEVER blocked by native telemetry-parser
    code holding the Python GIL.
    """
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("DJI parsing was cancelled by user")

    video_path = Path(video_path).resolve()
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--dji-worker", "--video", str(video_path)]
    else:
        worker_script = Path(__file__).resolve().parent / "telemetry_dji_worker.py"
        cmd = [sys.executable, str(worker_script), "--video", str(video_path)]
    if cache_path:
        cmd.extend(["--cache-path", str(cache_path)])

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    RenderProcessRegistry.get_instance().register(proc, "dji_worker")

    line_queue: queue.Queue[str | None] = queue.Queue()

    def _reader(pipe: Any) -> None:
        try:
            for line in iter(pipe.readline, ""):
                line_queue.put(line)
        except Exception:
            pass
        finally:
            line_queue.put(None)

    reader_thread = threading.Thread(target=_reader, args=(proc.stdout,), daemon=True)
    reader_thread.start()

    started_at = time.monotonic()
    last_activity_time = time.monotonic()
    current_stage = "parser_init"
    stage_desc_map = {
        "init": "przygotowanie...",
        "parser_init": "odczyt telemetrii...",
        "telemetry": "przetwarzanie telemetrii...",
        "normalized_imu": "przetwarzanie IMU...",
        "convert": "konwersja kwaternionów...",
        "cache_write": "zapis cache...",
        "done": "zakończono",
    }
    last_ui_update = 0.0

    def _terminate_worker(p: subprocess.Popen) -> None:
        try:
            p.terminate()
            p.wait(timeout=1.5)
        except Exception:
            try:
                p.kill()
                p.wait(timeout=1.0)
            except Exception:
                pass

    try:
        while proc.poll() is None:
            # 1. User cancellation
            if cancel_event is not None and cancel_event.is_set():
                print(f"[DJI WORKER] Cancellation requested, terminating worker pid={proc.pid}", flush=True)
                _terminate_worker(proc)
                _cleanup_temp_cache(video_path)
                raise RuntimeError("DJI parsing was cancelled by user")

            # 2. Watchdog timeout
            now = time.monotonic()
            if now - last_activity_time > timeout_s:
                print(f"[DJI WORKER] Watchdog timeout ({timeout_s}s), terminating worker pid={proc.pid}", flush=True)
                _terminate_worker(proc)
                _cleanup_temp_cache(video_path)
                raise TimeoutError(f"DJI worker timed out after {timeout_s}s without heartbeat/output")

            # 3. Drain lines from worker stdout
            while True:
                try:
                    line = line_queue.get_nowait()
                    if line is None:
                        break
                    last_activity_time = time.monotonic()
                    line_str = line.strip()
                    if line_str:
                        print(f"[DJI WORKER] {line_str}", flush=True)
                        if line_str.startswith("DJI_WORKER_STAGE stage="):
                            current_stage = line_str.split("stage=", 1)[1].split()[0]
                except queue.Empty:
                    break

            # 4. Update UI progress with heartbeat elapsed time every ~0.5s
            now = time.monotonic()
            if now - last_ui_update >= 0.5:
                last_ui_update = now
                elapsed = now - started_at
                mins = int(elapsed // 60)
                secs = int(elapsed % 60)
                time_str = f"{mins:02d}:{secs:02d}"
                stage_desc = stage_desc_map.get(current_stage, "odczyt telemetrii...")
                msg = f"{stage_desc} {time_str}"
                if progress_cb is not None:
                    try:
                        progress_cb(current_stage, elapsed, msg)
                    except Exception:
                        pass

            time.sleep(0.05)

        retcode = proc.wait()

        # Drain any remaining lines
        while True:
            try:
                line = line_queue.get_nowait()
                if line is None:
                    break
                line_str = line.strip()
                if line_str:
                    print(f"[DJI WORKER] {line_str}", flush=True)
            except queue.Empty:
                break

        stderr_output = proc.stderr.read() if proc.stderr else ""
        if retcode != 0:
            print(f"[DJI WORKER] exit_code={retcode}", flush=True)
            print(f"[DJI WORKER] error={stderr_output.strip()}", flush=True)
            _cleanup_temp_cache(video_path)
            raise RuntimeError(
                f"DJI telemetry worker failed with exit code {retcode}: {stderr_output.strip()}"
            )

        # Worker finished with exit code 0
        cache_data = _read_cache(video_path)
        if cache_data is None:
            raise RuntimeError(
                f"DJI worker completed with code 0 but cache was not found or invalid at {_cache_path(video_path)}"
            )
        return cache_data

    finally:
        RenderProcessRegistry.get_instance().unregister(proc)


def load_dji_telemetry(
    source: Path | str,
    clip_start_utc: datetime,
    progress_cb: Callable[[str, float, str], None] | None = None,
    cancel_event: Any = None,
    use_worker: bool | None = None,
) -> dict[str, Any]:
    """Return camera samples as SportCamHUD's timestamped fields, without GPS fields."""
    source = Path(source)
    started = time.perf_counter()

    # Fast path: check valid cache first
    data = _read_cache(source)
    cache_hit = (data is not None)
    if data is None:
        # Metadata-only DJI schemas need no native parser pass. Unknown schemas
        # remain conservative and continue through the worker/parser path.
        try:
            capability = probe_dji_telemetry_capabilities(source)
            if capability.get("has_useful_telemetry") is False:
                data = _read_cache(source)
                cache_hit = data is not None
        except Exception:
            data = None

    if data is None:
        # Determine whether to use external worker process
        if use_worker is None:
            use_worker = (_parser_module is _default_parser_module)

        if use_worker:
            data = spawn_dji_worker(
                source,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )
        else:
            data = _parse(source)
            _write_cache(source, data)
            data["channel_counts"] = _channel_counts(data)
        data["cache_hit"] = False

    anchor = clip_start_utc
    if anchor.tzinfo is None:
        anchor = anchor.replace(tzinfo=timezone.utc)
    else:
        anchor = anchor.astimezone(timezone.utc)

    def vectors(rows: np.ndarray) -> list[tuple[datetime, tuple[float, float, float]]]:
        return [
            (anchor + timedelta(seconds=float(row[0])), tuple(float(v) for v in row[1:4]))
            for row in rows
        ]

    def scalars(rows: Any, convert: Callable[[float], Any] = float) -> list[tuple[datetime, Any]]:
        rows = np.asarray(rows if rows is not None else (), dtype=np.float64).reshape(-1, 2)
        return [(anchor + timedelta(seconds=float(t)), convert(float(v))) for t, v in rows]

    shutter = np.asarray(data.get("shutter_s", ()), dtype=np.float64).reshape(-1, 2)
    shutter = shutter[shutter[:, 1] > 0]
    is_insta360 = data.get("camera") == "Insta360"
    quaternion_array = None
    if is_insta360:
        # 200 Hz IMU: keep it array-backed (no per-sample datetime/tuple objects).
        from src.telemetry_processed_cache import LazySampleList
        anchor_s = anchor.timestamp()

        def lazy_vectors(rows: Any, label: str) -> Any:
            arr = np.array(rows, dtype=np.float64).reshape(-1, 4)
            arr[:, 0] += anchor_s
            return LazySampleList(arr, is_vector=True, tz_aware=True, audit_label=label)

        gyroscope_samples = lazy_vectors(data["gyro"], "insta360_gyroscope_samples")
        accelerometer_samples = lazy_vectors(data["accel"], "insta360_accelerometer_samples")
        quaternion_array = np.array(data["quaternion"], dtype=np.float64).reshape(-1, 5)
        quaternion_array[:, 0] += anchor_s
        camera_gps = [
            (datetime.fromtimestamp(float(row[0]), tz=timezone.utc), float(row[1]), float(row[2]), float(row[3]))
            for row in np.asarray(data.get("camera_gps_abs", ()), dtype=np.float64).reshape(-1, 6)
        ]
    else:
        gyroscope_samples = vectors(data["gyro"])
        accelerometer_samples = vectors(data["accel"])
        camera_gps = [
            (anchor + timedelta(seconds=float(row[0])), float(row[1]), float(row[2]), float(row[3]))
            for row in np.asarray(data.get("gps", ()), dtype=np.float64).reshape(-1, 4)
        ]
    result = {
        "gyroscope_samples": gyroscope_samples,
        "accelerometer_samples": accelerometer_samples,
        "quaternion_samples": [
            (anchor + timedelta(seconds=float(row[0])), tuple(float(v) for v in row[1:5]))
            for row in data["quaternion"]
        ],
        "quaternion_array": quaternion_array,
        "iso_samples": scalars(data.get("iso")),
        # Same contract as GPMF exposure: the 1/x shutter denominator.
        "exposure_samples": scalars(shutter, lambda v: int(round(1.0 / v))),
        "color_temperature_samples": scalars(data.get("color_temperature_k"), lambda v: int(v)),
        # Camera GPS (DJI paired remote, Insta360 GPS source); kept apart from
        # FIT/GPX and never applied to them.
        "camera_gps_samples": camera_gps,
        "quaternion_frame": data.get("quaternion_frame"),
        "schema": data.get("schema_name"),
        "decoder": data.get("decoder"),
        "channel_counts": dict(data.get("channel_counts") or _channel_counts(data)),
        "camera_metadata": data["camera_metadata"],
        "camera": data["camera"], "model": data["model"],
        "has_useful_telemetry": data.get("has_useful_telemetry"),
        "cache_hit": data["cache_hit"],
        "elapsed_s": time.perf_counter() - started,
    }
    print(
        f"[Telemetry] camera source: {'Insta360 trailer' if is_insta360 else 'DJI djmd'} model={result['model']} "
        f"schema={result['schema']} decoder={result['decoder']} "
        f"gyro={len(result['gyroscope_samples'])} "
        f"accel={len(result['accelerometer_samples'])} "
        f"quaternion={len(result['quaternion_samples'])} "
        f"iso={len(result['iso_samples'])} "
        f"remote_gps={len(result['camera_gps_samples'])} "
        f"cache={'HIT' if data['cache_hit'] else 'MISS'} "
        f"elapsed={result['elapsed_s'] * 1000.0:.1f}ms",
        flush=True,
    )
    return result
