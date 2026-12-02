"""Analiza QP po eksporcie (opcjonalny, końcowy etap zadania).

Etap uruchamiany WYŁĄCZNIE po pomyślnym zakończeniu eksportu: wszystkie klatki
zakodowane, live mux audio i finalizacja MP4 zakończone, plik zweryfikowany.
Nie działa równolegle z kompresją, nie modyfikuje ani nie kopiuje MP4.

Źródło danych: istniejący analizator składni bitstreamu ``src.qp_analyzer``.
Wynik jest przyjmowany jako rzeczywisty QP tylko wtedy, gdy analizator oznaczy go
jako ``EXACT`` (dokładne QP bloków). Wynik ``SLICE_ONLY`` (bazowe SliceQpY przy
``cu_qp_delta_enabled_flag=1``, np. atrapa 26 w nagłówkach slice Intel oneVPL)
NIE jest prezentowany jako QP — zadanie dostaje status ``unavailable`` z opisem.
Nie stosujemy wartości domyślnych, szacowanych ani QP raportowanego przez oneVPL.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

# Statusy etapu (ExportJob.qp_analysis_status)
QP_OFF = "off"
QP_PENDING = "pending"
QP_RUNNING = "running"
QP_DONE = "done"
QP_UNAVAILABLE = "unavailable"
QP_ERROR = "error"
QP_CANCELLED = "cancelled"
QP_INTERRUPTED = "interrupted"
QP_TERMINAL = {QP_DONE, QP_UNAVAILABLE, QP_ERROR, QP_CANCELLED, QP_INTERRUPTED}


def _exclusive_open_ok(path: Path) -> bool:
    """True when no other handle holds the file (Windows share-mode 0 probe)."""
    if os.name != "nt":
        return True
    GENERIC_READ = 0x80000000
    OPEN_EXISTING = 3
    FILE_ATTRIBUTE_NORMAL = 0x80
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = ctypes.c_void_p
    handle = kernel32.CreateFileW(str(path), GENERIC_READ, 0, None, OPEN_EXISTING,
                                  FILE_ATTRIBUTE_NORMAL, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        return False
    kernel32.CloseHandle(ctypes.c_void_p(handle))
    return True


def wait_output_closed(path: Path, timeout_s: float = 10.0,
                       cancel_event: Optional[threading.Event] = None) -> bool:
    """Wait until every output handle to ``path`` is closed (bounded)."""
    deadline = time.monotonic() + max(0.0, timeout_s)
    while True:
        if _exclusive_open_ok(path):
            return True
        if time.monotonic() >= deadline or (cancel_event is not None and cancel_event.is_set()):
            return False
        time.sleep(0.1)


def verify_final_mp4(path: Path, ffprobe: str) -> tuple[bool, dict, str]:
    """Read-only completeness check of the finished MP4 (moov present, HEVC video, frames > 0)."""
    info: dict = {}
    if not path.is_file():
        return False, info, f"Plik nie istnieje: {path}"
    info["size_bytes"] = path.stat().st_size
    if info["size_bytes"] <= 0:
        return False, info, "Plik MP4 jest pusty."
    cmd = [ffprobe, "-v", "error", "-show_entries",
           "format=duration:stream=index,codec_type,codec_name,nb_frames",
           "-of", "json", str(path)]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as exc:
        return False, info, f"ffprobe: {exc}"
    if p.returncode != 0:
        return False, info, (p.stderr or "ffprobe error").strip()[:400]
    try:
        data = json.loads(p.stdout or "{}")
    except ValueError as exc:
        return False, info, f"ffprobe JSON: {exc}"
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    info["has_audio"] = any(s.get("codec_type") == "audio" for s in data.get("streams", []))
    try:
        info["duration_s"] = float((data.get("format") or {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        info["duration_s"] = 0.0
    if video is None:
        return False, info, "Brak strumienia wideo w MP4."
    info["codec"] = str(video.get("codec_name") or "")
    try:
        info["nb_frames"] = int(video.get("nb_frames") or 0)
    except (TypeError, ValueError):
        info["nb_frames"] = 0
    if info["duration_s"] <= 0:
        return False, info, "MP4 bez poprawnego czasu trwania (niekompletny kontener)."
    return True, info, ""


def qp_reports_dir() -> Path:
    base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    return base / "SportCamHUD" / "qp_analysis"


def run_post_export_qp_analysis(
    output_path: str | Path,
    *,
    job_id: str = "",
    cancel_event: Optional[threading.Event] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    ffprobe_exe: Optional[str] = None,
    ffmpeg_exe: Optional[str] = None,
    report_dir: Optional[Path] = None,
    total_frames_cb: Optional[Callable[[int], None]] = None,
) -> dict:
    """Run the existing bitstream QP analyzer on the finished MP4.

    Returns a JSON-serialisable summary. ``status`` is one of
    done / unavailable / error / cancelled. ``avg/min/max`` are populated only
    for ``done`` (real block QP); never a default or Slice-QP substitute.
    """
    from src import qp_analyzer

    path = Path(output_path)
    started = time.time()
    summary: dict = {
        "job_id": job_id,
        "output_path": str(path),
        "status": QP_ERROR,
        "avg": None, "min": None, "max": None,
        "frames": 0, "elapsed_s": 0.0,
        "accuracy": "", "codec": "", "error": "", "warnings": [],
        "started_at": started, "report_path": "",
    }
    ffprobe = ffprobe_exe or qp_analyzer._resolve_tool("ffprobe")
    ffmpeg = ffmpeg_exe or qp_analyzer._resolve_tool("ffmpeg")

    if not wait_output_closed(path, cancel_event=cancel_event):
        if cancel_event is not None and cancel_event.is_set():
            summary["status"] = QP_CANCELLED
            summary["error"] = "Anulowano analizę QP."
        else:
            summary["error"] = "Plik MP4 jest nadal otwarty przez inny proces."
        return _finish(summary, started, report_dir)
    ok, info, why = verify_final_mp4(path, ffprobe)
    summary["mp4"] = info
    if total_frames_cb is not None and info.get("nb_frames"):
        total_frames_cb(int(info["nb_frames"]))
    if not ok:
        summary["error"] = f"Weryfikacja MP4 przed analizą QP nie powiodła się: {why}"
        return _finish(summary, started, report_dir)
    if info.get("codec") != "hevc":
        summary["status"] = QP_UNAVAILABLE
        summary["codec"] = info.get("codec", "")
        summary["error"] = f"Analiza QP po eksporcie obsługuje HEVC (kodek pliku: {info.get('codec') or '—'})."
        return _finish(summary, started, report_dir)

    res = qp_analyzer.analyze_qp(path, ffprobe_exe=ffprobe, ffmpeg_exe=ffmpeg,
                                 progress_cb=progress_cb, cancel_event=cancel_event)
    summary["codec"] = res.codec
    summary["frames"] = int(res.frames)
    summary["accuracy"] = res.accuracy
    summary["warnings"] = list(res.warnings)
    if res.accuracy == "CANCELLED" or (cancel_event is not None and cancel_event.is_set()):
        summary["status"] = QP_CANCELLED
        summary["error"] = "Anulowano analizę QP."
    elif res.error:
        summary["error"] = res.error
    elif res.ok and res.exact_block_qp and res.accuracy == "EXACT":
        summary["status"] = QP_DONE
        summary["avg"] = float(res.avg)
        summary["min"] = int(res.minimum)
        summary["max"] = int(res.maximum)
        summary["median"] = res.median
        summary["histogram"] = {str(k): v for k, v in sorted(res.histogram.items())}
        summary["frame_qp_avg"] = [round(v, 3) for v in res.frame_qp_avg]
    else:
        summary["status"] = QP_UNAVAILABLE
        summary["error"] = (
            "Rzeczywiste QP niedostępne: strumień używa cu_qp_delta (QP per-CU w CABAC), "
            "a analizator składni odczytuje tylko bazowe Slice QP — nie jest ono "
            "prezentowane jako QP."
        )
    return _finish(summary, started, report_dir)


def _finish(summary: dict, started: float, report_dir: Optional[Path]) -> dict:
    summary["elapsed_s"] = round(time.time() - started, 3)
    summary["finished_at"] = time.time()
    try:
        directory = Path(report_dir) if report_dir is not None else qp_reports_dir()
        directory.mkdir(parents=True, exist_ok=True)
        name = summary.get("job_id") or (
            f"{Path(summary['output_path']).stem or 'export'}_{time.strftime('%Y%m%d_%H%M%S', time.localtime(started))}")
        report = directory / f"{name}.qp.json"
        tmp = report.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, report)
        summary["report_path"] = str(report)
    except OSError as exc:
        print(f"[QP POST] report write failed: {exc}", flush=True)
    print(
        f"[QP POST] status={summary['status']} frames={summary['frames']} avg={summary['avg']} "
        f"min={summary['min']} max={summary['max']} accuracy={summary['accuracy']} "
        f"elapsed={summary['elapsed_s']:.2f}s error='{summary['error']}' report={summary['report_path']}",
        flush=True,
    )
    return summary


def format_qp_summary_lines(status: str, result: dict, error: str = "", *, translate=str.format) -> list[str]:
    """Human-readable lines for the queue job details."""
    result = result or {}
    if status in (QP_OFF, "", None):
        return []
    if status == QP_PENDING:
        return [translate("Analiza QP: oczekuje")]
    if status == QP_RUNNING:
        return [translate("Analiza QP: w toku")]
    if status == QP_DONE:
        lines = [
            translate("Analiza QP: śr {0:.2f}, min {1}, max {2}", result.get("avg"), result.get("min"), result.get("max")),
            translate("Analiza QP: {0} klatek, czas {1:.1f} s", result.get("frames", 0), float(result.get("elapsed_s") or 0)),
        ]
    elif status == QP_UNAVAILABLE:
        lines = [translate("Analiza QP: niedostępna — {0}", error or result.get("error", ""))]
    elif status == QP_CANCELLED:
        lines = [translate("Analiza QP: anulowana (plik MP4 bez zmian)")]
    elif status == QP_INTERRUPTED:
        lines = [translate("Analiza QP: przerwana (restart aplikacji)")]
    else:
        lines = [translate("Analiza QP: błąd — {0}", error or result.get("error", ""))]
    if result.get("report_path"):
        lines.append(translate("Raport QP: {0}", result["report_path"]))
    return lines
