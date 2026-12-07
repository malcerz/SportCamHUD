"""Export Queue — kolejka zadań renderowania z opcjonalnym automatycznym uploadem YouTube.

Architektura:
    Render #1 ── DONE ──→ Upload YT #1 ── DONE
                      \\
                       └─→ Render #2 ── DONE ──→ Upload YT #2

Reguły:
    MAX_CONCURRENT_RENDERS = 1
    MAX_CONCURRENT_YOUTUBE_UPLOADS = 1
    Render #2 NIE czeka na zakończenie Upload #1.

Persystencja: export_queue.json w katalogu AppData (SportCamHUD).
Credentiale YouTube: youtube_client_secret.json + youtube_token.json w tym samym katalogu.
NIE commituj plików credentiali!
"""

from __future__ import annotations

import copy
import json
import logging
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from src.export_paths import requires_deferred_validation

log = logging.getLogger(__name__)

# Feature flags for YouTube upload
ENABLE_YOUTUBE_UPLOAD_UI: bool = False
ENABLE_YOUTUBE_UPLOAD: bool = False
YOUTUBE_UPLOAD_FEATURE_ENABLED: bool = False


# ─────────────────────────────────────────────────────────────────────────────
# Tracing & Diagnostics
# ─────────────────────────────────────────────────────────────────────────────

from src.gui.diagnostic_trace import append_trace


def log_queue_trace(
    event: str,
    *,
    job_id: str = "",
    output_path: str = "",
    input_videos: list | None = None,
    extra: str = "",
) -> None:
    """Jednorazowe i strukturalne logowanie cyklu życia kolejki eksportu.
    
    Wymagane punkty:
    [QUEUE START], [QUEUE PICK JOB], [QUEUE SNAPSHOT RESOLVE], [QUEUE DISPATCH],
    [RENDER WORKER START], [FFMPEG START], [FIRST FRAME], [QUEUE PROGRESS], [RENDER DONE]
    """
    now = time.time()
    tname = threading.current_thread().name
    tid = threading.current_thread().ident
    dt_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    v_str = str(input_videos or [])
    line = f"[{event}] ts={dt_str} ({now:.4f}) thread={tname}/{tid} job_id={job_id} output_path={output_path} input_videos={v_str} {extra}".strip()
    print(line, flush=True)
    from src.sc_h_env import sc_h_env

    if sc_h_env("QUEUE_TRACE") != "1":
        return
    try:
        from src.msix_runtime import get_user_logs_dir, is_msix_packaged
        trace_path = (get_user_logs_dir() / "queue_trace.txt") if is_msix_packaged() else Path("scratch/amd_queue_zero/queue_trace.txt")
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        record = (line + "\n").encode("utf-8")
        append_trace(trace_path, record, 8 * 1024 * 1024)
    except Exception as exc:
        print(f"[log_queue_trace] Error writing trace: {exc}", flush=True)


def validate_job_snapshot(job: ExportJob, *, translate=str.format) -> tuple[bool, str]:
    """Sprawdź integralność snapshotu zadania przed rozpoczęciem renderingu."""
    if not job.video_paths:
        return False, translate("Brak ścieżek plików wideo (input_videos pusty)")
    for vp in job.video_paths:
        if not str(vp).strip():
            return False, translate("Pusta ścieżka pliku wideo")
        p = Path(vp)
        if not p.exists():
            return False, translate("Plik wideo źródłowy nie istnieje: {0}", p)
    for label, src in (("FIT", job.fit_path), ("GPX", job.gpx_path)):
        if src and not Path(src).is_file():
            return False, translate("Plik {0} zadania nie istnieje: {1}", label, src)
    if not str(job.output_path).strip():
        return False, translate("Pusta ścieżka pliku wyjściowego (output_path)")
    out_p = Path(job.output_path)
    if not out_p.is_absolute():
        return False, translate("Nierozstrzygnięta ścieżka pliku wyjściowego: {0}", out_p)
    if out_p.parent and requires_deferred_validation(out_p.parent):
        # Network/removable media are checked by the render worker, never by
        # the GUI dispatch path. This also avoids implicit mkdir on those drives.
        pass
    elif out_p.parent and not out_p.parent.is_dir():
        return False, translate("Katalog wyjściowy nie istnieje: {0}", out_p.parent)
    if not isinstance(job.layout, dict) or not job.layout:
        return False, translate("Brak lub nieprawidłowy snapshot layoutu (layout pusty)")
    return True, ""



def queue_summary_counts(jobs) -> dict:
    """Terminal-state counters; an error is never counted as a success."""
    c = {"total": len(jobs), "queued": 0, "running": 0, "done": 0, "error": 0, "cancelled": 0, "interrupted": 0}
    for j in jobs:
        st = j.render_status
        if st == "queued":
            c["queued"] += 1
        elif st in ("running", "preparing", "waiting_ready", "finalizing", "qp_analysis"):
            c["running"] += 1
        elif st in c:
            c[st] += 1
    return c


def queue_summary_text(jobs, *, translate=str.format) -> str:
    c = queue_summary_counts(jobs)
    parts = [translate("pusta")] if not c["total"] else [translate("{0} zadań", c["total"])]
    for key, label in (("running", "{0} renderowanie"), ("queued", "{0} oczekuje"), ("done", "{0} ukończone"),
                       ("error", "{0} z błędem"), ("cancelled", "{0} anulowane"), ("interrupted", "{0} przerwane")):
        if c[key]:
            parts.append(translate(label, c[key]))
    return translate("Kolejka: {0}", ", ".join(parts))


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _appdata_dir() -> Path:
    """Zwraca katalog AppData\\Roaming\\SportCamHUD (lub izolowany dla Store MSIX)."""
    from src.msix_runtime import get_user_roaming_dir
    d = get_user_roaming_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_output_path(path: str, *, probe_remote: bool = False) -> str:
    """Jeśli plik już istnieje, dodaje sufiks _001, _002, …"""
    p = Path(path)
    if requires_deferred_validation(p.parent) and not probe_remote:
        # Probing a UNC/removable target here would block the GUI. The render
        # worker will validate it before opening the output.
        return str(p)
    if not p.exists():
        return str(p)
    stem = p.stem
    suffix = p.suffix
    parent = p.parent
    for i in range(1, 999):
        candidate = parent / f"{stem}_{i:03d}{suffix}"
        if not candidate.exists():
            return str(candidate)
    return str(parent / f"{stem}_{int(time.time())}{suffix}")


# ─────────────────────────────────────────────────────────────────────────────
# ExportJob
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ExportJob:
    """Snapshot jednego zadania renderowania (immutable po dodaniu do kolejki)."""

    # Identyfikator
    job_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    # Pliki źródłowe (snapshot; zmiany po dodaniu do kolejki nie wpływają)
    video_paths: list = field(default_factory=list)  # list[str]
    fit_path: str = ""
    gpx_path: str = ""
    external_gpmf_path: str = ""  # User-supplied external JSON only (never generated cache)
    telemetry_cache_key: str = "" # Optional cache hint; cache reconstructed on miss if needed

    # Konfiguracja renderowania (deep-copy layoutu + opcji w momencie dodania)
    layout: dict = field(default_factory=dict)
    options: dict = field(default_factory=dict)   # encoder, bitrate, resolution, …

    # Plik wyjściowy
    output_path: str = "output.mp4"

    # YouTube (opcjonalne)
    yt_enabled: bool = False
    yt_title: str = ""
    yt_privacy: str = "private"    # "private" | "unlisted" | "public"
    yt_description: str = ""
    yt_video_id: str = ""          # wypełniane po udanym uploadzie

    # Stan renderowania
    render_status: str = "queued"   # queued | preparing | running | done | error | cancelled | interrupted
    render_progress: float = 0.0    # 0..1
    render_error: str = ""
    render_error_payload: dict = field(default_factory=dict)
    # P10.57D3: numer próby renderu (rośnie przy każdym podjęciu zadania przez scheduler,
    # także po Retry). Callbacki niosą swój numer próby; spóźnione są ignorowane.
    render_attempt: int = 0

    # Stan uploadu
    upload_status: str = "idle"     # idle | waiting | running | done | error | interrupted
    upload_progress: float = 0.0    # 0..1
    upload_error: str = ""

    # Czasy
    created_at: float = field(default_factory=time.time)
    render_started_at: Optional[float] = None
    render_finished_at: Optional[float] = None
    upload_started_at: Optional[float] = None
    upload_finished_at: Optional[float] = None

    # Statystyki po ukończeniu eksportu (izolowane per-job)
    render_elapsed_s: float = 0.0
    frame_render_elapsed_s: float = 0.0
    finalization_elapsed_s: float = 0.0
    effective_fps: float = 0.0
    average_fps: float = 0.0
    # Legacy queue-file compatibility only; production no longer populates QP.
    average_qp: Optional[float] = None
    codec: str = ""
    actual_adapter: str = ""
    actual_encoder: str = ""
    quant_metric: str = ""
    quant_avg: Optional[float] = None
    quant_min: Optional[int] = None
    quant_max: Optional[int] = None
    quant_samples: Optional[int] = None
    is_expanded: bool = False
    # GPU power measured for THIS job (NVML/ADLX snapshot taken at the end; None = no data, never a fake 0).
    power_avg_w: Optional[float] = None
    power_max_w: Optional[float] = None
    power_energy_wh: Optional[float] = None
    power_source: str = ""
    power_samples: int = 0
    power_partial: bool = False  # cancelled / failed run: the figures cover only the part that ran
    # Separate CPU Package Power snapshot when measured independently from GPU Board Power.
    cpu_power_avg_w: Optional[float] = None
    cpu_power_max_w: Optional[float] = None
    cpu_power_energy_wh: Optional[float] = None
    cpu_power_source: str = ""
    cpu_power_samples: int = 0
    cpu_power_partial: bool = False
    # Analiza QP po eksporcie — snapshot ustawienia z chwili dodania zadania.
    # render_status == "qp_analysis" oznacza końcowy etap tego zadania (MP4 już gotowy).
    qp_analysis_enabled: bool = False
    qp_analysis_status: str = "off"  # off | pending | running | done | unavailable | error | cancelled | interrupted
    qp_analysis_progress: float = 0.0  # 0..1 (z licznika klatek analizatora)
    qp_analysis_frames_done: int = 0
    qp_analysis_frames_total: int = 0
    qp_analysis_started_at: Optional[float] = None
    qp_analysis_error: str = ""
    qp_analysis_result: dict = field(default_factory=dict)  # podsumowanie (bez serii per-klatka)

    def __post_init__(self) -> None:
        if not self.qp_analysis_enabled and isinstance(self.options, dict):
            self.qp_analysis_enabled = self.options.get("qp_analysis_after_export") is True
        if self.qp_analysis_enabled and self.qp_analysis_status == "off":
            self.qp_analysis_status = "pending"
        self.video_paths = [str(p) for p in (self.video_paths or [])]
        if self.fit_path:
            self.fit_path = str(self.fit_path)
        if self.gpx_path:
            self.gpx_path = str(self.gpx_path)
        if self.output_path:
            self.output_path = str(self.output_path)
        if not self.telemetry_cache_key and self.video_paths:
            try:
                from src.telemetry_cache_manager import compute_source_key
                self.telemetry_cache_key = compute_source_key(self.video_paths[0])
            except Exception:
                pass

    def display_name(self) -> str:
        """Krótka nazwa do wyświetlenia w UI."""
        if self.video_paths:
            base = Path(self.video_paths[-1]).name
        else:
            base = "???"
        out = Path(self.output_path).name
        return f"{base} → {out}"

    def is_active(self) -> bool:
        # waiting_ready: the job holds the render slot while its project is prepared.
        return self.render_status in ("waiting_ready", "preparing", "running", "finalizing", "qp_analysis") or self.upload_status == "running"

    def is_done(self) -> bool:
        """True gdy render AND upload (jeśli włączony) zakończone."""
        r_ok = self.render_status in ("done", "error", "cancelled", "interrupted")
        if not r_ok:
            return False
        if self.yt_enabled:
            return self.upload_status in ("done", "error", "interrupted")
        return True


# ─────────────────────────────────────────────────────────────────────────────
# YouTubeUploader
# ─────────────────────────────────────────────────────────────────────────────

_YT_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
_YT_CHUNK_SIZE = 256 * 1024  # 256 KB


class YouTubeUploader:
    """Resumable upload pliku MP4 na YouTube.

    Wymaga:
        pip install google-api-python-client google-auth-oauthlib

    Credentiale:
        %APPDATA%\\SportCamHUD\\youtube_client_secret.json
        %APPDATA%\\SportCamHUD\\youtube_token.json  (generowany przy pierwszym uruchomieniu)
    """

    SECRET_FILE = "youtube_client_secret.json"
    TOKEN_FILE = "youtube_token.json"

    def __init__(self) -> None:
        self._appdata = _appdata_dir()

    def _check_deps(self) -> None:
        try:
            import googleapiclient  # noqa: F401
            import google_auth_oauthlib  # noqa: F401
        except ImportError as e:
            raise RuntimeError(
                "Brak bibliotek YouTube API. Zainstaluj:\n"
                "  pip install google-api-python-client google-auth-oauthlib\n"
                f"Szczegóły: {e}"
            ) from e

    def _build_service(self):
        """Zwraca autoryzowany zasób YouTube Data API v3."""
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build

        secret_path = self._appdata / self.SECRET_FILE
        token_path = self._appdata / self.TOKEN_FILE

        if not secret_path.exists():
            raise FileNotFoundError(
                f"Brak pliku client_secret: {secret_path}\n"
                "Pobierz go z Google Cloud Console i zapisz w:\n"
                f"  {self._appdata}"
            )

        creds = None
        if token_path.exists():
            creds = Credentials.from_authorized_user_file(str(token_path), _YT_SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(secret_path), _YT_SCOPES
                )
                creds = flow.run_local_server(port=0)
            token_path.write_text(creds.to_json(), encoding="utf-8")

        return build("youtube", "v3", credentials=creds)

    def upload(
        self,
        file_path: str,
        title: str,
        description: str,
        privacy: str,
        on_progress: Optional[Callable[[float], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> str:
        """Prześlij plik na YouTube. Zwraca video_id."""
        self._check_deps()
        from googleapiclient.http import MediaFileUpload

        service = self._build_service()
        media = MediaFileUpload(
            file_path,
            mimetype="video/mp4",
            resumable=True,
            chunksize=_YT_CHUNK_SIZE,
        )
        body = {
            "snippet": {
                "title": title or Path(file_path).stem,
                "description": description or "",
                "categoryId": "17",  # Sports
            },
            "status": {
                "privacyStatus": privacy or "private",
            },
        }
        request = service.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media,
        )

        response = None
        while response is None:
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Upload anulowany")
            status, response = request.next_chunk()
            if status and on_progress:
                try:
                    on_progress(status.progress())
                except Exception:
                    pass

        video_id = response.get("id", "")
        log.info("[YT Upload] Done: video_id=%s", video_id)
        return video_id


# ─────────────────────────────────────────────────────────────────────────────
# ExportQueue
# ─────────────────────────────────────────────────────────────────────────────

QUEUE_FILE = "export_queue.json"
QUEUE_FORMAT_NAME = "SportCamHUD Export Queue"
QUEUE_FORMAT_VERSION = 1

_RENDER_TERMINAL = {"done", "error", "cancelled", "interrupted"}
_UPLOAD_TERMINAL = {"idle", "done", "error", "interrupted"}  # idle = YT not enabled
# A render attempt that reached one of these states has had its terminal transition.
_RENDER_FINISHED = {"done", "error", "cancelled", "interrupted", "qp_analysis"}
WATCHDOG_START_ERROR = "Render worker did not start"


@dataclass
class _RenderSlot:
    """The single render slot, owned by exactly one attempt of one job (P10.57D3).

    The slot is released only when its own attempt is terminal, the post-export QP
    stage (if any) is over and — when the host manages the release — the render
    worker thread has exited and the GUI has confirmed it is idle again.
    """

    job_id: str
    attempt: int
    terminal: bool = False
    worker_started: bool = False
    worker_exited: bool = False
    host_released: bool = False
    qp_running: bool = False
    watchdog_flagged: bool = False  # provisional start-watchdog error (host mode only)


class ExportQueue:
    """Kolejka eksportu z harmonogramem render/upload.

    Użycie:
        queue = ExportQueue(signals=get_signals())
        queue.set_render_callback(fn)   # fn(job) — uruchamia rendering
        queue.start()
        queue.add_job(job)
    """

    _queue_progress_update_count: int = 0
    _queue_gui_refresh_count: int = 0

    @classmethod
    def get_queue_progress_update_count(cls) -> int:
        return cls._queue_progress_update_count

    @classmethod
    def get_queue_gui_refresh_count(cls) -> int:
        return cls._queue_gui_refresh_count

    @classmethod
    def reset_queue_diagnostic_counters(cls) -> None:
        cls._queue_progress_update_count = 0
        cls._queue_gui_refresh_count = 0

    def __init__(self, signals=None, appdata_dir: Optional[Path] = None) -> None:
        self._signals = signals
        self._lock = threading.Lock()
        self._jobs: list[ExportJob] = []
        self._paused = True
        self._stopped = False
        self._render_cb: Optional[Callable[[ExportJob], None]] = None
        # Host-managed release: the slot also waits for the worker exit and the GUI idle ack.
        self._host_release = False
        self._active_render_id: Optional[str] = None
        self._slot: Optional[_RenderSlot] = None
        self._qp_seq = 0
        self._qp_active: Optional[tuple[str, int]] = None
        self._active_upload_id: Optional[str] = None
        self._scheduler_event = threading.Event()
        self._scheduler_thread: Optional[threading.Thread] = None
        self._on_job_updated_cb: Optional[Callable[[ExportJob], None]] = None
        self._cancel_upload_event = threading.Event()
        self._qp_cancel_event = threading.Event()
        self._qp_thread: Optional[threading.Thread] = None
        self._appdata = Path(appdata_dir) if appdata_dir is not None else _appdata_dir()
        self._queue_path = self._appdata / QUEUE_FILE
        self._load_persisted()

    # ── Public API ────────────────────────────────────────────────────────

    def set_render_callback(self, fn: Callable[[ExportJob], None], *, host_release: bool = False) -> None:
        """Callback wywoływany gdy scheduler chce uruchomić render jobu.

        ``host_release=True``: the host (GUI) confirms with :meth:`notify_host_released`
        that it is idle again and the render worker reports :meth:`notify_worker_exited`;
        only then is the render slot handed to the next job.
        """
        self._render_cb = fn
        with self._lock:
            self._host_release = bool(host_release)

    def set_on_job_updated(self, fn: Callable[[ExportJob], None]) -> None:
        """Callback wywoływany po każdej zmianie stanu jobu (z wątku kolejki)."""
        self._on_job_updated_cb = fn

    def start(self) -> None:
        """Uruchom / wznów przetwarzanie kolejki."""
        with self._lock:
            if self._stopped:
                return
            self._paused = False
        log_queue_trace("QUEUE START", extra="queue_resumed=True")
        self._wake_scheduler()
        if self._scheduler_thread is None or not self._scheduler_thread.is_alive():
            self._scheduler_thread = threading.Thread(
                target=self._scheduler_loop,
                daemon=True,
                name="SC_H-ExportQueue",
            )
            self._scheduler_thread.start()
        sig = getattr(self._signals, "sig_queue_started", None)
        if sig:
            sig.emit()

    def pause(self) -> None:
        """Wstrzymaj — aktywny render dobiegnie końca, nowe nie startują."""
        with self._lock:
            self._paused = True
        sig = getattr(self._signals, "sig_queue_paused", None)
        if sig:
            sig.emit()

    def stop(self) -> None:
        """Zatrzymaj kolejkę (nie można wznowić bez nowego startu)."""
        with self._lock:
            self._stopped = True
            self._paused = True
        self._cancel_upload_event.set()
        self._qp_cancel_event.set()
        self._wake_scheduler()

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    @property
    def is_running(self) -> bool:
        with self._lock:
            return not self._paused and not self._stopped

    def add_job(self, job: ExportJob) -> None:
        """Dodaj nowy job na koniec kolejki."""
        # Zabezpiecz ścieżkę wyjściową przed nadpisaniem
        job.output_path = _safe_output_path(job.output_path)
        with self._lock:
            self._jobs.append(job)
        self._persist()
        self._notify_updated(job)
        self._wake_scheduler()
        log.info("[Queue] add_job id=%s out=%s", job.job_id, job.output_path)

    def update_job_output_path(self, job_id: str, output_path: str) -> bool:
        """Atomically update a queued destination after deferred collision checks."""
        with self._lock:
            job = next((item for item in self._jobs if item.job_id == job_id), None)
            if job is None:
                return False
            job.output_path = str(output_path)
            job.options["output"] = job.output_path
            job.options["_resolved_output_path"] = job.output_path
            fallback = job.options.get("_fallback_output_path")
            if fallback:
                job.options["_fallback_output_path"] = str(
                    Path(fallback).with_name(Path(job.output_path).name)
                )
        self._notify_updated(job)
        return True

    def remove_job(self, job_id: str) -> bool:
        """Usuń job (tylko jeśli nie jest aktualnie renderowany)."""
        with self._lock:
            if job_id == self._active_render_id:
                log.warning("[Queue] remove_job: cannot remove active render %s", job_id)
                return False
            before = len(self._jobs)
            self._jobs = [j for j in self._jobs if j.job_id != job_id]
            removed = len(self._jobs) < before
        if removed:
            self._persist()
            self._wake_scheduler()
            self._check_series_finished()
        return removed

    @staticmethod
    def _reset_job_runtime_state(job: ExportJob) -> None:
        """Reset transient execution metrics and restore clean queued state."""
        job.render_status = "queued"
        job.render_progress = 0.0
        job.render_error = ""
        job.render_started_at = None
        job.render_finished_at = None
        job.render_elapsed_s = 0.0
        job.frame_render_elapsed_s = 0.0
        job.finalization_elapsed_s = 0.0
        job.effective_fps = 0.0
        job.average_fps = 0.0
        job.average_qp = None
        job.codec = ""
        job.actual_adapter = ""
        job.actual_encoder = ""
        job.quant_metric = ""
        job.quant_avg = None
        job.quant_min = None
        job.quant_max = None
        job.quant_samples = None
        job.is_expanded = False
        job.power_avg_w = None
        job.power_max_w = None
        job.power_energy_wh = None
        job.power_source = ""
        job.power_samples = 0
        job.power_partial = False
        job.cpu_power_avg_w = None
        job.cpu_power_max_w = None
        job.cpu_power_energy_wh = None
        job.cpu_power_source = ""
        job.cpu_power_samples = 0
        job.cpu_power_partial = False
        job.qp_analysis_status = "pending" if job.qp_analysis_enabled else "off"
        job.qp_analysis_progress = 0.0
        job.qp_analysis_frames_done = 0
        job.qp_analysis_frames_total = 0
        job.qp_analysis_started_at = None
        job.qp_analysis_error = ""
        job.qp_analysis_result = {}
        if job.yt_enabled:
            job.upload_status = "idle"
            job.upload_progress = 0.0
            job.upload_error = ""
            job.upload_started_at = None
            job.upload_finished_at = None
            job.yt_video_id = ""

    def requeue_job(self, job_id: str) -> bool:
        """Resetuj zadanie ze statusem innym niż 'queued' do stanu 'queued' (Oczekuje)."""
        requeued = self.requeue_jobs([job_id])
        return bool(requeued)

    def requeue_jobs(self, job_ids: list[str]) -> list[str]:
        """Resetuj wiele zadań nieaktywnych do stanu 'queued' (Oczekuje) w jednej atomowej operacji."""
        requeued: list[ExportJob] = []
        with self._lock:
            for jid in job_ids:
                if jid == self._active_render_id:
                    log.warning("[Queue] requeue_jobs: nie można zresetować aktywnego renderu %s", jid)
                    continue
                job = None
                for j in self._jobs:
                    if j.job_id == jid:
                        job = j
                        break
                if job is None or job.render_status == "queued" or job.is_active():
                    continue
                self._reset_job_runtime_state(job)
                requeued.append(job)
        if requeued:
            self._persist()
            for j in requeued:
                self._notify_updated(j)
            self._wake_scheduler()
            log.info("[Queue] requeue_jobs reset %d jobs to queued", len(requeued))
        return [j.job_id for j in requeued]

    def get_jobs(self) -> list[ExportJob]:
        """Zwraca płytką kopię listy jobów (thread-safe)."""
        with self._lock:
            return list(self._jobs)

    def get_job(self, job_id: str) -> Optional[ExportJob]:
        """Znajdź job po ID (publiczny accessor)."""
        return self._find_job(job_id)

    def notify_render_started(self, job_id: str, attempt: int | None = None) -> None:
        """Wywołaj gdy worker renderujący faktycznie wystartował (stan: running/RENDERING).

        A start of an older attempt (after Retry) or of an attempt that already has its
        terminal state never changes the job; the slot only remembers that a worker runs.
        """
        changed = False
        stale = False
        with self._lock:
            job = self._find_job_locked(job_id)
            if job is None:
                return
            slot = self._slot
            owns = self._active_render_id == job_id
            if attempt is not None and attempt != job.render_attempt:
                stale = True
            elif slot is not None and owns:
                if attempt is None or attempt == slot.attempt:
                    slot.worker_started = True
                    if not slot.terminal:
                        job.render_status = "running"
                        if slot.watchdog_flagged:
                            slot.watchdog_flagged = False
                            job.render_error = ""
                        changed = True
                else:
                    stale = True
            elif attempt is not None:
                stale = True
            elif job.render_status not in _RENDER_FINISHED:
                job.render_status = "running"
                changed = True
        if stale:
            log_queue_trace("QUEUE STALE CALLBACK", job_id=job_id,
                            extra=f"kind=render_started attempt={attempt} ignored=True")
            return
        if not changed:
            return
        log_queue_trace(
            "RENDER WORKER START",
            job_id=job.job_id,
            output_path=job.output_path,
            input_videos=job.video_paths,
            extra=f"status=running attempt={job.render_attempt}",
        )
        self._persist()
        self._notify_updated(job)

    # ── Render slot ownership (P10.57D3) ─────────────────────────────────

    def _find_job_locked(self, job_id: str) -> Optional[ExportJob]:
        for j in self._jobs:
            if j.job_id == job_id:
                return j
        return None

    def _maybe_release_slot_locked(self) -> bool:
        """Release the slot if its owner attempt is completely over (call under the lock)."""
        s = self._slot
        if s is None or not s.terminal or s.qp_running:
            return False
        if self._host_release:
            if not s.host_released:
                return False
            if s.worker_started and not s.worker_exited:
                return False
        self._slot = None
        if self._active_render_id == s.job_id:
            self._active_render_id = None
        return True

    def _after_slot_release(self, job_id: str, attempt: int | None, cause: str) -> None:
        log_queue_trace("QUEUE SLOT RELEASED", job_id=job_id, extra=f"attempt={attempt} cause={cause}")
        self._wake_scheduler()
        self._check_series_finished()

    def notify_worker_exited(self, job_id: str, attempt: int | None = None) -> bool:
        """The render worker thread of ``attempt`` has finished (called last in its ``finally``)."""
        with self._lock:
            s = self._slot
            if s is None or s.job_id != job_id or (attempt is not None and attempt != s.attempt):
                return False
            s.worker_exited = True
            released = self._maybe_release_slot_locked()
        if released:
            self._after_slot_release(job_id, attempt, "worker_exited")
        return released

    def notify_host_released(self, job_id: str, attempt: int | None = None) -> bool:
        """The GUI is idle again after ``attempt`` (its _end_render() finished or it never started).

        Only accepted for an attempt that already has its terminal state.
        """
        with self._lock:
            s = self._slot
            if s is None or s.job_id != job_id or (attempt is not None and attempt != s.attempt):
                return False
            if not s.terminal:
                return False
            s.host_released = True
            released = self._maybe_release_slot_locked()
        if released:
            self._after_slot_release(job_id, attempt, "host_released")
        return released

    def active_attempt(self) -> Optional[tuple[str, int]]:
        """(job_id, attempt) of the slot owner that has not reached its terminal state yet."""
        with self._lock:
            s = self._slot
            if s is None or s.terminal:
                return None
            return s.job_id, s.attempt

    def slot_awaiting_host(self) -> Optional[tuple[str, int]]:
        """(job_id, attempt) of a terminal slot owner still waiting for the GUI idle ack."""
        with self._lock:
            s = self._slot
            if s is None or not s.terminal or s.host_released:
                return None
            return s.job_id, s.attempt

    def is_current_attempt(self, job_id: str, attempt: int | None) -> bool:
        """True when ``attempt`` of ``job_id`` owns the slot and is not terminal yet."""
        with self._lock:
            s = self._slot
            return (s is not None and s.job_id == job_id and not s.terminal
                    and (attempt is None or attempt == s.attempt))

    def _classify_done_locked(self, job: ExportJob, attempt: int | None) -> str:
        """'transition' | 'duplicate' | 'stale' for a render-done callback (call under the lock)."""
        if attempt is not None and attempt != job.render_attempt:
            return "stale"  # an older attempt (the job was retried since)
        s = self._slot
        if s is not None and self._active_render_id == job.job_id:
            if attempt is not None and attempt != s.attempt:
                return "stale"
            return "duplicate" if s.terminal else "transition"
        if attempt is not None:
            # The attempt does not own the slot: it finished earlier (duplicate) or the
            # job was requeued and waits for a new attempt (stale).
            return "duplicate" if job.render_status in _RENDER_FINISHED else "stale"
        # Legacy caller without an attempt (tests/tools): the first terminal call wins.
        return "duplicate" if job.render_status in _RENDER_FINISHED else "transition"

    @staticmethod
    def _merge_render_stats_locked(
        job: ExportJob, *, success: bool, elapsed_s: float, average_fps: float,
        average_qp: float | None, codec: str, actual_adapter: str, actual_encoder: str,
        frame_render_elapsed_s: float, finalization_elapsed_s: float, effective_fps: float,
        power: object | None, cpu_power: object | None,
    ) -> bool:
        """Per-job statistics: every accepted callback of the attempt may add real values."""
        if elapsed_s > 0:
            job.render_elapsed_s = elapsed_s
        elif job.render_finished_at and job.render_started_at and not job.render_elapsed_s:
            job.render_elapsed_s = max(0.0, job.render_finished_at - job.render_started_at)
        if average_fps > 0:
            job.average_fps = average_fps
        if codec:
            job.codec = codec
        if actual_adapter:
            job.actual_adapter = actual_adapter
        if actual_encoder:
            job.actual_encoder = actual_encoder
        if average_qp is not None:
            job.average_qp = average_qp
        if frame_render_elapsed_s > 0:
            job.frame_render_elapsed_s = frame_render_elapsed_s
        if finalization_elapsed_s > 0:
            job.finalization_elapsed_s = finalization_elapsed_s
        if effective_fps > 0:
            job.effective_fps = effective_fps
        has_power = False
        if power is not None:
            # PowerSnapshot (final monitor snapshot): only real measurements are stored.
            avg_w, max_w, wh = getattr(power, "avg_w", None), getattr(power, "max_w", None), getattr(power, "energy_wh", None)
            if any(v is not None for v in (avg_w, max_w, wh)):
                job.power_avg_w, job.power_max_w, job.power_energy_wh = avg_w, max_w, wh
                job.power_source = str(getattr(power, "source", "") or "")
                job.power_samples = int(getattr(power, "samples", 0) or 0)
                job.power_partial = bool(getattr(power, "partial", False)) or not success
                has_power = True
        if cpu_power is not None and cpu_power is not power and "CPU Package Power" not in str(job.power_source or ""):
            c_avg, c_max, c_wh = getattr(cpu_power, "avg_w", None), getattr(cpu_power, "max_w", None), getattr(cpu_power, "energy_wh", None)
            if any(v is not None for v in (c_avg, c_max, c_wh)):
                job.cpu_power_avg_w, job.cpu_power_max_w, job.cpu_power_energy_wh = c_avg, c_max, c_wh
                job.cpu_power_source = str(getattr(cpu_power, "source", "") or "")
                job.cpu_power_samples = int(getattr(cpu_power, "samples", 0) or 0)
                job.cpu_power_partial = bool(getattr(cpu_power, "partial", False)) or not success
                has_power = True
        return has_power or elapsed_s > 0 or average_fps > 0 or average_qp is not None

    def notify_render_done(
        self,
        job_id: str,
        *,
        success: bool,
        cancelled: bool = False,
        output_path: str = "",
        error_message: str = "",
        render_error: object | None = None,
        elapsed_s: float = 0.0,
        average_fps: float = 0.0,
        average_qp: float | None = None,
        codec: str = "",
        actual_adapter: str = "",
        actual_encoder: str = "",
        quant_metric: str = "",
        quant_avg: float | None = None,
        quant_min: int | None = None,
        quant_max: int | None = None,
        quant_samples: int | None = None,
        frame_render_elapsed_s: float = 0.0,
        finalization_elapsed_s: float = 0.0,
        effective_fps: float = 0.0,
        power: object | None = None,
        cpu_power: object | None = None,
        export_log_path: str = "",
        attempt: int | None = None,
    ) -> None:
        """Canonical terminal transition of one render attempt (any thread).

        The verdict is decided atomically under ``self._lock``: exactly one call per
        attempt changes the job state; later calls of the same attempt only add
        statistics; calls of an older attempt (after Retry) are ignored. The render
        slot is released only by its owner attempt (see ``_maybe_release_slot_locked``).
        No I/O, GUI or external callback runs under the lock.
        """
        from src.ffmpeg.render_errors import RenderError

        if isinstance(render_error, dict):
            try:
                render_error = RenderError.from_dict(render_error)
            except Exception:
                render_error = None
        typed_error = render_error if isinstance(render_error, RenderError) else None
        if typed_error is not None:
            error_message = typed_error.display_message() or error_message

        start_qp = False
        released = False
        qp_token = 0
        slot_attempt: int | None = None
        with self._lock:
            job = self._find_job_locked(job_id)
            if job is None:
                return
            verdict = self._classify_done_locked(job, attempt)
            job_attempt = job.render_attempt
            job_status = job.render_status
            has_stats = False
            if verdict != "stale":
                has_stats = self._merge_render_stats_locked(
                    job, success=success, elapsed_s=elapsed_s, average_fps=average_fps,
                    average_qp=average_qp, codec=codec, actual_adapter=actual_adapter,
                    actual_encoder=actual_encoder, frame_render_elapsed_s=frame_render_elapsed_s,
                    finalization_elapsed_s=finalization_elapsed_s, effective_fps=effective_fps,
                    power=power, cpu_power=cpu_power,
                )
            if verdict == "transition":
                # Analiza QP jest końcowym etapem tego zadania: slot renderu pozostaje
                # zajęty, więc następny eksport nie startuje równolegle z analizą.
                start_qp = bool(success and not cancelled and job.qp_analysis_enabled)
                if typed_error is not None:
                    job.render_error_payload = typed_error.to_dict()
                elif not success and not cancelled:
                    job.render_error_payload = {}
                job.render_finished_at = time.time()
                if not job.render_elapsed_s and job.render_started_at:
                    job.render_elapsed_s = max(0.0, job.render_finished_at - job.render_started_at)
                if success:
                    job.render_status = "qp_analysis" if start_qp else "done"
                    job.render_progress = 1.0
                    job.render_error = ""
                    if output_path:
                        job.output_path = output_path
                    if job.yt_enabled and not start_qp:
                        job.upload_status = "waiting"
                elif cancelled:
                    job.render_status = "cancelled"
                    job.render_error = error_message or "Anulowano"
                else:
                    job.render_status = "error"
                    if error_message:
                        job.render_error = error_message
                if start_qp:
                    self._qp_seq += 1
                    qp_token = self._qp_seq
                    self._qp_active = (job.job_id, qp_token)
                s = self._slot
                if s is not None and self._active_render_id == job.job_id:
                    slot_attempt = s.attempt
                    s.terminal = True
                    s.watchdog_flagged = False
                    s.qp_running = start_qp
                    released = self._maybe_release_slot_locked()
                elif self._active_render_id == job.job_id and not start_qp:
                    # Slot claimed without a tracked attempt (legacy callers/tests).
                    self._active_render_id = None
                    released = True

        if verdict == "stale":
            log_queue_trace("QUEUE STALE CALLBACK", job_id=job_id,
                            extra=f"kind=render_done attempt={attempt} job_attempt={job_attempt} "
                                  f"status={job_status} success={success} ignored=True")
            return
        if verdict == "duplicate":
            log_queue_trace("QUEUE DUPLICATE DONE", job_id=job_id,
                            extra=f"attempt={attempt} status={job_status} stats_merged={has_stats}")
            if has_stats:
                self._persist()
                self._notify_updated(job)
            return

        log_queue_trace(
            "RENDER DONE",
            job_id=job.job_id,
            output_path=job.output_path,
            input_videos=job.video_paths,
            extra=f"success={success} error={job.render_error} fps={job.average_fps:.1f} qp={job.average_qp} "
                  f"elapsed={job.render_elapsed_s:.1f}s attempt={job.render_attempt} "
                  f"thread={threading.current_thread().name}",
        )
        self._persist()
        self._notify_updated(job)
        if start_qp:
            self._start_qp_analysis(job, export_log_path, qp_token)
            return
        if typed_error is not None and typed_error.pause_queue and not cancelled:
            self.pause()
        if released:
            self._after_slot_release(job.job_id, slot_attempt, "terminal")
        else:
            self._wake_scheduler()
            self._check_series_finished()

    # ── Analiza QP po eksporcie (końcowy etap zadania) ───────────────────

    def _start_qp_analysis(self, job: ExportJob, export_log_path: str = "", token: int = 0) -> None:
        """Start the post-export QP stage; the render slot stays held by ``job`` until it ends."""
        self._qp_cancel_event.clear()
        with self._lock:
            job.render_status = "qp_analysis"
            job.qp_analysis_status = "running"
            job.qp_analysis_progress = 0.0
            job.qp_analysis_frames_done = 0
            job.qp_analysis_frames_total = 0
            job.qp_analysis_error = ""
            job.qp_analysis_result = {}
            job.qp_analysis_started_at = time.time()
        self._persist()
        self._notify_updated(job)
        log_queue_trace("QP ANALYSIS START", job_id=job.job_id, output_path=job.output_path, extra=f"token={token}")
        self._qp_thread = threading.Thread(
            target=self._qp_analysis_worker, args=(job, export_log_path, token), daemon=True,
            name=f"SC_H-QPAnalysis-{job.job_id[:8]}",
        )
        self._qp_thread.start()

    def _qp_analysis_worker(self, job: ExportJob, export_log_path: str = "", token: int = 0) -> None:
        from src.qp_post_export import run_post_export_qp_analysis

        def _progress(pct: int, frames: int) -> None:
            job.qp_analysis_frames_done = int(frames)
            job.qp_analysis_progress = max(job.qp_analysis_progress, min(1.0, pct / 100.0))
            self._notify_updated(job, is_progress=True)

        try:
            summary = run_post_export_qp_analysis(
                job.output_path, job_id=job.job_id,
                cancel_event=self._qp_cancel_event, progress_cb=_progress,
                report_dir=self._appdata / "qp_analysis",
                total_frames_cb=lambda n: setattr(job, "qp_analysis_frames_total", int(n)),
            )
        except Exception as exc:  # an analysis failure never fails the export
            log.exception("[Queue] QP analysis error: %s", exc)
            summary = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
        self._finish_qp_analysis(job, token, summary, export_log_path)

    def _finish_qp_analysis(self, job: ExportJob, token: int, summary: dict, export_log_path: str = "") -> bool:
        """Single terminal transition of one QP run; a duplicate/stale completion is ignored."""
        from src.export_log import log_post_export_qp

        with self._lock:
            if self._qp_active != (job.job_id, token):
                stale = True
            else:
                stale = False
                self._qp_active = None  # claimed: no second completion of this run
        if stale:
            log_queue_trace("QUEUE STALE CALLBACK", job_id=job.job_id,
                            extra=f"kind=qp_done token={token} ignored=True")
            return False
        log_post_export_qp(export_log_path, summary)
        status = str(summary.get("status") or "error")
        released = False
        slot_attempt: int | None = None
        with self._lock:
            job.qp_analysis_status = status
            job.qp_analysis_error = str(summary.get("error") or "")
            job.qp_analysis_result = {k: v for k, v in summary.items() if k not in ("frame_qp_avg", "histogram")}
            if summary.get("frames"):
                job.qp_analysis_frames_done = int(summary["frames"])
            if status == "done":
                job.qp_analysis_progress = 1.0
            # The export itself stays successful whatever the analysis outcome.
            job.render_status = "done"
            if job.yt_enabled and job.upload_status in ("idle", ""):
                job.upload_status = "waiting"
            s = self._slot
            if s is not None and s.job_id == job.job_id:
                slot_attempt = s.attempt
                s.qp_running = False
                released = self._maybe_release_slot_locked()
            elif self._active_render_id == job.job_id:
                self._active_render_id = None
                released = True
        log_queue_trace(
            "QP ANALYSIS DONE", job_id=job.job_id, output_path=job.output_path,
            extra=f"status={status} avg={summary.get('avg')} min={summary.get('min')} max={summary.get('max')} "
                  f"frames={summary.get('frames')} elapsed={summary.get('elapsed_s')} error='{job.qp_analysis_error}' "
                  f"token={token}",
        )
        self._persist()
        self._notify_updated(job)
        if released:
            self._after_slot_release(job.job_id, slot_attempt, "qp_done")
        else:
            self._wake_scheduler()
            self._check_series_finished()
        return True

    def cancel_qp_analysis(self, job_id: str | None = None) -> bool:
        """Cancel only the running QP stage; the finished MP4 is never touched."""
        with self._lock:
            active = self._active_render_id
        job = self._find_job(job_id or active or "")
        if job is None or job.render_status != "qp_analysis":
            return False
        self._qp_cancel_event.set()
        log_queue_trace("QP ANALYSIS CANCEL", job_id=job.job_id, output_path=job.output_path)
        return True

    def retry_qp_analysis(self, job_id: str) -> bool:
        """Re-run only the QP stage for a finished job (no re-encode, MP4 untouched)."""
        job = self._find_job(job_id)
        if job is None or job.render_status != "done" or job.qp_analysis_status in ("running", "done"):
            return False
        if not Path(job.output_path).is_file():
            return False
        with self._lock:
            if self._active_render_id is not None:
                return False
            self._active_render_id = job.job_id
            self._slot = _RenderSlot(job.job_id, job.render_attempt, terminal=True,
                                     host_released=True, qp_running=True)
            self._qp_seq += 1
            token = self._qp_seq
            self._qp_active = (job.job_id, token)
            job.render_status = "qp_analysis"
        job.qp_analysis_enabled = True
        self._start_qp_analysis(job, "", token)
        return True

    def wait_qp_idle(self, timeout: float = 30.0) -> bool:
        """Test/shutdown helper: wait for a running QP thread to finish."""
        t = self._qp_thread
        if t is None:
            return True
        t.join(timeout)
        return not t.is_alive()

    def notify_render_progress(self, job_id: str, progress: float, phase: str = "") -> None:
        """Aktualizuj postęp renderu (0..1) oraz opcjonalnie stan/fazę.

        Late progress of an attempt that already has its terminal state never
        changes the job (it could otherwise turn a finished job back into "running").
        """
        ExportQueue._queue_progress_update_count += 1
        with self._lock:
            job = self._find_job_locked(job_id)
            if job is None:
                return
            s = self._slot
            owned = s is not None and self._active_render_id == job_id
            if owned and s.terminal:
                return
            st = job.render_status
            watchdog_err = st == "error" and job.render_error == WATCHDOG_START_ERROR
            if st in ("done", "cancelled", "qp_analysis", "interrupted") or (st == "error" and not watchdog_err):
                return
            clamped = max(0.0, min(1.0, progress))
            prev_pct = int(job.render_progress * 100)
            curr_pct = int(clamped * 100)
            job.render_progress = clamped
            if st != "queued":
                revived = False
                if phase in ("finalize", "finalizing"):
                    job.render_status = "finalizing"
                elif phase in ("render", "running"):
                    job.render_status = "running"
                    revived = watchdog_err
                elif clamped > 0.0 and st in ("preparing", "error"):
                    job.render_status = "running"
                    revived = watchdog_err
                if revived:
                    job.render_error = ""
                    if owned:
                        s.watchdog_flagged = False
        pct_changed = (curr_pct != prev_pct) or (clamped > 0.0 and prev_pct == 0)
        if pct_changed:
            log_queue_trace(
                "QUEUE PROGRESS",
                job_id=job.job_id,
                output_path=job.output_path,
                input_videos=job.video_paths,
                extra=f"pct={clamped * 100:.1f}% status={job.render_status}",
            )

        # Developer A/B switch: SC_H_QUEUE_PROGRESS_UI=0 / TELEM_QUEUE_PROGRESS_UI=0
        # suppresses per-frame UI emissions during active render.
        from src.sc_h_env import sc_h_env

        queue_ui_mode = (sc_h_env("QUEUE_PROGRESS_UI", "1") or "1").strip().lower()
        if queue_ui_mode == "0":
            if pct_changed or clamped >= 1.0:
                self._notify_updated(job, is_progress=True)
        else:
            self._notify_updated(job, is_progress=True)

    # ── Internal scheduler ────────────────────────────────────────────────

    def _has_active_or_pending_work(self) -> bool:
        """Sprawdza pod self._lock czy w kolejce jest jakiekolwiek aktywne lub oczekujące zadanie."""
        if self._active_render_id is not None:
            return True
        if self._active_upload_id is not None:
            return True
        for j in self._jobs:
            if j.render_status in ("queued", "preparing", "waiting_ready", "running", "finalizing", "qp_analysis"):
                return True
            if ENABLE_YOUTUBE_UPLOAD and j.upload_status in ("waiting", "running"):
                return True
        return False

    def _check_series_finished(self) -> bool:
        """Jeśli cała seria zadań została zakończona, automatycznie przełącz w stan paused."""
        with self._lock:
            if self._stopped or self._paused:
                return False
            if self._has_active_or_pending_work():
                return False
            self._paused = True

        log.info("[Queue] All jobs in series finished. Auto-paused (idle).")
        log_queue_trace("QUEUE DRAINED", extra="series_completed=True")
        sig = getattr(self._signals, "sig_queue_paused", None)
        if sig is not None:
            try:
                sig.emit()
            except Exception:
                pass
        return True

    def _scheduler_loop(self) -> None:
        log.info("[Queue] Scheduler started")
        while True:
            self._scheduler_event.wait(timeout=1.0)
            self._scheduler_event.clear()
            with self._lock:
                if self._stopped:
                    break
                paused = self._paused
                active_render = self._active_render_id

            if paused:
                continue

            # ── Watchdog startu (Section 6) ───────────────────────────────────
            # Jeśli aktywne zadanie jest w preparing lub running (0% progress)
            # dłużej niż watchdog_timeout (domyślnie 10 s) bez startu workera -> FAILED
            if active_render:
                job = self._find_job(active_render)
                if job and job.render_started_at:
                    elapsed = time.time() - job.render_started_at
                    from src.sc_h_env import sc_h_env

                    watchdog_timeout = float(sc_h_env("QUEUE_WATCHDOG_TIMEOUT", "10.0") or "10.0")
                    if elapsed > watchdog_timeout and job.render_status == "preparing":
                        self._on_start_watchdog(job, elapsed)

            self._try_start_render()
            self._try_start_upload()
            self._check_series_finished()

        log.info("[Queue] Scheduler stopped")

    def _on_start_watchdog(self, job: ExportJob, elapsed: float) -> None:
        """No render worker started in time for the slot owner attempt."""
        with self._lock:
            s = self._slot
            if self._active_render_id != job.job_id or job.render_status != "preparing":
                return
            attempt = s.attempt if s is not None else None
            provisional = self._host_release and s is not None
            if provisional:
                # The GUI still owns this attempt and will report its real terminal state;
                # the error is shown but the slot is not released behind the GUI's back.
                job.render_status = "error"
                job.render_error = WATCHDOG_START_ERROR
                s.watchdog_flagged = True
        log.error("[Queue Watchdog] Render timed out after %.1fs: %s", elapsed, job.job_id)
        log_queue_trace(
            "QUEUE WATCHDOG TIMEOUT",
            job_id=job.job_id,
            output_path=job.output_path,
            input_videos=job.video_paths,
            extra=f"elapsed={elapsed:.1f}s error='{WATCHDOG_START_ERROR}' attempt={attempt} provisional={provisional}",
        )
        if provisional:
            self._persist()
            self._notify_updated(job)
            return
        self.notify_render_done(job.job_id, success=False, error_message=WATCHDOG_START_ERROR, attempt=attempt)

    def _try_start_render(self) -> None:
        with self._lock:
            if self._active_render_id is not None:
                return  # render już trwa
            job = self._next_queued_render()
            if job is None:
                return
            # Section 5: stan QUEUED -> PREPARING (dopiero po potwierdzeniu workera running)
            job.render_status = "preparing"
            job.render_started_at = time.time()
            job.render_progress = 0.0
            job.render_error = ""
            job.render_error_payload = {}
            job.render_attempt = int(job.render_attempt or 0) + 1
            attempt = job.render_attempt
            self._active_render_id = job.job_id
            self._slot = _RenderSlot(job.job_id, attempt)

        self._persist()
        self._notify_updated(job)
        log.info("[Queue] Pick job: %s", job.job_id)
        log_queue_trace(
            "QUEUE PICK JOB",
            job_id=job.job_id,
            output_path=job.output_path,
            input_videos=job.video_paths,
            extra=f"status={job.render_status} attempt={attempt}",
        )
        cb = self._render_cb
        if cb:
            try:
                cb(job)
            except Exception as exc:
                log.exception("[Queue] Render callback error: %s", exc)
                self.notify_render_done(job.job_id, success=False, error_message=str(exc), attempt=attempt)
                # The host never received this attempt: it is idle for it.
                self.notify_host_released(job.job_id, attempt)

    def _try_start_upload(self) -> None:
        if not ENABLE_YOUTUBE_UPLOAD:
            return
        with self._lock:
            if self._active_upload_id is not None:
                return  # upload już trwa
            job = self._next_waiting_upload()
            if job is None:
                return
            job.upload_status = "running"
            job.upload_started_at = time.time()
            job.upload_progress = 0.0
            self._active_upload_id = job.job_id

        self._persist()
        self._notify_updated(job)
        log.info("[Queue] Start upload: %s", job.job_id)
        t = threading.Thread(
            target=self._upload_worker,
            args=(job,),
            daemon=True,
            name=f"SC_H-YTUpload-{job.job_id[:8]}",
        )
        t.start()

    def _upload_worker(self, job: ExportJob) -> None:
        self._cancel_upload_event.clear()
        uploader = YouTubeUploader()
        try:
            video_id = uploader.upload(
                file_path=job.output_path,
                title=job.yt_title or Path(job.output_path).stem,
                description=job.yt_description,
                privacy=job.yt_privacy,
                on_progress=lambda p: self._on_upload_progress(job, p),
                cancel_event=self._cancel_upload_event,
            )
            job.yt_video_id = video_id
            job.upload_status = "done"
            job.upload_finished_at = time.time()
        except InterruptedError:
            job.upload_status = "error"
            job.upload_error = "Anulowano upload"
        except Exception as exc:
            log.exception("[Queue] Upload error: %s", exc)
            job.upload_status = "error"
            job.upload_error = str(exc)
        finally:
            with self._lock:
                self._active_upload_id = None
        self._persist()
        self._notify_updated(job)
        self._wake_scheduler()
        self._check_series_finished()

    def _on_upload_progress(self, job: ExportJob, progress: float) -> None:
        job.upload_progress = max(0.0, min(1.0, progress))
        self._notify_updated(job)

    def _next_queued_render(self) -> Optional[ExportJob]:
        """Zwraca pierwszy job z render_status=='queued' (wywołuj pod lockiem)."""
        for j in self._jobs:
            if j.render_status == "queued":
                return j
        return None

    def _next_waiting_upload(self) -> Optional[ExportJob]:
        """Zwraca pierwszy job z upload_status=='waiting' (wywołuj pod lockiem)."""
        if not ENABLE_YOUTUBE_UPLOAD:
            return None
        for j in self._jobs:
            if j.upload_status == "waiting":
                return j
        return None

    def _find_job(self, job_id: str) -> Optional[ExportJob]:
        with self._lock:
            for j in self._jobs:
                if j.job_id == job_id:
                    return j
        return None

    def _wake_scheduler(self) -> None:
        self._scheduler_event.set()

    # ── Notifications ─────────────────────────────────────────────────────

    def _notify_updated(self, job: ExportJob, is_progress: bool = False) -> None:
        """Powiadom GUI o zmianie stanu jobu (thread-safe przez Qt sygnał - pojedyncza ścieżka)."""
        sig = getattr(self._signals, "sig_queue_job_updated", None)
        if sig is not None:
            try:
                sig.emit(job)
            except Exception:
                pass
        elif self._on_job_updated_cb is not None:
            try:
                self._on_job_updated_cb(job)
            except Exception:
                pass

    # ── Job Control & Helpers ─────────────────────────────────────────────

    def get_active_render_id(self) -> Optional[str]:
        """Zwraca job_id aktualnie renderowanego zadania (lub None)."""
        with self._lock:
            return self._active_render_id

    def notify_render_waiting(self, job_id: str, reason: str) -> bool:
        """Job holds the render slot while its project finishes preparing (not a failure).

        No watchdog applies: the job is waiting for preparation, not for a worker.
        """
        job = self._find_job(job_id)
        if job is None or job.render_status not in ("preparing", "waiting_ready"):
            return False
        job.render_status = "waiting_ready"
        job.render_error = str(reason or "")
        self._persist()
        self._notify_updated(job)
        log_queue_trace("QUEUE WAITING READY", job_id=job_id, extra=f"reason='{reason}'")
        return True

    def notify_render_resumed(self, job_id: str) -> bool:
        """Preparation finished: the job starts its render start sequence (watchdog armed)."""
        job = self._find_job(job_id)
        if job is None or job.render_status != "waiting_ready":
            return False
        job.render_status = "preparing"
        job.render_started_at = time.time()
        job.render_error = ""
        self._persist()
        self._notify_updated(job)
        log_queue_trace("QUEUE RESUMED", job_id=job_id, extra="status=preparing")
        return True

    def job_render_status(self, job_id: str) -> str:
        job = self._find_job(job_id)
        return job.render_status if job is not None else ""

    def cancel_active_render(self, reason: str = "Anulowano (STOP)") -> bool:
        """Anuluj aktywne zadanie renderowania w kolejce."""
        with self._lock:
            active_id = self._active_render_id
            self._paused = True
            s = self._slot
            attempt = s.attempt if s is not None and s.job_id == active_id else None
        if not active_id:
            return False
        if self.job_render_status(active_id) == "qp_analysis":
            # The export already succeeded: cancel only the analysis stage.
            return self.cancel_qp_analysis(active_id)
        log_queue_trace("QUEUE ACTIVE CANCEL", job_id=active_id, extra=f"reason='{reason}' attempt={attempt}")
        self.notify_render_done(active_id, success=False, cancelled=True, error_message=reason, attempt=attempt)
        return True

    def reorder_jobs(self, job_ids: list[str]) -> None:
        """Zmień kolejność zadań w kolejce wg podanej listy job_id."""
        with self._lock:
            job_map = {j.job_id: j for j in self._jobs}
            reordered = []
            for jid in job_ids:
                if jid in job_map:
                    reordered.append(job_map.pop(jid))
            # Dopisz pozostałe joby na koniec
            for remaining in job_map.values():
                reordered.append(remaining)
            self._jobs = reordered
        self._persist()
        self._wake_scheduler()

    # ── Persistence & Export / Import ─────────────────────────────────────

    def _persist(self) -> None:
        """Zapisz kolejkę do JSON (atomic replace z version=1)."""
        try:
            with self._lock:
                jobs_data = [asdict(j) for j in self._jobs]
            payload = {
                "format": QUEUE_FORMAT_NAME,
                "version": QUEUE_FORMAT_VERSION,
                "created_at": time.time(),
                "jobs": jobs_data,
            }
            tmp = self._queue_path.with_suffix(f".tmp.{os.getpid()}.{threading.get_ident()}")
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
            for attempt in range(5):
                try:
                    os.replace(tmp, self._queue_path)
                    break
                except OSError:
                    if attempt == 4:
                        raise
                    time.sleep(0.02)
        except Exception as exc:
            log.warning("[Queue] persist error: %s", exc)
        finally:
            try:
                if 'tmp' in locals() and tmp.exists():
                    tmp.unlink()
            except Exception:
                pass

    def _load_persisted(self) -> None:
        """Wczytaj kolejkę z pliku JSON (przy starcie aplikacji)."""
        if not self._queue_path.exists():
            return
        try:
            raw = json.loads(self._queue_path.read_text(encoding="utf-8"))
            migrated = False
            if isinstance(raw, list):
                raw_jobs = raw
                migrated = True
            elif isinstance(raw, dict):
                raw_jobs = raw.get("jobs", [])
            else:
                raw_jobs = []

            jobs = []
            for d in raw_jobs:
                # Statusy po crash / restart:
                # running / preparing -> interrupted
                if d.get("render_status") in ("running", "preparing", "waiting_ready"):
                    d["render_status"] = "interrupted"
                    d["render_error"] = d.get("render_error") or "Przerwano (restart aplikacji)"
                    d["render_progress"] = 0.0
                if d.get("render_status") == "qp_analysis":
                    # The MP4 was complete before the analysis started: the export stays done.
                    d["render_status"] = "done"
                    d["qp_analysis_status"] = "interrupted"
                    d["qp_analysis_error"] = "Przerwano analizę QP (restart aplikacji)"
                if d.get("upload_status") == "running":
                    d["upload_status"] = "interrupted"
                    d["upload_error"] = d.get("upload_error") or "Przerwano upload (restart aplikacji)"
                    d["upload_progress"] = 0.0
                valid_keys = {f.name for f in ExportJob.__dataclass_fields__.values()}
                filtered = {k: v for k, v in d.items() if k in valid_keys}
                jobs.append(ExportJob(**filtered))
            with self._lock:
                self._jobs = jobs
            log.info("[Queue] Loaded %d jobs from %s", len(jobs), self._queue_path)
            if migrated:
                self._persist()
        except Exception as exc:
            log.warning("[Queue] load_persisted error: %s", exc)

    def export_to_file(self, filepath: Path) -> None:
        """Eksportuj kolejkę do pliku *.sc_h_queue.json (BEZ sekretów ani tokenów)."""
        p = Path(filepath)
        p.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            jobs_data = []
            for j in self._jobs:
                d = asdict(j)
                # Upewnij się, że nie ma żadnych tokenów (TOKENS_EXPORTED=False)
                d.pop("token", None)
                d.pop("access_token", None)
                d.pop("refresh_token", None)
                d.pop("client_secret", None)
                jobs_data.append(d)
        payload = {
            "format": QUEUE_FORMAT_NAME,
            "version": QUEUE_FORMAT_VERSION,
            "exported_at": time.time(),
            "jobs": jobs_data,
        }
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp, p)

    def import_from_file(self, filepath: Path, mode: str = "append") -> int:
        """Importuj kolejkę z pliku *.sc_h_queue.json, *.telemqueue.json lub *.json."""
        p = Path(filepath)
        if not p.is_file():
            raise FileNotFoundError(f"Plik kolejki nie istnieje: {p}")
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            raw_jobs = raw
        elif isinstance(raw, dict):
            raw_jobs = raw.get("jobs", [])
        else:
            raise ValueError(f"Nieprawidłowy format pliku kolejki: {p}")

        valid_keys = {f.name for f in ExportJob.__dataclass_fields__.values()}
        imported_jobs = []
        with self._lock:
            existing_ids = {j.job_id for j in self._jobs}

        for d in raw_jobs:
            filtered = {k: v for k, v in d.items() if k in valid_keys}
            job = ExportJob(**filtered)
            # Unikaj kolizji ID
            if not job.job_id or job.job_id in existing_ids:
                job.job_id = str(uuid.uuid4())
            existing_ids.add(job.job_id)

            # Sprawdź dostępność plików wideo — nie crashuj przy brakujących
            missing = []
            for vp in job.video_paths:
                if not Path(vp).exists():
                    missing.append(Path(vp).name)
            if missing:
                job.render_status = "error"
                job.render_error = f"Brakujące pliki źródłowe: {', '.join(missing)}"
            imported_jobs.append(job)

        with self._lock:
            if mode == "replace":
                self._jobs = imported_jobs
            else:
                self._jobs.extend(imported_jobs)

        self._persist()
        for j in imported_jobs:
            self._notify_updated(j)
        self._wake_scheduler()
        return len(imported_jobs)
