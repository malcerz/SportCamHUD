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
) -> list[dict[str, Any]]:
    """Build one record per configured indicator from the FINAL layout.

    ``submitted_keys``: keys the backend actually passed to its renderer (``None`` when the
    backend does not report submissions; statuses then stay CONFIGURED/SKIPPED).
    ``submit_ok``: the renderer accepted the submission call.
    ``availability_reasons``: {key: reason} from the availability engine (may be empty).
    ``submission_reported``: False for backends that cannot confirm submission per key.
    """
    global_cfg = layout.get("global") or {}
    global_font = global_cfg.get("font", "Arial")
    outline = global_cfg.get("text_outline")
    avail_flags = layout.get("_indicator_availability") or {}
    reasons = dict(availability_reasons or {})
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
        rec["source"] = _source_from_reason(reason_text) or _fmt(cfg.get("source") or "auto")

        if not rec["visible"]:
            rec["status"], rec["reason"] = STATUS_SKIPPED, "disabled in layout (enabled=false)"
        elif avail_flags.get(key, True) is False:
            rec["status"], rec["reason"] = STATUS_SKIPPED, reason_text or "data unavailable (availability=false)"
        elif submission_reported and key not in submitted:
            rec["status"], rec["reason"] = STATUS_SKIPPED, "no renderer descriptor built for this indicator"
        elif submission_reported and not submit_ok:
            rec["status"], rec["reason"] = STATUS_SKIPPED, "renderer rejected the indicator submission"
        elif submission_reported:
            rec["status"] = STATUS_SUBMITTED
        records.append(rec)
    return records


def format_indicator_section(records: list[dict[str, Any]], *, backend: str,
                             submission_reported: bool = True) -> list[str]:
    configured = len(records)
    active = sum(1 for r in records if r["status"] != STATUS_SKIPPED and r["visible"])
    skipped = sum(1 for r in records if r["status"] == STATUS_SKIPPED)
    submitted = sum(1 for r in records if r["status"] == STATUS_SUBMITTED)
    lines = [
        "[HUD INDICATORS]",
        f"Backend: {backend}",
        f"Configured: {configured}",
        f"Active: {active}",
        f"Skipped: {skipped}",
    ]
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
    configured = len(records)
    submitted = sum(1 for r in records if r["status"] == STATUS_SUBMITTED)
    skipped = sum(1 for r in records if r["status"] == STATUS_SKIPPED)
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
