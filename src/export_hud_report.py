"""Diagnostics: which HUD indicators the export really handed to its renderer.

Writes ONE ``[HUD INDICATORS]`` section per export (after the final HUD configuration is
known, before frame processing) and ONE ``[HUD SUMMARY]`` at the end of the log.

Status vocabulary (never RENDERED without real renderer confirmation):

* CONFIGURED - present and enabled in the layout; the renderer was not asked for a
  per-indicator submission report (backend does not expose one).
* SUBMITTED  - the renderer received a descriptor for this indicator and accepted the
  submission call (NVIDIA native: ``telem_nvenc_set_indicators`` return value).
* SKIPPED    - not handed to the renderer; ``Reason`` says why.
* RENDERED   - not emitted by any backend: no renderer exposes per-indicator draw
  confirmation, so this status is intentionally unused.

Counters (one definition for every backend):

* Configured  - every entry of ``layout["indicators"]`` (enabled or not).
* Active      - enabled AND its data source is available for this export. An enabled indicator
  whose data is missing (no FIT/GPX/GPMF for it) is counted as Unavailable, never as Active.
  When no availability information exists at all for an indicator it counts as Active and
  ``Availability unchecked`` reports how many such indicators there are.
* Unavailable - enabled, but the availability check found no data source.
* Submitted   - handed to the renderer (only backends that report it: NVIDIA Native).
* Skipped     - not handed to the renderer (disabled, no descriptor, rejected); for backends
  without a submission report: disabled or unavailable.

Source: ``configured`` is the layout value (``auto`` when unset); ``resolved`` is the source the
availability check actually found (``none`` when unavailable, ``not resolved`` when unchecked).
Availability for an export comes from the export's own model (``prepared provider
indicator_availability`` / the GUI's ``_indicator_availability``), the reasons and resolved source
from ``compute_indicator_availability`` on the same data.

Pure functions, no renderer state. Nothing here is evaluated per frame.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from src.export_log import append_export_log

STATUS_CONFIGURED = "CONFIGURED"
STATUS_SUBMITTED = "SUBMITTED"
STATUS_SKIPPED = "SKIPPED"

_SOURCE_TOKENS = ("fit", "gpx", "gpmf", "imu", "camera")


def _source_from_reason(reason: str) -> Optional[str]:
    """Extract the source token from an availability reason such as 'source=fit (field=x)'."""
    if not reason or "source=" not in reason:
        return None
    token = reason.split("source=", 1)[1].split()[0].split("(")[0].strip().rstrip(",)")
    return token or None


def _fmt(value: Any) -> str:
    if value is None:
        return "not set"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def build_indicator_records(
    layout: Mapping[str, Any],
    *,
    submitted_keys: Optional[Iterable[str]] = None,
    submit_ok: bool = True,
    availability_reasons: Optional[Mapping[str, str]] = None,
    submission_reported: bool = True,
    availability: Optional[Mapping[str, Any]] = None,
    model_availability: Optional[Mapping[str, bool]] = None,
) -> list[dict[str, Any]]:
    """Build one record per configured indicator from the FINAL layout.

    ``submitted_keys``: keys the backend actually passed to its renderer (``None`` when the
    backend does not report submissions; statuses then stay CONFIGURED/SKIPPED).
    ``submit_ok``: the renderer accepted the submission call.
    ``availability_reasons``: {key: reason} from the availability engine (may be empty).
    ``submission_reported``: False for backends that cannot confirm submission per key.
    ``availability``: {key: (available, reason)} from ``compute_indicator_availability``.
    ``model_availability``: {key: bool} the export model actually used (prepared provider /
    GUI flags); it decides availability when present, the check above only explains it.
    """
    global_cfg = layout.get("global") or {}
    global_font = global_cfg.get("font", "Arial")
    outline = global_cfg.get("text_outline")
    avail_flags = dict(layout.get("_indicator_availability") or {})
    if model_availability:
        avail_flags.update({str(k): bool(v) for k, v in model_availability.items()})
    checked: dict[str, tuple[bool, str]] = {}
    for k, v in (availability or {}).items():
        if isinstance(v, (tuple, list)) and len(v) == 2:
            checked[str(k)] = (bool(v[0]), str(v[1]))
    reasons = {k: v[1] for k, v in checked.items()}
    reasons.update(dict(availability_reasons or {}))
    submitted = set(submitted_keys or ()) if submission_reported else set()

    records: list[dict[str, Any]] = []
    for index, (key, cfg) in enumerate((layout.get("indicators") or {}).items(), start=1):
        if not isinstance(cfg, dict):
            continue
        rec: dict[str, Any] = {
            "index": index,
            "key": str(key),
            "type": _fmt(cfg.get("form")),
            "field": _fmt(cfg.get("field") or key),
            "source": None,
            "position": f"x={_fmt(cfg.get('x'))}, y={_fmt(cfg.get('y'))}",
            "size": _fmt(cfg.get("size")),
            "visible": bool(cfg.get("enabled", True)),
            "font": _fmt(cfg.get("font") or global_font),
            "effects": f"shadow={_fmt(cfg.get('shadow'))}, outline={_fmt(outline)}",
            "status": STATUS_CONFIGURED,
            "reason": "",
        }
        reason_text = reasons.get(key, "")
        configured_source = str(cfg.get("source") or "auto")
        resolved = _source_from_reason(reason_text)
        if key in avail_flags:
            data_ok: Optional[bool] = bool(avail_flags[key])
        elif key in checked:
            data_ok = checked[key][0]
        else:
            data_ok = None
        if key in avail_flags and key in checked and checked[key][0] != data_ok:
            # The export model decides; the check (possibly without the full telemetry) only explains.
            resolved = None
            reason_text = (f"export model: {'available' if data_ok else 'unavailable'}; "
                           f"availability check on supplied data: {checked[key][1]}")
        rec["source_configured"] = configured_source
        rec["data_available"] = data_ok
        rec["data_reason"] = reason_text
        if data_ok is False:
            rec["source_resolved"] = "none"
            rec["source"] = f"none (unavailable, configured={configured_source})"
        elif resolved:
            rec["source_resolved"] = resolved
            rec["source"] = resolved
        else:
            rec["source_resolved"] = "not resolved"
            rec["source"] = f"{configured_source} (configured, not resolved)"
        note = ""
        if (str(key).startswith("fit_") and str(key).endswith("_text")
                and configured_source.strip().lower() not in ("fit", "auto", "", "default", "none")):
            note = "configured source ignored: fit_*_text indicators always read the FIT field"
        rec["source_note"] = note

        if not rec["visible"]:
            rec["status"], rec["reason"] = STATUS_SKIPPED, "disabled in layout (enabled=false)"
        elif data_ok is False and (not submission_reported or key not in submitted):
            rec["status"], rec["reason"] = STATUS_SKIPPED, reason_text or "data unavailable (availability=false)"
        elif submission_reported and key not in submitted:
            rec["status"], rec["reason"] = STATUS_SKIPPED, "no renderer descriptor built for this indicator"
        elif submission_reported and not submit_ok:
            rec["status"], rec["reason"] = STATUS_SKIPPED, "renderer rejected the indicator submission"
        elif submission_reported:
            rec["status"] = STATUS_SUBMITTED
        records.append(rec)
    return records


def count_records(records: list[dict[str, Any]]) -> dict[str, int]:
    """Counters with the definitions of the module docstring (shared by section and summary)."""
    enabled = [r for r in records if r["visible"]]
    return {
        "configured": len(records),
        "enabled": len(enabled),
        "disabled": len(records) - len(enabled),
        "active": sum(1 for r in enabled if r.get("data_available") is not False),
        "unavailable": sum(1 for r in enabled if r.get("data_available") is False),
        "unchecked": sum(1 for r in enabled if r.get("data_available") is None),
        "submitted": sum(1 for r in records if r["status"] == STATUS_SUBMITTED),
        "skipped": sum(1 for r in records if r["status"] == STATUS_SKIPPED),
    }


def format_indicator_section(records: list[dict[str, Any]], *, backend: str,
                             submission_reported: bool = True) -> list[str]:
    c = count_records(records)
    lines = [
        "[HUD INDICATORS]",
        f"Backend: {backend}",
        f"Configured: {c['configured']}",
        f"Enabled: {c['enabled']} (disabled: {c['disabled']})",
        f"Active: {c['active']}",
        f"Unavailable: {c['unavailable']}",
        f"Skipped: {c['skipped']}",
    ]
    if c["unchecked"]:
        lines.append(f"Availability unchecked: {c['unchecked']}")
    submitted = c["submitted"]
    if submission_reported:
        lines.append(f"Submitted: {submitted}")
    else:
        lines.append("Submitted: not reported by this backend (per-indicator submission not instrumented)")
    lines.append("Rendered: not reported by any backend (no per-indicator draw confirmation)")
    for r in records:
        lines.append(f"{r['index']}. {r['key']}")
        lines.append(f"Type: {r['type']}")
        lines.append(f"Field: {r['field']}")
        lines.append(f"Source: {r['source']}")
        lines.append(f"Source configured: {r.get('source_configured', 'auto')}")
        lines.append(f"Source resolved: {r.get('source_resolved', 'not resolved')}")
        if r.get("source_note"):
            lines.append(f"Source note: {r['source_note']}")
        data_ok = r.get("data_available")
        if data_ok is None:
            lines.append("Data: not checked")
        elif data_ok:
            lines.append("Data: available" + (f" ({r['data_reason']})" if r.get("data_reason") else ""))
        else:
            lines.append("Data: unavailable" + (f" ({r['data_reason']})" if r.get("data_reason") else ""))
        lines.append(f"Position: {r['position']}")
        lines.append(f"Size: {r['size']}")
        lines.append(f"Visible: {'yes' if r['visible'] else 'no'}")
        lines.append(f"Font: {r['font']}")
        lines.append(f"Effects: {r['effects']}")
        lines.append(f"Status: {r['status']}")
        if r["status"] == STATUS_SKIPPED:
            lines.append(f"Reason: {r['reason']}")
    return lines


def format_hud_summary(records: list[dict[str, Any]], *, renderer: str,
                       hud_ms_per_frame: Optional[float] = None,
                       submission_reported: bool = True) -> list[str]:
    c = count_records(records)
    configured, submitted, skipped = c["configured"], c["submitted"], c["skipped"]
    if submission_reported:
        submitted_line = f"Submitted: {submitted}"
    else:
        submitted_line = "Submitted: not reported by this backend"
    if hud_ms_per_frame is None:
        time_line = "HUD rendering time: not measured by this backend"
    else:
        time_line = f"HUD rendering time: {hud_ms_per_frame:.3f} ms/frame"
    return [
        "[HUD SUMMARY]",
        f"Configured: {configured}",
        f"Active: {c['active']}",
        f"Unavailable: {c['unavailable']}",
        submitted_line,
        f"Skipped: {skipped}",
        f"Renderer: {renderer}",
        time_line,
    ]


def log_hud_indicator_section(export_log_path, records: list[dict[str, Any]], *, backend: str,
                              submission_reported: bool = True) -> None:
    """Write the one-time section. Never raises: diagnostics must not break an export."""
    try:
        lines = format_indicator_section(records, backend=backend, submission_reported=submission_reported)
        print("\n".join(lines), flush=True)
        if export_log_path:
            append_export_log(export_log_path, "\n".join(lines))
    except Exception as exc:  # pragma: no cover - defensive
        print(f"[HUD INDICATORS] diagnostics failed: {exc!r}", flush=True)


def log_hud_summary(export_log_path, records: list[dict[str, Any]], *, renderer: str,
                    hud_ms_per_frame: Optional[float] = None,
                    submission_reported: bool = True) -> None:
    try:
        lines = format_hud_summary(records, renderer=renderer, hud_ms_per_frame=hud_ms_per_frame,
                                   submission_reported=submission_reported)
        print("\n".join(lines), flush=True)
        if export_log_path:
            append_export_log(export_log_path, "\n".join(lines))
    except Exception as exc:  # pragma: no cover - defensive
        print(f"[HUD SUMMARY] diagnostics failed: {exc!r}", flush=True)


def export_model_availability(provider: Any = None, layout: Optional[Mapping[str, Any]] = None) -> Optional[dict[str, bool]]:
    """{key: bool} the export model used: prepared provider static availability, else GUI flags."""
    try:
        static = getattr(getattr(provider, "cache", None), "static", None)
        flags = getattr(static, "indicator_availability", None)
        if flags:
            return {str(k): bool(v) for k, v in flags.items()}
    except Exception:
        pass
    flags = (layout or {}).get("_indicator_availability") if isinstance(layout, Mapping) else None
    return {str(k): bool(v) for k, v in flags.items()} if flags else None


def check_availability(layout: Mapping[str, Any], *, telemetry: Any = None, **sources: Any) -> dict[str, tuple[bool, str]]:
    """``compute_indicator_availability`` on the export's own data; never raises (diagnostics)."""
    try:
        from src.indicators.availability import compute_indicator_availability
        return dict(compute_indicator_availability(layout, telemetry=telemetry, **sources))
    except Exception as exc:  # pragma: no cover - defensive
        print(f"[HUD INDICATORS] availability check failed: {exc!r}", flush=True)
        return {}
