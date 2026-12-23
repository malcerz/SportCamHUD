"""AppController — most między GUI (PySide6) a logiką biznesową.

Kontroler:
- Przyjmuje sygnały z GUI
- Wywołuje istniejące menedżery (TelemetryDataManager, LayoutManager, itd.)
- Emituje sygnały zwrotne do GUI
- NIE zawiera kodu GUI (żadnych widgetów)
- NIE modyfikuje istniejącej logiki biznesowej
"""

from __future__ import annotations

from src.config_paths import default_layout_path

import json
import os
import queue
import threading
from pathlib import Path
from typing import Any, Optional

from PIL import Image
from PySide6.QtCore import QObject, QTimer, QUrl, Qt

# ── Istniejąca logika biznesowa (NIETKNIĘTA) ──────────────────────────────
from src.gui.layout_manager import LayoutManager, default_layout, normalize_layout, resolve_font_path
from src.gui.telemetry_manager import TelemetryDataManager
from src.telemetry_extract import (
    ensure_records_list,
    extract_altitude_samples,
    extract_accelerometer_samples,
    extract_exposure_samples,
    extract_gps_track,
    extract_gyroscope_samples,
    extract_iso_samples,
    extract_speed_samples,
    extract_temperature_samples,
    extract_track_samples,
    get_container_rotation,
    get_rotation_from_metadata,
    interpolate_value,
    load_json_with_fallback,
    smooth_speed_samples,
    smooth_speed_values,
    find_metadata_json,
    find_metadata_json_for_write,
)
from src.video_helpers import find_local_tool
from src.gui.qt.signals import get_signals

# Flagi dostępności modułów dla kompatybilności wstecznej (np. z testami)
try:
    from PySide6.QtMultimedia import QMediaPlayer
    _QT_MULTIMEDIA_AVAILABLE = True
except ImportError:
    _QT_MULTIMEDIA_AVAILABLE = False

try:
    from telemetry_gpx import find_gpx_for_video, process_gpx
    _GPX_AVAILABLE = True
except ImportError:
    _GPX_AVAILABLE = False

try:
    from telemetry_fit import find_fit_for_video, process_fit
    _FIT_AVAILABLE = True
except ImportError:
    _FIT_AVAILABLE = False

try:
    from src.telemetry_gpmf_new import gpmf_to_exiftool_json
    _GPMF_AVAILABLE = True
except ImportError:
    _GPMF_AVAILABLE = False

# ── Mixiny ──────────────────────────────────────────────────────────────
from src.gui.qt._mixins import (
    CutMixin,
    IndicatorMixin,
    PlaybackMixin,
    PresetMixin,
    PreviewMixin,
    ProjectMixin,
    RenderMixin,
    SyncMixin,
)
from src.gui.qt._mixins.playback_mixin import _MPV_AVAILABLE as _MPV_AVAILABLE


class AppController(
    QObject,
    CutMixin,
    IndicatorMixin,
    PlaybackMixin,
    PresetMixin,
    PreviewMixin,
    ProjectMixin,
    RenderMixin,
    SyncMixin,
):
    """Kontroler aplikacji — most między GUI a logiką biznesową.

    Odpowiedzialności podzielone na mixiny:
    - CutMixin: cięcia i trimowanie wideo
    - IndicatorMixin: wskaźniki HUD i strumienie telemetryczne
    - PlaybackMixin: odtwarzanie (MPV/QMediaPlayer)
    - PresetMixin: wczytywanie i zapis presetów / opcje wskaźników
    - PreviewMixin: renderowanie i składanie podglądu (PIL/QImage)
    - ProjectMixin: wczytywanie plików i ekstrakcja telemetrii
    - RenderMixin: renderowanie końcowe filmu (FFmpeg pipeline)
    """

    def __init__(self) -> None:
        super().__init__()
        self.signals = get_signals()
        try:
            from src.moving_map import sync_map_network_from_preferences
            sync_map_network_from_preferences()
        except Exception:
            pass
        try:
            from src.runtime_paths import get_app_root
            self.base_dir = get_app_root()
        except Exception:
            self.base_dir = Path(__file__).resolve().parent.parent.parent.parent

        # Central capability snapshot is resolved once per application start.
        # The service validates the persistent cache against the active DXGI
        # adapter before reusing it; it never applies an AMD-wide resolution
        # fallback when the runtime probe is UNKNOWN.
        try:
            from src.ffmpeg.amd_capabilities import (
                format_startup_capabilities,
                get_gpu_capabilities,
            )
            self.gpu_capabilities = get_gpu_capabilities()
            print(format_startup_capabilities(self.gpu_capabilities), flush=True)
        except Exception as exc:
            from src.ffmpeg.amd_capabilities import GpuCapabilities
            self.gpu_capabilities = GpuCapabilities(error=str(exc))
            print(f"[GPU CAPABILITIES] UNKNOWN: {exc}", flush=True)

        # ── Stan ────────────────────────────────────────────────────────
        self.video_paths: list[Path] = []
        self.project_ready = False
        self._project_load_generation = 0
        self._project_loading = False
        self.video_path: Optional[Path] = None
        # ── Multi-file: per-clip model + global timeline (ETAP MULTIFILE) ─
        # ``video_clips`` is the ordered list of VideoClip; ``video_timeline``
        # maps global_time -> clip -> local_time -> absolute_timestamp.
        # For a single-file project they reduce exactly to the legacy behavior.
        self.video_clips: list[Any] = []
        self.video_timeline: Optional[Any] = None
        # ── Multi-file preview state (ETAP 4A) ───────────────────────────
        # Index of the clip currently loaded by the preview decoder
        # (QMediaPlayer / MPV).  Used to switch source only when the clip
        # actually changes, and to map local <-> global preview times.
        self._active_preview_clip_index: Optional[int] = None
        self._pending_seek_ms: Optional[int] = None
        self.meta_path: Optional[Path] = None
        self.gpx_path: Optional[Path] = None
        self.fit_path: Optional[Path] = None
        self.font_path = resolve_font_path("Arial")
        self._global_font_family: str = "Arial"
        self.src_img = Image.new("RGB", (1280, 720), (0, 0, 0))
        self.layout: dict[str, Any] = default_layout(1280, 720)
        self.video_duration_s = 0.0
        self.fps = 30.0
        self.last_preview_ts = -1.0
        self.indicator_bboxes: dict = {}
        self._selected_stream_key: str = ""
        self._cut_regions: list[tuple[float, float]] = []

        # ── Map preload context (ETAP MAP PRELOAD) ─────────────────────
        # Created lazily by project loading; consumed by the map indicator
        # so adding a map uses the already-prepared overview instead of
        # re-analysing FIT/GPS from scratch.
        self.map_context: Any = None
        self._map_preload_worker: Any = None

        # Tryb dekodowania wideo w backendzie AMD: "gpu" (domyślny) lub "cpu"
        self.amd_decode_mode: str = "gpu"
        # Kodek wideo w backendzie AMD: "hevc" (domyślny) lub "h264"
        self.amd_codec: str = "hevc"
        # Preset jakości enkodera AMD: "FAST" (domyślny), "BALANCED", "QUALITY"
        self.amd_encoder_quality: str = "FAST"
        # ETAP 5Z.2: tryb HDR eksportu AMD dla źródeł HLG (domyślnie: zachowaj HDR)
        self.amd_hdr_mode: str = "preserve_hlg"
        self.source_color_summary: Optional[dict] = None
        self.render_mode: str = "gpu"

        # ── Map background prefetch callbacks ──────────────────────────
        try:
            from src.gui.map_prefetch import MapBackgroundPrefetchManager
            _map_mgr = MapBackgroundPrefetchManager.get_instance()
            _map_mgr.set_callbacks(
                on_status=lambda text: self.signals.sig_map_status.emit(text),
                on_progress=lambda cur, tot: self.signals.sig_map_progress.emit(cur, tot),
            )
        except Exception as _e:
            print(f"[Controller] MapBackgroundPrefetchManager init warning: {_e}", flush=True)

        # Wczytaj startowy preset z def_layout.json jeśli istnieje
        self._startup_preset_path: str = ""
        self._load_startup_preset()
        # Globalne „Pomiń pauzy aktywności” (profil użytkownika) ma pierwszeństwo
        # przed wartością z layoutu projektu/presetu.
        from src.export_paths import (
            load_export_logging_enabled,
            load_amd_export_logging_enabled,
            load_project_load_logging_enabled,
            load_charts_skip_pauses,
            load_startup_preset,
        )
        self.charts_skip_pauses: bool = load_charts_skip_pauses(self.base_dir)
        self._apply_global_chart_preferences()
        # Startowy preset i logi diagnostyczne — profil użytkownika (app_preferences.json).
        self._startup_preset_path = load_startup_preset(self.base_dir)
        self.export_logging_enabled: bool = load_export_logging_enabled()
        self.amd_export_logging_enabled: bool = self.export_logging_enabled
        self.project_load_logging_enabled: bool = load_project_load_logging_enabled()

        # ── Narzędzia ──────────────────────────────────────────────────
        self.ffprobe_path = find_local_tool(self.base_dir, ["ffprobe.exe", "ffprobe"]) or "ffprobe"
        self.exiftool_path = find_local_tool(self.base_dir, ["exiftool.exe", "exiftool"]) or "exiftool"
        self.ffmpeg_exe: Optional[str] = None
        self.ffprobe_exe: Optional[str] = None

        # ── Inicjalizacja menedżerów (istniejąca logika) ───────────────
        self.telemetry = TelemetryDataManager(
            extract_speed_fn=extract_speed_samples,
            extract_altitude_fn=extract_altitude_samples,
            extract_track_fn=extract_track_samples,
            extract_iso_fn=extract_iso_samples,
            extract_exposure_fn=extract_exposure_samples,
            extract_temperature_fn=extract_temperature_samples,
            smooth_fn=smooth_speed_samples,
            interpolate_fn=interpolate_value,
            get_rotation_meta_fn=get_rotation_from_metadata,
            get_container_rotation_fn=get_container_rotation,
            find_meta_json_fn=find_metadata_json,
            find_meta_json_write_fn=find_metadata_json_for_write,
            load_telemetry_fn=lambda *a: None,
            ensure_records_fn=ensure_records_list,
            load_json_fallback_fn=load_json_with_fallback,
            write_records_fn=lambda p, r: None,
            extract_samples_exiftool_fn=lambda f: [],
            extract_altitude_exiftool_fn=lambda f: [],
            extract_gps_track_fn=extract_gps_track,
            find_gps_anchor_fn=lambda r: None,
            smooth_values_fn=smooth_speed_values,
            extract_accelerometer_fn=extract_accelerometer_samples,
            extract_gyroscope_fn=extract_gyroscope_samples,
        )

        self.layout_mgr = LayoutManager(
            default_layout_fn=default_layout,
            normalize_layout_fn=normalize_layout,
        )

        # ── Przygotowanie danych podglądu — cache wartości stałych ──────
        self._prepare_cache: dict = {}
        self._chart_data_cache: Optional[dict] = None

        # ── QMediaPlayer (GPU-accelerated preview) ─────────────────────
        self._setup_media_player()
        self.last_src_qimg: Any = None
        self.last_src_pil: Image.Image | None = None
        self._seek_pending = False
        self._frame_counter = 0
        self._composite_every_n = 1
        # Docelowa szerokość podglądu — kompozytowanie w niższej rozdzielczości
        self._preview_target_w = 960

        # ── Worker compositingu (tło — nie blokuje GUI) ────────────────
        self._comp_queue: queue.Queue = queue.Queue(maxsize=2)
        self._comp_worker_running = True
        self._comp_thread: Optional[threading.Thread] = None
        self._start_compositing_worker()

        # ── Render state ───────────────────────────────────────────────
        self.render_cancel_event = threading.Event()
        self.render_threads: Optional[int] = None

        # ── Playback state ────────────────────────────────────────────
        self._playback_timer: Optional[QTimer] = None
        self._playback_pos: float = 0.0
        self._playing = False
        self.video_widget: Optional[object] = None
        self._preview_mode: str = "hud"
        self.mpv_player = None
        self._mpv_timer = None
        self.mpv_preview_vendor: str = "auto"  # auto / nv / amd / intel / cpu
        self.mpv_hwdec_active: str | None = None

        # ── Inicjalizacja GPU ───────────────────────────────────────────
        try:
            from src.indicators.gpu_compositor import GpuCompositor
            gpu = GpuCompositor.get_instance()
            if gpu:
                print(f"[Controller] Akceleracja GPU aktywna: {gpu.device_name}", flush=True)
            else:
                print("[Controller] Akceleracja GPU niedostępna, używam trybu CPU/Pillow", flush=True)
        except Exception as e:
            print(f"[Controller] Błąd inicjalizacji GPU: {e}", flush=True)

        # ── Podłącz sygnały ────────────────────────────────────────────
        self._connect_signals()
        self._init_telemetry_sync()

        # ── Inicjalizacja benchmarka ───────────────────────────────────
        from src.benchmark import BenchmarkTracker
        BenchmarkTracker.get_instance().enable(True)

    def _clear_visual_caches(self) -> None:
        """Czyszczenie wyłącznie zasobów graficznych i pamięci podręcznej rastrów."""
        try:
            from src.indicators.helpers import _STATIC_CACHE, FONT_CACHE
            if _STATIC_CACHE is not None:
                _STATIC_CACHE.clear()
            if FONT_CACHE is not None:
                FONT_CACHE.clear()
        except Exception:
            pass
        try:
            from src.indicators.lean import clear_lean_caches
            clear_lean_caches()
        except Exception:
            pass
        try:
            from src.indicators.gauge import clear_gauge_cache, clear_compass_cache
            clear_gauge_cache()
            clear_compass_cache()
        except Exception:
            pass
        try:
            from src.indicators.bar import clear_bar_cache
            clear_bar_cache()
        except Exception:
            pass
        try:
            from src.indicators.text import clear_text_cache
            clear_text_cache()
        except Exception:
            pass
        try:
            from src.indicators.icons import clear_icon_cache
            clear_icon_cache()
        except Exception:
            pass
        try:
            from src.indicators.moving_map import clear_moving_map_renderers
            clear_moving_map_renderers()
        except Exception:
            pass
        if hasattr(self, "_invalidate_layout_visual_state"):
            try:
                self._invalidate_layout_visual_state()
            except Exception:
                pass
        if hasattr(self, "indicator_bboxes") and isinstance(self.indicator_bboxes, dict):
            self.indicator_bboxes.clear()

    def _clear_caches(self, clear_telemetry: bool = False) -> None:
        """Czyszczenie pamięci podręcznej.

        Gdy clear_telemetry=False (domyślnie przy edycji wizualnej lub usuwaniu wskaźnika),
        unieważnia wyłącznie zasoby graficzne, zachowując przygotowany model telemetrii.
        Gdy clear_telemetry=True (np. zmiana źródła telemetrii lub synchronizacji),
        unieważnia także przygotowane dane telemetrii HUD.
        """
        self._clear_visual_caches()
        if clear_telemetry:
            if getattr(self, "_prepared_hud_export_provider", None) is not None:
                eprov = self._prepared_hud_export_provider
                if eprov is not getattr(self, "_prepared_hud_provider", None):
                    try:
                        from src.ffmpeg.intel_native_exporter import detach_hud_export_provider
                        detach_hud_export_provider(eprov)
                    except Exception:
                        pass
                    if hasattr(eprov, "cleanup"):
                        try:
                            eprov.cleanup()
                        except Exception:
                            pass
            if getattr(self, "_prepared_hud_provider", None) is not None:
                self._preview_previous_hud_provider = self._prepared_hud_provider
                self._preview_previous_source_token = self._hud_source_token()
            self._prepared_hud_provider = None
            self._prepared_hud_export_provider = None
            state = getattr(self, "_hud_data_state", None) or {}
            from src.ffmpeg.intel_native_exporter import intel_hud_data_layout
            current = dict(getattr(self, "layout", {}) or {}, cut_regions=list(getattr(self, "_cut_regions", []) or []))
            source_token = self._hud_source_token() if hasattr(self, "_hud_source_token") else None
            if not (state.get("building") and state.get("source_token") == source_token
                    and state.get("data_layout") == intel_hud_data_layout(current)):
                self._hud_data_state = {}
            if hasattr(self, "_prepare_cache") and self._prepare_cache is not None:
                self._prepare_cache.clear()
            self._chart_data_cache = None

        live_prov = getattr(self, "_live_preview_provider", None)
        if live_prov is not None and not live_prov.is_closed():
            try:
                src_tok = self._hud_source_token() if hasattr(self, "_hud_source_token") else None
                if clear_telemetry:
                    gps_trk = self._project_map_gps_track() if hasattr(self, "_project_map_gps_track") else None
                    live_prov.refresh_for_layout(self.layout, force=True, source_token=src_tok)
                    if gps_trk is not None:
                        live_prov.invalidate_frames(source_token=src_tok, gps_track=gps_trk)
                else:
                    # Purely visual edit: O(1) layout snapshot update, LRU frames stay warm.
                    live_prov.refresh_for_layout(self.layout, force=False, source_token=src_tok)
            except Exception as _lpe:
                print(f"[LIVE PREVIEW] refresh warning: {_lpe}", flush=True)

        if hasattr(self, "layout") and isinstance(self.layout, dict):
            self.layout.pop("_indicator_availability", None)
            # Without the map readiness/export cannot tell an absent source from a pending one.
            if getattr(self, "telemetry", None) is not None and self.layout.get("indicators"):
                try:
                    from src.indicators.availability import compute_indicator_availability, log_indicator_availability
                    avail = compute_indicator_availability(self.layout, telemetry=self.telemetry)
                    self.layout["_indicator_availability"] = {k: v[0] for k, v in avail.items()}
                    log_indicator_availability(avail)
                except Exception as exc:
                    print(f"[INDICATOR AVAILABILITY] recompute failed: {exc}", flush=True)

        # Queued receiver runs after the current edit/load transaction finishes.
        if hasattr(self, "_notify_readiness_changed"):
            self._notify_readiness_changed()

    def cleanup_temporary_resources(self) -> None:
        """Clean up session-owned temporary HUD provider directories."""
        # A HUD preparation still running must stop its worker first: its generation directory is
        # removed only after the worker is confirmed dead (never under live mappings).
        if hasattr(self, "_cancel_sync_bg_debounce"):
            try:
                self._cancel_sync_bg_debounce()
            except Exception:
                pass
        if hasattr(self, "_close_live_preview_provider"):
            try:
                self._close_live_preview_provider()
            except Exception:
                pass
        self._hud_data_state = {}
        try:
            from src.prepared_hud_process import wait_for_preparations
            if not wait_for_preparations(15.0):
                print("[HUD TEMP] preparation worker still active at shutdown: its data is kept", flush=True)
        except Exception:
            pass
        eprov = getattr(self, "_prepared_hud_export_provider", None)
        base = getattr(self, "_prepared_hud_provider", None)
        prev = getattr(self, "_preview_previous_hud_provider", None)
        if eprov is not None and eprov is not base and hasattr(eprov, "cleanup"):
            try:
                eprov.cleanup()
            except Exception:
                pass
        if base is not None and hasattr(base, "cleanup"):
            try:
                base.cleanup()
            except Exception:
                pass
        if prev is not None and prev is not base and prev is not eprov and hasattr(prev, "cleanup"):
            try:
                prev.cleanup()
            except Exception:
                pass
        self._prepared_hud_export_provider = None
        self._prepared_hud_provider = None
        self._preview_previous_hud_provider = None
        try:
            from src.ffmpeg.intel_native_exporter import clear_hud_data_store
            clear_hud_data_store()
        except Exception:
            pass

    def _connect_signals(self) -> None:
        s = self.signals
        s.sig_project_cleared.connect(self.clear_project)
        s.sig_files_selected.connect(self._on_files_selected)
        s.sig_late_telemetry_matched.connect(self.late_attach_telemetry)
        s.sig_activity_detached.connect(self.detach_activity_telemetry)
        s.sig_stream_clicked.connect(self._on_stream_clicked)
        s.sig_indicator_clicked.connect(self._on_stream_clicked)
        s.sig_preview_empty_clicked.connect(self._on_preview_empty_clicked)
        s.sig_indicator_moved.connect(self._on_indicator_moved)
        s.sig_reset_layout.connect(self._on_reset_layout)
        s.sig_save_preset.connect(self._on_save_preset)
        s.sig_add_profile.connect(self._on_add_profile)
        s.sig_load_preset.connect(self._on_load_preset)
        s.sig_preset_load_requested.connect(self._on_preset_load_requested)
        s.sig_preset_delete_requested.connect(self._on_preset_delete_requested)
        s.sig_property_changed.connect(self._on_property_changed)
        s.sig_delete_indicator.connect(self._on_delete_indicator)
        s.sig_render_requested.connect(self._on_render_requested)
        s.sig_render_cancel_requested.connect(self._on_render_cancel_requested)
        s.sig_seek_changed.connect(self._on_seek_changed)
        s.sig_settings_changed.connect(self._on_settings_changed)
        s.sig_playback_start.connect(self._on_playback_start)
        s.sig_playback_stop.connect(self._on_playback_stop)
        s.sig_frame_step.connect(self._on_frame_step)
        s.sig_preview_mode_changed.connect(self._on_preview_mode_changed)
        s.sig_preview_accel_changed.connect(self._on_preview_accel_changed)
        s.sig_data_streams_ready.connect(lambda _: self.refresh_preview_geometry_and_hud())
        # Map preload: refresh the preview when the overview map becomes ready.

        s.sig_save_global_settings.connect(self._on_save_global_settings)
        s.sig_map_ready.connect(self._hud_prep_request_frame, Qt.QueuedConnection)
        s.sig_map_credentials_changed.connect(self._on_map_credentials_changed)
        s.sig_map_online_tiles_changed.connect(self._on_map_online_tiles_changed)
        s.sig_compass_prepared.connect(self._on_compass_prepared)
        s.sig_hud_model_ready.connect(self._on_hud_model_ready, Qt.QueuedConnection)
        s.sig_hud_data_prepared.connect(self._on_hud_data_prepared, Qt.QueuedConnection)
        s.sig_export_readiness_changed.connect(self._advance_project_preparation, Qt.QueuedConnection)
        s.sig_map_progress.connect(self._hud_prep_on_map_progress)
        s.sig_map_status.connect(self._hud_prep_on_map_status)
        s.sig_schedule_mpv_hwdec_check.connect(self._schedule_mpv_hwdec_check)

    def _on_hud_model_ready(self) -> None:
        """Refresh preview whenever a rebuilt HUD model becomes ready (e.g. Lean axis change)."""
        self._hud_prep_request_frame()
        # After initial project load finishes, _hud_prep is None so
        # _hud_prep_request_frame() is a no-op; explicitly re-render preview so
        # indicators hidden during rebuild (like Lean after switching axis) return immediately.
        if (
            getattr(self, "project_ready", False)
            and not getattr(self, "_project_loading", False)
            and getattr(self, "_hud_prep", None) is None
        ):
            self._render_preview()

    def _load_startup_preset(self) -> None:
        """Wczytuje def_layout.json oraz _startup_preset jeśli istnieje."""
        def_layout = default_layout_path(self.base_dir)
        if def_layout.exists():
            try:
                self.layout = normalize_layout(def_layout, 1280, 720)
                self._startup_preset_path = self.layout.get("_startup_preset", "")
                # Przywróć globalny font zapisany w pliku
                saved_font = self.layout.get("global", {}).get("font", "")
                if saved_font:
                    self._global_font_family = saved_font
                    self.font_path = resolve_font_path(saved_font)
                    print(f"[Controller] Przywrócono font: '{saved_font}' -> '{self.font_path}'", flush=True)
                    # Poinformuj GUI o przywróconym foncie (ustawi cmb_font)
                    self.signals.sig_global_font_restored.emit(saved_font)
                # Przywróć tryb dekodowania AMD zapisany w pliku
                saved_decode_mode = self.layout.get("global", {}).get("amd_decode_mode", "gpu")
                self.amd_decode_mode = (saved_decode_mode or "gpu").lower()
                saved_codec = self.layout.get("global", {}).get("amd_codec", "hevc")
                self.amd_codec = (saved_codec or "hevc").lower()
                saved_quality = self.layout.get("global", {}).get("amd_encoder_quality", "FAST")
                self.amd_encoder_quality = (saved_quality or "FAST").upper()
                from src.ffmpeg.hdr_color import normalize_hdr_mode
                self.amd_hdr_mode = normalize_hdr_mode(self.layout.get("global", {}).get("amd_hdr_mode"))
                self.render_mode = str(self.layout.get("global", {}).get("render_mode", "gpu") or "gpu").lower()
                self.signals.sig_amd_decode_mode_restored.emit(self.amd_decode_mode)
                self.signals.sig_amd_codec_restored.emit(self.amd_codec)
                self.signals.sig_amd_encoder_quality_restored.emit(self.amd_encoder_quality)
                self.signals.sig_amd_hdr_mode_restored.emit(self.amd_hdr_mode)
            except Exception as e:
                print(f"[Controller] Błąd wczytywania def_layout.json: {e}", flush=True)
