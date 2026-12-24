"""Per-attempt work files for exports (shared by every backend).

Each export attempt writes to its own work file named after the job and the attempt, so a leftover
partial MP4 from an earlier attempt can never block (or be mistaken for) the new export. Earlier
partials are left on disk untouched: they may hold recoverable material.

Three kinds of file are distinguished:
  * previous partial  - ``<final>.<job>-<attempt>.tmp.mp4`` / ``.part`` of an earlier attempt (kept, listed in the log)
  * current work file - the path returned by :func:`new_attempt_path` for this attempt
  * finished MP4      - the requested output; only written by atomic promotion of a verified work file
"""
from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Optional

# Set by the render entrypoint (queue job id, or "" for a direct export).
CURRENT_JOB_ID: str = ""


def set_current_job_id(job_id: Optional[str]) -> None:
    global CURRENT_JOB_ID
    CURRENT_JOB_ID = str(job_id or "")


def attempt_token() -> str:
    job = (CURRENT_JOB_ID or "direct")[:8]
    return f"{job}-{time.strftime('%H%M%S')}-{uuid.uuid4().hex[:4]}"


def new_attempt_path(final_path: str | Path, suffix: str) -> str:
    """``film.mp4`` + ``.tmp.mp4`` -> ``film.<job>-<time>-<rnd>.tmp.mp4`` (same folder, unique per attempt)."""
    final = Path(final_path)
    return str(final.with_name(f"{final.stem}.{attempt_token()}{suffix}"))


def list_prior_partials(final_path: str | Path) -> list[Path]:
    """Work files of earlier attempts for this output (both legacy and per-attempt names)."""
    final = Path(final_path)
    found: list[Path] = []
    try:
        for p in final.parent.iterdir():
            n = p.name
            if not n.startswith(final.stem + "."):
                continue
            if n.endswith((".tmp.mp4", ".part", ".part.mp4")) and p != final:
                found.append(p)
    except OSError:
        pass
    return sorted(found)


def log_prior_partials(final_path: str | Path, log=print) -> list[Path]:
    prior = list_prior_partials(final_path)
    for p in prior:
        try:
            size = p.stat().st_size
        except OSError:
            size = -1
        log(f"[PARTIAL KEPT] previous partial left untouched: {p} ({size} B)", flush=True)
    return prior


def discard_cancelled_attempt(work_path: str | Path, final_path: str | Path, log=print,
                              attempts: int = 30, delay_s: float = 0.1) -> str:
    """Delete the work file created by THIS cancelled attempt (P10.43).

    Only the exact per-attempt path from :func:`new_attempt_path` is touched: never the requested
    output, never partials of earlier attempts and never any other user file. Windows may hold the
    handle briefly after the mux process exits, so the unlink is retried. Returns ``removed``,
    ``absent``, ``refused`` (path is not this attempt's work file) or ``locked``.
    """
    work, final = Path(work_path), Path(final_path)
    if (work == final or work.parent != final.parent or not work.name.startswith(final.stem + ".")
            or not work.name.endswith(".tmp.mp4")):
        log(f"[CANCEL CLEANUP] refused: {work} is not a per-attempt work file of {final.name}", flush=True)
        return "refused"
    for i in range(max(1, attempts)):
        try:
            work.unlink()
            log(f"[CANCEL CLEANUP] removed cancelled attempt work file: {work}", flush=True)
            return "removed"
        except FileNotFoundError:
            return "absent"
        except PermissionError:
            if i + 1 < attempts:
                time.sleep(delay_s)
        except OSError:
            break
    log(f"[CANCEL CLEANUP] could not remove cancelled attempt work file (locked): {work}", flush=True)
    return "locked"


def discard_unplayable_attempt(work_path: str | Path, final_path: str | Path, ffprobe: str | Path, log=print) -> str:
    """After a failed attempt: keep its work file when it plays, otherwise delete it (P10.61F2).

    An MP4 without its index (FFmpeg died before writing ``moov``) holds nothing the user can open.
    Returns ``kept`` or the result of :func:`discard_cancelled_attempt`.
    """
    from src.ffmpeg.render_errors import validate_partial_output
    if validate_partial_output(ffprobe, work_path)[0]:
        log(f"[PARTIAL KEPT] playable part of the failed attempt: {work_path}", flush=True)
        return "kept"
    return discard_cancelled_attempt(work_path, final_path, log)


def orient_partial(path: str | Path, width: int, height: int, rot180: bool) -> str:
    """Best-effort: write the 180° display matrix into a finalized (moov present) partial MP4.

    Metadata only - frames are never rotated. Returns one of:
    ``no_rotation`` (nothing needed), ``oriented`` (matrix written and re-read OK),
    ``not_finalized`` (container has no readable moov yet / structure unexpected; file untouched).
    """
    if not rot180:
        return "no_rotation"
    from src.ffmpeg.displaymatrix import verify_rotation_180_displaymatrix, write_rotation_180_displaymatrix
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return "not_finalized"
    try:
        if verify_rotation_180_displaymatrix(p, width, height):
            return "oriented"
        if write_rotation_180_displaymatrix(p, width, height) and verify_rotation_180_displaymatrix(p, width, height):
            return "oriented"
    except Exception:
        pass
    return "not_finalized"
