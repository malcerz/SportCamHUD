"""Inspekcja metadanych pliku MP4 przez ffprobe (warstwa GUI).

Odczytuje podstawowe informacje techniczne o filmie BEZ pełnego dekodowania.
Używa osobnego ffprobe (tej samej instalacji FFmpeg co reszta SportCamHUD) oraz
istniejących narzędzi projektu (video_helpers, telemetry_gpmf_new).

Nie dotyka pipeline'u GPU/AMD — jedynie odczyt metadanych.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.video_helpers import find_executable, find_local_tool, parse_fps
from src.telemetry_gpmf_new import find_gpmf_stream_index, parse_gpmf
from src.camera_identity import identify_camera, read_gpmd_first_samples
from src.gui.qt.i18n import tr


# ── Ścieżka ffprobe (ta sama logika co kontroler) ─────────────────────────

def resolve_ffprobe() -> str:
    """Znajdź ffprobe z instalacji FFmpeg używanej przez SportCamHUD."""
    base_dir = Path(__file__).resolve().parent.parent.parent.parent
    local = find_local_tool(base_dir, ["ffprobe.exe", "ffprobe"])
    exe = find_executable(
        str(local or "ffprobe"),
        [str(base_dir / "ffprobe.exe"), "ffprobe.exe"],
    )
    return exe or "ffprobe"


# ── Główna inspekcja ──────────────────────────────────────────────────────

# Camera model: src.camera_identity (GPMF MINF → DVNM → unambiguous firmware variant).
# The former firmware-family table (H26 → "HERO13 Black", H24 → "HERO11 Black Mini", ...)
# named a model from the firmware family alone and mislabelled GoPro MISSION 1 files.
_CAMERA_SOURCE_LABELS: dict[str, str] = {
    "GPMF MINF": "GPMF MINF",
    "GPMF DVNM": "GPMF DVNM",
    "firmware": "wg wariantu firmware",
    "unrecognized": "model nierozpoznany",
    "DJI djmd": "DJI djmd",
    "Insta360 trailer": "Insta360 trailer",
}

_CONTAINER_DATE_KEYS = (
    "creation_time",
    "com.apple.quicktime.creationdate",
    "date",
    "recording_date",
    "date_recorded",
)

_LOGGER = logging.getLogger(__name__)


def _is_plausible_utc_ts(utc_ts: Any) -> bool:
    try:
        ts = float(utc_ts)
    except (TypeError, ValueError):
        return False
    if ts <= 0.0:
        return False
    try:
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    except (OSError, OverflowError, ValueError):
        return False
    now = datetime.now(timezone.utc) + timedelta(days=1)
    return 2000 <= dt.year and dt <= now


def _is_dji_mp4(streams: list[dict[str, Any]], fmt: dict[str, Any]) -> bool:
    try:
        from src.telemetry_dji import _classify_streams
        return _classify_streams(streams, fmt.get("tags") or {}) == "dji_djmd"
    except Exception:
        return False


def _insta360_camera_info(path: Path) -> dict[str, Any] | None:
    """Model and firmware from the Insta360 MP4 trailer (content, not file name)."""
    try:
        if not path.is_file():
            return None
        from src.telemetry_insta360 import read_camera_info
        return read_camera_info(path)
    except Exception as exc:
        _LOGGER.warning("[mp4_inspector] Nie udało się odczytać metadanych Insta360 dla %s: %s", path, exc)
        return None


def _identify_camera_independent(
    path: Path,
    fmt: dict[str, Any],
    streams: list[dict[str, Any]],
    gpmf: bool,
    light_meta: dict[str, Any] | None,
) -> dict[str, str]:
    """Identify camera model and firmware independently of native GPMF success."""
    tags = fmt.get("tags") or {}
    container_fw = str(tags.get("firmware") or "").strip()

    if gpmf:
        native_name = str((light_meta or {}).get("camera_model") or "")
        try:
            ident = identify_camera(
                path,
                native_device_name=native_name,
                container_firmware=container_fw,
            )
            fw = ident.get("firmware") or container_fw
            src_label = _CAMERA_SOURCE_LABELS.get(ident.get("model_source", ""), ident.get("model_source", ""))
            camera_source = f"{src_label}, firmware {fw}" if fw and src_label else (f"firmware {fw}" if fw else src_label)
            return {
                "camera": ident.get("model") or "GoPro",
                "camera_source": camera_source,
                "camera_model_source": ident.get("model_source") or "unrecognized",
                "firmware": fw,
            }
        except Exception as exc:
            _LOGGER.warning("[mp4_inspector] Nie udało się odczytać modelu kamery GoPro dla %s: %s", path, exc)
            src_label = _CAMERA_SOURCE_LABELS["unrecognized"]
            camera_source = f"{src_label}, firmware {container_fw}" if container_fw else src_label
            return {
                "camera": "GoPro",
                "camera_source": camera_source,
                "camera_model_source": "unrecognized",
                "firmware": container_fw,
            }

    insta = _insta360_camera_info(path)
    if insta is not None:
        fw = str(insta.get("firmware") or container_fw or "").strip()
        label = _CAMERA_SOURCE_LABELS["Insta360 trailer"]
        if not insta.get("verified_model"):
            label = f"{label}, model niezweryfikowany"
        return {
            "camera": str(insta.get("model") or "Insta360"),
            "camera_source": f"{label}, firmware {fw}" if fw else label,
            "camera_model_source": "Insta360 trailer",
            "firmware": fw,
        }

    if _is_dji_mp4(streams, fmt):
        model = "DJI"
        fw = container_fw
        try:
            if path.is_file():
                from src.telemetry_dji_ac20x import read_header
                hdr = read_header(path) or {}
                prod = str(hdr.get("product_name") or "").strip()
                if prod:
                    model = prod if prod.upper().startswith("DJI") else f"DJI {prod}"
                fw = str(hdr.get("product_firmware_version") or fw).strip()
        except Exception as exc:
            _LOGGER.warning("[mp4_inspector] Nie udało się odczytać nagłówka DJI dla %s: %s", path, exc)
        camera_source = f"{_CAMERA_SOURCE_LABELS['DJI djmd']}, firmware {fw}" if fw else _CAMERA_SOURCE_LABELS["DJI djmd"]
        return {
            "camera": model,
            "camera_source": camera_source,
            "camera_model_source": "DJI djmd",
            "firmware": fw,
        }

    if container_fw:
        return {
            "camera": "",
            "camera_source": f"firmware {container_fw}",
            "camera_model_source": "firmware",
            "firmware": container_fw,
        }
    return {}


def _resolve_gpmf_gps_utc_ts(
    path: Path,
    light_meta: dict[str, Any] | None,
) -> tuple[float | None, str]:
    """Resolve GPMF GPS UTC timestamp from light_meta, telem_time cache, or leading gpmd samples."""
    if light_meta and light_meta.get("success") and _is_plausible_utc_ts(light_meta.get("start_dt_utc")):
        return float(light_meta["start_dt_utc"]), "GPMF (GPS)"

    try:
        if path.is_file():
            from src.multifile import (
                TIMESTAMP_SOURCE_GPMF_GPS9,
                TIMESTAMP_SOURCE_GPMF_GPSU,
                _first_absolute_time_from_parsed,
                _is_plausible_absolute_time,
                _load_valid_telem_time_cache,
            )
            cached = _load_valid_telem_time_cache(path)
            if (
                cached is not None
                and cached.timestamp_reliable
                and cached.timestamp_source in (TIMESTAMP_SOURCE_GPMF_GPS9, TIMESTAMP_SOURCE_GPMF_GPSU)
                and _is_plausible_absolute_time(cached.absolute_start_dt)
            ):
                dt = cached.absolute_start_dt
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.timestamp(), "GPMF (GPS)"

            samples = read_gpmd_first_samples(path, max_samples=2)
            if samples:
                parsed = parse_gpmf(b"".join(samples))
                res = _first_absolute_time_from_parsed(parsed)
                if (
                    res.timestamp_reliable
                    and res.timestamp_source in (TIMESTAMP_SOURCE_GPMF_GPS9, TIMESTAMP_SOURCE_GPMF_GPSU)
                    and _is_plausible_absolute_time(res.absolute_start_dt)
                ):
                    dt = res.absolute_start_dt
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    return dt.timestamp(), "GPMF (GPS)"
    except Exception as exc:
        _LOGGER.warning("[mp4_inspector] Błąd szybkiego odczytu czasu GPMF dla %s: %s", path, exc)

    return None, ""


def _parse_container_recording_dt(
    fmt: dict[str, Any],
    streams: list[dict[str, Any]],
) -> tuple[float | None, str]:
    """Extract reliable recording timestamp from container/stream metadata tags (never file mtime)."""
    tag_sources: list[dict[str, Any]] = []
    if isinstance(fmt.get("tags"), dict):
        tag_sources.append(fmt["tags"])
    for stream in streams or []:
        if isinstance(stream.get("tags"), dict):
            tag_sources.append(stream["tags"])

    candidates: list[tuple[bool, float]] = []
    for tags in tag_sources:
        lowered = {str(k).lower(): v for k, v in tags.items()}
        for key in _CONTAINER_DATE_KEYS:
            raw = str(lowered.get(key) or "").strip()
            if not raw:
                continue
            try:
                norm = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
                parsed = datetime.fromisoformat(norm)
            except (TypeError, ValueError, OverflowError):
                continue
            has_tz = parsed.tzinfo is not None
            if not has_tz:
                from datetime import tzinfo as _tzinfo
                from src.local_time import SYSTEM, _zone, normalize_spec, resolve_display_timezone
                spec = normalize_spec(resolve_display_timezone())
                tz_obj = spec if isinstance(spec, _tzinfo) else (None if spec == SYSTEM or isinstance(spec, (int, float)) else _zone(str(spec)))
                if tz_obj is not None:
                    parsed = parsed.replace(tzinfo=tz_obj)
                else:
                    parsed = parsed.astimezone()
            ts = parsed.astimezone(timezone.utc).timestamp()
            if _is_plausible_utc_ts(ts):
                candidates.append((has_tz, ts))

    if not candidates:
        return None, ""
    candidates.sort(key=lambda item: not item[0])
    return candidates[0][1], "MP4 (creation_time)"


def _resolve_recording_datetime_independent(
    path: Path,
    fmt: dict[str, Any],
    streams: list[dict[str, Any]],
    gpmf: bool,
    light_meta: dict[str, Any] | None,
) -> dict[str, Any]:
    """Resolve local recording date/time and timezone independently of camera identity."""
    utc_ts: float | None = None
    date_source = ""
    if gpmf:
        utc_ts, date_source = _resolve_gpmf_gps_utc_ts(path, light_meta)
    if utc_ts is None:
        utc_ts, date_source = _parse_container_recording_dt(fmt, streams)
    if utc_ts is None:
        return {}

    from src.local_time import offset_label, resolve_display_timezone, to_local, utc_offset
    utc_dt = datetime.fromtimestamp(float(utc_ts), tz=timezone.utc)
    zone = resolve_display_timezone()
    return {
        "start_dt_utc": float(utc_ts),
        "date": to_local(utc_dt, zone).strftime("%Y-%m-%d %H:%M:%S"),
        "timezone": offset_label(utc_offset(utc_dt, zone)),
        "date_source": date_source,
    }


def _has_gpmf_stream(streams: list[dict[str, Any]]) -> bool:
    """Check if stream list already contains GoPro GPMF metadata stream."""
    for s in streams:
        codec_name = str(s.get("codec_name") or "").lower()
        codec_tag = str(s.get("codec_tag_string") or "").lower()
        handler = str(s.get("tags", {}).get("handler_name") or "").lower()
        if any(x in codec_name for x in ("gpmd", "gpmf")) or any(x in codec_tag for x in ("gpmd", "gpmf")):
            return True
        if str(s.get("codec_type") or "").lower() == "data" and "gopro" in handler and "met" in handler:
            return True
    return False


def inspect_mp4(video_path: str | Path, ffprobe_exe: str | None = None) -> dict[str, Any]:
    """Odczytaj podstawowe informacje techniczne o pliku MP4.

    Zwraca słownik z polami: filename, size_bytes, size_text, duration_s,
    duration_text, video (dict), audio (dict|None), color (dict), gpmf (bool).
    Rzuca wyjątek przy błędzie odczytu (uszkodzony plik, brak ffprobe itd.).
    """
    path = Path(video_path)
    ffprobe = ffprobe_exe or resolve_ffprobe()

    cmd = [
        ffprobe, "-v", "error",
        "-show_entries",
        "format=duration,size,bit_rate:format_tags:"
        "stream=index,codec_type,codec_name,codec_tag_string,profile,width,height,pix_fmt,"
        "avg_frame_rate,r_frame_rate,bit_rate,bits_per_raw_sample,"
        "sample_rate,channels,channel_layout,"
        "color_range,color_space,color_transfer,color_primaries:stream_tags=handler_name",
        "-of", "json",
        str(path),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout or "ffprobe error").strip())

    data = json.loads(p.stdout or "{}")
    streams = data.get("streams", []) or []
    fmt = data.get("format", {}) or {}

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    # GPMF: sprawdź najpierw w odczytanych strumieniach (0 dodatkowych procesów),
    # w razie wątpliwości użyj dedykowanego find_gpmf_stream_index.
    gpmf = _has_gpmf_stream(streams)
    if not gpmf:
        gpmf = find_gpmf_stream_index(path, ffprobe) is not None

    light_meta: dict[str, Any] | None = None
    if gpmf:
        try:
            from src.telemetry_native_gpmf import get_gpmf_light_metadata
            light_meta = get_gpmf_light_metadata(path)
        except Exception as exc:
            _LOGGER.warning("[mp4_inspector] Nie udało się odczytać lekkich metadanych GPMF dla %s: %s", path, exc)
            light_meta = None

    gpmf_meta: dict[str, Any] = {}
    try:
        cam_info = _identify_camera_independent(path, fmt, streams, gpmf, light_meta)
        if cam_info:
            gpmf_meta.update(cam_info)
    except Exception as exc:
        _LOGGER.warning("[mp4_inspector] Błąd identyfikacji kamery dla %s: %s", path, exc)

    try:
        date_info = _resolve_recording_datetime_independent(path, fmt, streams, gpmf, light_meta)
        if date_info:
            gpmf_meta.update(date_info)
    except Exception as exc:
        _LOGGER.warning("[mp4_inspector] Błąd odczytu daty nagrania dla %s: %s", path, exc)

    if light_meta and light_meta.get("success"):
        if light_meta.get("duration_sec") is not None:
            gpmf_meta["duration_sec"] = light_meta.get("duration_sec")
        if "first_gps" in light_meta:
            gpmf_meta["first_gps"] = light_meta.get("first_gps")
    elif gpmf:
        gpmf_meta.setdefault("date", None)
        gpmf_meta.setdefault("timezone", "")
        gpmf_meta.setdefault("date_source", "")
        gpmf_meta.setdefault("start_dt_utc", None)

    return {
        "filename": path.name,
        "size_bytes": _to_int(fmt.get("size")),
        "size_text": _fmt_size(_to_int(fmt.get("size"))),
        "duration_s": _to_float(fmt.get("duration")),
        "duration_text": _fmt_duration(_to_float(fmt.get("duration"))),
        "video": _parse_video(video_stream),
        "audio": _parse_audio(audio_stream),
        "color": _parse_color(video_stream),
        "gpmf": bool(gpmf),
        "gpmf_meta": gpmf_meta,
    }


# ── Parsowanie strumieni ──────────────────────────────────────────────────

def _parse_video(stream: dict[str, Any] | None) -> dict[str, Any]:
    if stream is None:
        return {
            "codec": "", "codec_label": "—", "profile": "—",
            "width": None, "height": None, "resolution": "—",
            "fps": None, "fps_text": "—",
            "pix_fmt": "—", "bit_depth": None, "bit_depth_text": "—",
            "bitrate": None, "bitrate_text": "—",
        }
    codec = str(stream.get("codec_name") or "")
    width = _to_int(stream.get("width"))
    height = _to_int(stream.get("height"))
    pix_fmt = str(stream.get("pix_fmt") or "")
    bit_depth = _bit_depth(stream, pix_fmt)
    fps = _fps_value(stream)
    bitrate = _to_int(stream.get("bit_rate"))
    return {
        "codec": codec,
        "codec_label": _video_codec_label(codec),
        "profile": str(stream.get("profile") or "—"),
        "width": width,
        "height": height,
        "resolution": f"{width} × {height}" if width and height else "—",
        "fps": fps,
        "fps_text": _fmt_fps(fps),
        "pix_fmt": pix_fmt or "—",
        "bit_depth": bit_depth,
        "bit_depth_text": f"{bit_depth} bit" if bit_depth else "—",
        "bitrate": bitrate,
        "bitrate_text": _fmt_bitrate(bitrate) if bitrate else "—",
    }


def _parse_audio(stream: dict[str, Any] | None) -> dict[str, Any] | None:
    if stream is None:
        return None  # brak strumienia audio
    codec = str(stream.get("codec_name") or "")
    sample_rate = _to_int(stream.get("sample_rate"))
    channels = _to_int(stream.get("channels"))
    channel_layout = str(stream.get("channel_layout") or "")
    bitrate = _to_int(stream.get("bit_rate"))
    return {
        "codec": codec,
        "codec_label": _audio_codec_label(codec),
        "sample_rate": sample_rate,
        "sample_rate_text": f"{sample_rate / 1000:.0f} kHz" if sample_rate else "—",
        "channels": channels,
        "channel_layout": channel_layout,
        "channels_text": _channel_label(channels, channel_layout),
        "bitrate": bitrate,
        "bitrate_text": _fmt_bitrate(bitrate) if bitrate else "—",
    }


def _parse_color(stream: dict[str, Any] | None) -> dict[str, str]:
    if stream is None:
        return {"primaries": "—", "transfer": "—", "space": "—",
                "range": "—", "summary": "—"}
    primaries = str(stream.get("color_primaries") or "")
    transfer = str(stream.get("color_transfer") or "")
    space = str(stream.get("color_space") or "")
    color_range = str(stream.get("color_range") or "")

    prim_label = _COLOR_PRIMARIES.get(primaries, primaries.upper() if primaries else "—")
    trans_label = _COLOR_TRANSFER.get(transfer, transfer.upper() if transfer else "—")
    space_label = _COLOR_SPACE.get(space, space.upper() if space else "—")
    range_label = {"tv": "Limited", "pc": "Full"}.get(
        color_range, color_range.upper() if color_range else "—",
    )

    parts = [x for x in (prim_label, trans_label) if x != "—"]
    summary = " / ".join(parts) if parts else "—"

    return {
        "primaries": prim_label,
        "transfer": trans_label,
        "space": space_label,
        "range": range_label,
        "summary": summary,
    }


# ── Konwersje i etykiety ──────────────────────────────────────────────────

def _to_int(value: Any) -> int | None:
    try:
        if value in (None, ""):
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> float | None:
    try:
        if value in (None, ""):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _fmt_size(size_bytes: int | None) -> str:
    if not size_bytes or size_bytes < 0:
        return "—"
    size = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0:
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} PB"


def _fmt_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "—"
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def _fps_value(stream: dict[str, Any]) -> float | None:
    """Poprawnie wylicz FPS z avg_frame_rate / r_frame_rate, albo None."""
    rate = str(stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "")
    if rate and rate != "0/0":
        return parse_fps(rate)
    return None


def _fmt_fps(fps: float | None) -> str:
    if fps is None:
        return "—"
    if abs(fps - round(fps)) < 0.001:
        return f"{fps:.0f}"
    return f"{fps:.2f}"


def _fmt_bitrate(bps: int | float | None) -> str:
    """bps → „92.4 Mb/s” / „192 kb/s”; None → „—”."""
    if not bps:
        return "—"
    b = float(bps)
    if b >= 1_000_000_000:
        return f"{b / 1_000_000_000:.2f} Gb/s"
    if b >= 1_000_000:
        return f"{b / 1_000_000:.1f} Mb/s"
    if b >= 1_000:
        return f"{b / 1_000:.0f} kb/s"
    return f"{b:.0f} b/s"


def _bit_depth(stream: dict[str, Any], pix_fmt: str) -> int | None:
    bprs = _to_int(stream.get("bits_per_raw_sample"))
    if bprs:
        return bprs
    m = re.search(r"(\d+)(?:le|be)\b", pix_fmt or "")
    if m:
        return int(m.group(1))
    return None


_VIDEO_CODEC_LABELS: dict[str, str] = {
    "h264": "H.264 / AVC",
    "hevc": "HEVC / H.265",
    "av1": "AV1",
    "vp9": "VP9",
    "mpeg4": "MPEG-4 Part 2",
    "mjpeg": "MJPEG",
    "prores": "ProRes",
}


def _video_codec_label(codec: str) -> str:
    if not codec:
        return "—"
    return _VIDEO_CODEC_LABELS.get(codec, codec.upper())


_AUDIO_CODEC_LABELS: dict[str, str] = {
    "aac": "AAC",
    "mp3": "MP3",
    "ac3": "AC-3",
    "eac3": "E-AC-3",
    "opus": "Opus",
    "vorbis": "Vorbis",
    "flac": "FLAC",
    "pcm_s16le": "PCM",
    "pcm_s24le": "PCM 24-bit",
    "truehd": "TrueHD",
    "dts": "DTS",
}


def _audio_codec_label(codec: str) -> str:
    if not codec:
        return "—"
    return _AUDIO_CODEC_LABELS.get(codec, codec.upper())


_CHANNEL_LAYOUTS: dict[str, str] = {
    "mono": "Mono",
    "stereo": "Stereo",
    "2.1": "2.1",
    "5.0": "5.0",
    "5.1": "5.1",
    "6.1": "6.1",
    "7.1": "7.1",
}


def _channel_label(channels: int | None, layout: str) -> str:
    if layout and layout.lower() in _CHANNEL_LAYOUTS:
        return _CHANNEL_LAYOUTS[layout.lower()]
    if channels is not None:
        return {
            1: "Mono", 2: "Stereo", 3: "2.1", 4: "4.0",
            5: "5.0", 6: "5.1", 7: "6.1", 8: "7.1",
        }.get(channels, tr('{0} kanałów', f'{channels}'))
    return "—"


_COLOR_PRIMARIES: dict[str, str] = {
    "bt709": "BT.709",
    "bt2020": "BT.2020",
    "smpte170m": "SMPTE 170M",
    "smpte240m": "SMPTE 240M",
    "bt470bg": "BT.470 BG",
    "bt470m": "BT.470 M",
    "film": "Film",
    "jedec-p22": "JEDEC P22",
}

_COLOR_TRANSFER: dict[str, str] = {
    "bt709": "BT.709",
    "bt2020-10": "BT.2020 (10-bit)",
    "bt2020-12": "BT.2020 (12-bit)",
    "smpte2084": "PQ (HDR10)",
    "arib-std-b67": "HLG",
    "srgb": "sRGB",
    "gamma22": "Gamma 2.2",
    "gamma28": "Gamma 2.8",
    "linear": "Linear",
}

_COLOR_SPACE: dict[str, str] = {
    "bt709": "BT.709",
    "bt2020nc": "BT.2020 NC",
    "bt2020c": "BT.2020 C",
    "bt601": "BT.601",
    "smpte170m": "BT.601",
    "fcc": "FCC",
}


# ── Formatowanie do wyświetlenia w GUI ────────────────────────────────────

def format_file_info_text(info: dict[str, Any]) -> str:
    """Sformatuj wynik inspect_mp4() na czytelny blok tekstu dla GUI."""
    v = info.get("video") or {}
    c = info.get("color") or {}
    a = info.get("audio")

    lines: list[str] = [
        tr("Nazwa pliku: {0}", info.get("filename") or "—"),
        tr("Rozmiar: {0}", info.get("size_text") or "—"),
        tr("Czas: {0}", info.get("duration_text") or "—"),
        tr("Rozdzielczość: {0}", v.get("resolution") or "—"),
        f"FPS: {v.get('fps_text') or '—'}",
        tr("Kodek: {0}", v.get("codec_label") or "—"),
        tr("Profil: {0}", v.get("profile") or "—"),
        tr("Pixel format: {0}", v.get("pix_fmt") or "—"),
        tr("Bit depth: {0}", v.get("bit_depth_text") or "—"),
        tr("Bitrate: {0}", v.get("bitrate_text") or "—"),
        "",
        tr("Kolor:"),
        f"{c.get('summary') or '—'}",
        tr("Range: {0}", c.get("range") or "—"),
    ]
    if c.get("space") and c["space"] != "—":
        lines.append(tr("Space: {0}", c["space"]))
    lines.append("")

    if a:
        lines.append("Audio:")
        lines.append(a.get("codec_label") or "—")
        lines.append(a.get("sample_rate_text") or "—")
        lines.append(a.get("channels_text") or "—")
        lines.append(a.get("bitrate_text") or "—")
    else:
        lines.append(tr("Audio: BRAK"))

    lines.append("")
    lines.append(f"GPMF: {tr('TAK') if info.get('gpmf') else tr('NIE')}")

    meta = info.get('gpmf_meta') or {}
    if info.get('gpmf') or meta.get('camera') or meta.get('date'):
        cam_info = meta.get('camera') or '-'
        if meta.get('camera_source') and meta.get('camera_source') != "GPMF":
            cam_info += f" ({meta.get('camera_source')})"
        date_info = meta.get('date') or '-'
        if meta.get('timezone'):
            date_info += f" ({meta.get('date_source') or 'GPMF'}, {meta.get('timezone')})"
        header = tr("Kamera (GPMF):") if info.get('gpmf') else tr("Kamera:")
        lines.extend([
            "",
            header,
            f"Model: {cam_info}",
            tr("Data nagrania: {0}", date_info),
        ])

    return "\n".join(lines)


# ── Placeholder wyniku analizy QP ─────────────────────────────────────────

QP_PLACEHOLDER = (
    "Analiza QP\n\n"
    "Średni:   —\n"
    "Mediana:  —\n"
    "Min:      —\n"
    "Max:      —"
)
