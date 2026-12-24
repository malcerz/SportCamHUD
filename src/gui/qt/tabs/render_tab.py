"""Zakładka Rendering — podgląd HUD (bez filmu) + opcje eksportu + realny progress.



Układ:

- LEWO: HUD Preview (podgląd samej nakładki, czarne tło, bez filmu); gdy

  zakładka nie renderuje, w tym miejscu widoczny jest współdzielony podgląd

  wideo; zakres eksportu ustawia osobny pasek IN/OUT poniżej.

- PRAWO: Ustawienia eksportu + przycisk [ EKSPORTUJ ] + Anuluj.

- DÓŁ: rzeczywisty pasek postępu + statystyki (Frame/%/FPS/Elapsed/ETA/Status).



Progress bazuje na RZECZYWISTYCH ukończonych klatkach pipeline'u (kontrakt

on_render_progress: completed/total), NIE na timerze ani czasie źródła.

HUD Preview aktualizowany maksymalnie 1×/s (latest-state, bez GPU readback,

bez backpressure) — renderowany w wątku GUI, poza pętlą eksportera.

"""



from __future__ import annotations



import os

import gc

import json

import re

import subprocess

import threading

import time

import traceback

from dataclasses import replace

from datetime import datetime, timedelta, timezone

from pathlib import Path



from PySide6.QtCore import Qt, QTimer

from PySide6.QtGui import QImage, QPixmap, QPainter, QColor

from PySide6.QtWidgets import (

    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QFormLayout, QComboBox,

    QLineEdit, QPushButton, QProgressBar, QLabel, QFileDialog, QMessageBox,

    QScrollArea, QFrame, QSizePolicy, QCheckBox, QListWidget, QListWidgetItem,

)

from PIL import Image



from src.gui.qt.signals import get_signals

from src.gui.qt.widgets.video_preview import VideoPreview, preview_aspect_size

from src.gui.qt.widgets.export_frame_preview import ExportFramePreview

from src.gui.qt.widgets.discrete_slider import DiscreteSlider, BitrateControl

from src.gui.export_preview import compose_export_preview

from src.ffmpeg.encoder_profile import EncoderProfile, DEFAULT_ENCODER_PROFILE, LEGACY_DEFAULT_ENCODER_PROFILE

from src.ffmpeg.amd_hevc_preview import (

    AMDContinuousHEVCPreview,

    AMDGPUNativeFrameTapPreview,

)

from src.telemetry_resolver import build_activity_range_cache

from src.export_paths import (

    legacy_default_export_dir,

    load_default_export_dir,

    requires_deferred_validation,

    resolve_export_path,

)

from src.render_progress import (

    RenderCancelReason,

    RenderCancelRequest,

    RenderProgressState,

    format_render_progress_status,

    next_render_generation_id,

)

from src.gui.export_queue import ExportJob, ExportQueue, ENABLE_YOUTUBE_UPLOAD_UI
from src.gui.render_ui_throttle import RENDER_STATS_INTERVAL_S, UpdateThrottle, render_state_key
from src.local_time import resolve_display_timezone
from src.gui.qt.i18n import tr, tr_text

# Animation step of the export progress bar; the bar itself shows whole percents.
_RENDER_TICK_MS = 100





EXPORT_PREVIEW_DIM_ALPHA = 24


def _queue_attempt_kw(attempt) -> dict:
    """P10.57D3: queue callbacks carry their render attempt when it is known."""
    return {} if attempt is None else {"attempt": attempt}





def dim_export_preview_qimage(

    frame: QImage,

    *,

    render_active: bool,

    alpha: int = EXPORT_PREVIEW_DIM_ALPHA,

) -> QImage:

    """Return an owned Export Preview copy, dimmed only during rendering."""

    result = frame.convertToFormat(QImage.Format_ARGB32).copy()

    if not render_active:

        return result

    painter = QPainter(result)

    painter.fillRect(result.rect(), QColor(0, 0, 0, int(alpha)))

    painter.end()

    return result





class RenderTab(QWidget):

    """Zakładka opcji renderowania z podglądem i zakresem eksportu IN/OUT."""



    # ── Zakresy JEDNEGO wspólnego paska postępu eksportu (0..100%) ───────

    # "Przygotowywanie HUD"  ->  0..10%

    # rendering klatek       -> 10..98%

    # finalizacja (mux)      -> 98..100%

    _HUD_PREP_START = 0.0

    _HUD_PREP_END = 10.0

    _RENDER_START = 10.0

    _RENDER_END = 98.0

    _FINALIZE_START = 98.0

    _FINALIZE_END = 100.0

    _EXPORT_PREVIEW_INTERVAL_S = 2.0



    def __init__(self, preview: VideoPreview | None = None) -> None:

        super().__init__()

        self.signals = get_signals()

        self._controller: object = None

        self._gpu_capabilities = None

        self._owns_preview = preview is None

        self.video_preview = preview if preview is not None else VideoPreview()

        # Znaczniki A/B zaznaczenia: klatki na skróconej osi + ich czas oryginalny

        self._in_orig: float | None = None

        self._out_orig: float | None = None

        self._in_frame: int | None = None

        self._out_frame: int | None = None


        self._user_edited_output = False

        self._last_output_dir: str = ""

        self._source_dimensions: tuple[int | None, int | None] = (None, None)

        # Stan renderingu / HUD preview (latest-state, maks. 1 Hz)

        self._rendering = False

        self._cancelling = False

        self._render_start = 0.0

        self._render_total = 0

        self._hud_ts: float | None = None

        self._hud_chart_data = None

        self._hud_prepare_cache: dict | None = None

        self._queue_wait: dict | None = None  # queue job waiting for READY data

        self._last_preview_time = 0.0

        self._preview_busy = False

        self._preview_lock = threading.Lock()

        self._preview_pending_ts: float | None = None

        self._preview_request_seq = 0

        self._preview_emitted_seq = 0

        self._preview_worker_active = False

        self._preview_worker_thread: threading.Thread | None = None

        self._preview_stop_event = threading.Event()

        self._preview_generation_id = 0

        self._preview_decode_active = 0

        self._preview_failed = False

        self._preview_fault_injected = False

        self._preview_update_times_ms: list[float] = []

        self._preview_worker_starts = 0

        self._preview_resources_reported = False

        self._preview_decoder = "none"

        self._preview_hardware_decode = "off"

        self._preview_device = "CPU"

        self._export_preview_lightweight = False

        self._preview_encoder_text = "amd"

        self._preview_hud_option = "Auto"

        self._preview_cached_video_frame: Image.Image | None = None

        self._preview_last_video_decode_ts: float | None = None

        self._preview_had_lifecycle = False

        self._preview_snapshot_labels: set[str] = set()

        self._pending_hud_switch_log = False

        self._render_generation_id = 0

        self._render_state_enabled = False

        self._render_state: RenderProgressState | None = None

        self._last_power_snapshot = None

        self._last_cpu_power_snapshot = None

        self._cpu_power_monitor = None

        self._export_preview_native = False

        self._export_preview_hevc = False

        self._amd_export_preview_session: AMDContinuousHEVCPreview | AMDGPUNativeFrameTapPreview | None = None

        self._export_preview_gpu_tap = False

        self._intel_preview_channel = None

        self._cpu_preview_tap = None

        self._last_continuous_hevc_stats: dict[str, object] = {}

        self._gpu_tap_pending_payload: tuple | None = None

        self._gpu_tap_signal_pending = False

        self._export_preview_logged = False

        self._export_preview_log_lock = threading.Lock()

        # Płynna animacja wspólnego paska: target (backend) vs display (GUI)

        self._render_target = 0.0

        self._render_display = 0.0

        self._is_indeterminate = False

        self._render_timer = QTimer(self)

        self._render_timer.setInterval(_RENDER_TICK_MS)
        self._stats_throttle = UpdateThrottle(RENDER_STATS_INTERVAL_S)
        self._stats_pending: RenderProgressState | None = None

        self._render_timer.timeout.connect(self._render_tick)

        # Stan i timer fazy finalizacji

        self._in_finalize = False

        self._finalize_start_mono: float | None = None

        self._finalize_stage: str = ""

        self._finalize_drain_pct: float | None = None

        self._finalize_file_size: int = 0

        self._finalize_write_speed: float = 0.0

        self._finalize_stall_warning: bool = False

        self._finalize_stall_seconds: int = 0

        self._last_finalize_tick_sec: int = -1

        self._build_ui()
        self._theme_sig = None
        self._apply_theme_colors()
        try:
            from PySide6.QtGui import QGuiApplication
            QGuiApplication.styleHints().colorSchemeChanged.connect(lambda *_: self._apply_theme_colors(force=True))
            from src.gui.qt.theme_manager import ThemeManager
            _tm = ThemeManager.instance()
            if _tm is not None:
                _tm.theme_changed.connect(lambda *_: self._apply_theme_colors(force=True))
        except Exception:
            pass

        self._connect_signals()

        self.chk_hud_preview.stateChanged.connect(self._on_preview_checkbox_changed)

        if self._owns_preview:

            self._connect_preview_signals()

        self._log_preview_resource_snapshot("A_fresh_before_render")

        # ── Kolejka eksportu ──────────────────────────────────────────────

        self._export_queue = None   # inicjalizowany w _init_export_queue()

        self._queue_paused = True

        self._active_queue_job_id: str | None = None

        self._current_render_queue_job_id: str | None = None

        # P10.57D3: render attempt of the queue job this tab is rendering.
        self._active_queue_attempt: int | None = None

        self._in_end_render = False



    # ═════════════════════════════════════════════════════════════════════

    # Budowa UI

    # ═════════════════════════════════════════════════════════════════════



    def _build_ui(self) -> None:

        vbox = QVBoxLayout(self)

        vbox.setContentsMargins(0, 0, 0, 0)

        vbox.setSpacing(4)



        # ── Poziom główny: LEWO podgląd / PRAWO opcje+eksport ────────────

        main = QHBoxLayout()

        main.setContentsMargins(0, 0, 0, 0)

        main.setSpacing(8)



        # LEWY: HUD Preview (podczas renderingu) / wideo IN/OUT (idle)

        self.left_panel = QWidget()

        self.left_panel.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)

        left_layout = QVBoxLayout(self.left_panel)

        left_layout.setContentsMargins(0, 4, 4, 4)

        left_layout.setSpacing(4)



        # HUD Preview widget (czarne tło, bez filmu) — domyślnie ukryty

        self.hud_preview_label = ExportFramePreview(tr("Renderowanie..."))

        self.hud_preview_label.setAlignment(Qt.AlignCenter)

        self.hud_preview_label.setStyleSheet(

            "QLabel { background-color: #000000; color: #888; "

            "border: 1px solid #333; font-size: 15px; }"

        )

        self.hud_preview_label.setVisible(False)

        left_layout.addWidget(self.hud_preview_label, 0)



        # Współdzielony, neutralny podgląd wideo (tryb idle)

        self.preview_slot = QWidget()

        self.preview_slot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self.preview_slot_layout = QVBoxLayout(self.preview_slot)

        self.preview_slot_layout.setContentsMargins(0, 0, 0, 0)

        self.preview_slot_layout.setSpacing(0)

        left_layout.addWidget(self.preview_slot, 0)

        if self._owns_preview:

            self.preview_slot_layout.addWidget(self.video_preview)



        left_layout.addLayout(self._build_inout_bar())

        left_layout.addStretch(1)



        main.addWidget(self.left_panel)



        # PRAWY: Ustawienia eksportu + przycisk Eksportuj pod nimi

        self.right_panel = QWidget()

        self.right_panel.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)

        self.right_panel.setMinimumWidth(280)

        right_layout = QVBoxLayout(self.right_panel)

        right_layout.setContentsMargins(0, 0, 0, 0)

        right_layout.setSpacing(8)



        group = QGroupBox(tr("Ustawienia eksportu"))

        group.setStyleSheet("QGroupBox { font-size: 13px; font-weight: bold; }")

        form = QFormLayout(group)

        form.setSpacing(10)



        self.cmb_render_mode = QComboBox()

        self.cmb_render_mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

        self.cmb_render_mode.setMinimumContentsLength(10)

        self.cmb_render_mode.addItem("GPU", "gpu")

        self.cmb_render_mode.addItem(tr("GPU + CPU (eksperymentalny)"), "hybrid")

        self.cmb_render_mode.addItem("CPU", "cpu")

        self.cmb_render_mode.setToolTip(

            tr("GPU: sprawdzona ścieżka produkcyjna. CPU: software renderer. "

            "GPU + CPU jest eksperymentalny; bez bezpiecznego wspólnego "

            "handoffu do jednego enkodera końcowego automatycznie pozostaje GPU-only.")

        )

        self.cmb_render_mode.currentIndexChanged.connect(

            lambda idx: self.signals.sig_settings_changed.emit(

                "render_mode", self.cmb_render_mode.itemData(idx) or "gpu"

            )

        )

        form.addRow(tr("Tryb renderowania:"), self.cmb_render_mode)



        self.cmb_encoder = QComboBox()

        self.cmb_encoder.setToolTip(

            tr("auto = wykryty najlepszy backend, amd = AMD AMF (GPU), "

            "nv = NVIDIA NVENC, intel = Intel QuickSync, cpu = software")

        )

        self._populate_encoders(preserve_selection=False)

        form.addRow(tr("Encoder:"), self.cmb_encoder)

        self.lbl_generic_adapter = QLabel(tr("Karta graficzna:"))

        self.cmb_generic_adapter = QComboBox()

        self.cmb_generic_adapter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

        self.cmb_generic_adapter.setMinimumContentsLength(14)

        self.cmb_generic_adapter.setToolTip(

            tr("Wybór sprzętowego adaptera GPU dla backendu Generic (D3D11).\n"

            "Auto: zachowuje domyślną kolejność i przechodzi do kolejnego obsługiwanego GPU, jeśli pierwszy nie przejdzie sondy.\n"

            "Ręczny wybór: dekodowanie, kompozycja HUD i kodowanie działają wyłącznie na wskazanej karcie (bez cichego przełączania).")

        )

        self._generic_hw_adapter_count = 0

        self._populate_generic_adapters(preserve_selection=False)

        form.addRow(self.lbl_generic_adapter, self.cmb_generic_adapter)

        self.lbl_generic_adapter.setVisible(False)

        self.cmb_generic_adapter.setVisible(False)

        self.lbl_cpu_mode_warning = QLabel("")

        self.lbl_cpu_mode_warning.setWordWrap(True)

        self.lbl_cpu_mode_warning.setStyleSheet("color: #e6a700; font-size: 11px; font-weight: bold;")

        self.lbl_cpu_mode_warning.setVisible(False)

        form.addRow("", self.lbl_cpu_mode_warning)



        self.widget_amd_options = QWidget()

        layout_amd = QFormLayout(self.widget_amd_options)

        layout_amd.setContentsMargins(0, 0, 0, 0)

        layout_amd.setSpacing(4)



        self.cmb_amd_decode = QComboBox()

        self.cmb_amd_decode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

        self.cmb_amd_decode.setMinimumContentsLength(10)

        self.cmb_amd_decode.addItem(tr("GPU — sprzętowe (zalecane)"), "gpu")

        self.cmb_amd_decode.addItem(tr("CPU — programowe"), "cpu")

        self.cmb_amd_decode.setToolTip(

            tr("Wybór metody dekodowania materiału wideo w backendzie AMD.\n"

            "Tryb CPU może być znacznie wolniejszy od GPU i mocno obciążać procesor.")

        )



        self.lbl_cpu_warning = QLabel(tr("Tryb CPU może być znacznie wolniejszy od GPU i mocno obciążać procesor."))

        self.lbl_cpu_warning.setWordWrap(True)

        self.lbl_cpu_warning.setStyleSheet("color: #e6a700; font-size: 11px; font-weight: normal;")

        self.lbl_cpu_warning.setVisible(False)



        def _on_decode_changed(idx: int) -> None:

            val = self.cmb_amd_decode.itemData(idx)

            self.lbl_cpu_warning.setVisible(val == "cpu")

            self.signals.sig_settings_changed.emit("amd_decode_mode", val)



        self.cmb_amd_decode.currentIndexChanged.connect(_on_decode_changed)



        row_decode = QVBoxLayout()

        row_decode.setSpacing(4)

        row_decode.addWidget(self.cmb_amd_decode)

        row_decode.addWidget(self.lbl_cpu_warning)

        layout_amd.addRow(tr("Dekodowanie AMD:"), row_decode)



        self.cmb_amd_codec = QComboBox()

        self.cmb_amd_codec.addItem("HEVC / H.265", "hevc")

        self.cmb_amd_codec.addItem("H.264 / AVC", "h264")



        # Dynamic AV1 hardware capability check

        has_av1 = False

        try:

            from src.ffmpeg.amd_capabilities import get_gpu_capabilities

            caps = get_gpu_capabilities()

            if getattr(caps, "av1_encode_available", False):

                has_av1 = True

        except Exception:

            has_av1 = False



        if has_av1:

            self.cmb_amd_codec.addItem("AV1", "av1")

            self.cmb_amd_codec.setToolTip(

                tr("Wybór kodeka wideo w backendzie AMD AMF.\n"

                "HEVC / H.265: domyślny, wysoka kompresja.\n"

                "H.264 / AVC: natywny AMD AMF, wysoka kompatybilność (8-bit SDR).\n"

                "AV1: sprzętowy AMD AMF AV1 nowej generacji.")

            )

        else:

            self.cmb_amd_codec.setToolTip(

                tr("Wybór kodeka wideo w backendzie AMD AMF.\n"

                "HEVC / H.265: domyślny, wysoka kompresja.\n"

                "H.264 / AVC: natywny AMD AMF, wysoka kompatybilność (8-bit SDR).")

            )



        def _on_amd_codec_changed(idx: int) -> None:

            val = self.cmb_amd_codec.itemData(idx) or "hevc"

            self.signals.sig_settings_changed.emit("amd_codec", val)



        self.cmb_amd_codec.currentIndexChanged.connect(_on_amd_codec_changed)

        layout_amd.addRow(tr("Koder wideo:"), self.cmb_amd_codec)



        self.cmb_amd_quality = DiscreteSlider([

            ("Szybki", "FAST"),

            ("Zbalansowany", "BALANCED"),

            ("Jakość", "QUALITY"),

        ])

        self.cmb_amd_quality.setCurrentText("Zbalansowany")

        self.cmb_amd_quality.setToolTip(

            tr("Wybór profilu jakości kodowania w backendzie AMD AMF:\n"

            "Szybki: AMF SPEED (maksymalna wydajność).\n"

            "Zbalansowany: AMF BALANCED (rekomendowany zbalansowany).\n"

            "Jakość: AMF QUALITY (wysoka jakość).")

        )



        def _on_quality_changed(idx: int) -> None:

            val = self.cmb_amd_quality.itemData(idx) or "BALANCED"

            self.signals.sig_settings_changed.emit("amd_encoder_quality", val)



        self.cmb_amd_quality.currentIndexChanged.connect(_on_quality_changed)

        layout_amd.addRow(tr("Profil encodera:"), self.cmb_amd_quality)



        # ── ETAP 5Z.2: Tryb HDR — aktywny tylko po wykryciu materiału HLG ──

        from src.ffmpeg.hdr_color import (

            DEFAULT_HDR_MODE, HDR_MODES, HDR_MODE_DESCRIPTIONS, HDR_MODE_LABELS,

        )

        self.widget_hdr_mode = QWidget()

        hdr_box = QVBoxLayout(self.widget_hdr_mode)

        hdr_box.setContentsMargins(0, 0, 0, 0)

        hdr_box.setSpacing(4)

        hdr_row = QHBoxLayout()

        hdr_row.setContentsMargins(0, 0, 0, 0)

        hdr_row.addWidget(QLabel(tr("Tryb HDR:")))

        self.cmb_hdr_mode = QComboBox()

        for _mode in HDR_MODES:

            self.cmb_hdr_mode.addItem(tr(HDR_MODE_LABELS[_mode]), _mode)

            self.cmb_hdr_mode.setItemData(

                self.cmb_hdr_mode.count() - 1, tr(HDR_MODE_DESCRIPTIONS[_mode]), Qt.ItemDataRole.ToolTipRole)

        self.cmb_hdr_mode.setCurrentIndex(self.cmb_hdr_mode.findData(DEFAULT_HDR_MODE))

        hdr_row.addWidget(self.cmb_hdr_mode, 1)

        hdr_box.addLayout(hdr_row)

        self.lbl_hdr_mode_desc = QLabel(tr(HDR_MODE_DESCRIPTIONS[DEFAULT_HDR_MODE]))

        self.lbl_hdr_mode_desc.setWordWrap(True)

        self.lbl_hdr_mode_desc.setStyleSheet("color: #888;")

        hdr_box.addWidget(self.lbl_hdr_mode_desc)

        self.widget_hdr_mode.setVisible(False)

        self.lbl_hdr_source_info = QLabel("")

        self.lbl_hdr_source_info.setWordWrap(True)

        self.lbl_hdr_source_info.setStyleSheet("color: #d08000;")

        self.lbl_hdr_source_info.setVisible(False)

        self._source_color_summary: dict = {}



        def _on_hdr_mode_changed(idx: int) -> None:

            val = self.cmb_hdr_mode.itemData(idx) or DEFAULT_HDR_MODE

            self.lbl_hdr_mode_desc.setText(tr(HDR_MODE_DESCRIPTIONS.get(val, "")))

            self.signals.sig_settings_changed.emit("amd_hdr_mode", val)



        self.cmb_hdr_mode.currentIndexChanged.connect(_on_hdr_mode_changed)

        layout_amd.addRow(self.widget_hdr_mode)

        layout_amd.addRow(self.lbl_hdr_source_info)

        form.addRow(self.widget_amd_options)



        # ── NVIDIA Options (Stage 8L) ──────────────────────────────────

        self.widget_nvidia_options = QWidget()

        layout_nvidia = QFormLayout(self.widget_nvidia_options)

        layout_nvidia.setContentsMargins(0, 0, 0, 0)

        layout_nvidia.setSpacing(6)



        self.cmb_nvidia_backend = QComboBox()

        self.cmb_nvidia_backend.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

        self.cmb_nvidia_backend.setMinimumContentsLength(14)

        self.cmb_nvidia_backend.setToolTip(

            tr("NVIDIA CUDA: hybrydowy pipeline z workerami CPU i FFmpeg NVENC (Domyślny/Produkcyjny).\n"

            "NVIDIA Native D3D11 (Experimental): akcelerowany sprzętowo pipeline D3D11VA + Direct2D HUD + GPU map + NVENC.")

        )

        self._populate_nvidia_backends()

        layout_nvidia.addRow(tr("Backend NVIDIA:"), self.cmb_nvidia_backend)



        self.cmb_nvidia_codec = QComboBox()

        self.cmb_nvidia_codec.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

        self.cmb_nvidia_codec.setMinimumContentsLength(14)

        self.cmb_nvidia_codec.setToolTip(tr("Wybór sprzętowego kodeka wideo NVIDIA NVENC."))

        self.lbl_nvidia_cuda_10bit_info = QLabel(
            tr("Kompozycja CUDA wykorzystuje 8-bitową precyzję. "
            "Aby zachować pełną głębię 10-bit, wybierz Native D3D11 lub Generic (HEVC).")
        )
        self.lbl_nvidia_cuda_10bit_info.setWordWrap(True)
        self.lbl_nvidia_cuda_10bit_info.setStyleSheet("color: #d08000; font-size: 11px; font-weight: normal;")
        self.lbl_nvidia_cuda_10bit_info.setVisible(False)

        self._populate_nvidia_codecs(preserve_selection=False)

        row_nvidia_codec = QVBoxLayout()
        row_nvidia_codec.setSpacing(2)
        row_nvidia_codec.addWidget(self.cmb_nvidia_codec)
        row_nvidia_codec.addWidget(self.lbl_nvidia_cuda_10bit_info)
        layout_nvidia.addRow(tr("Koder wideo:"), row_nvidia_codec)



        self.cmb_nvidia_quality = DiscreteSlider([

            ("Szybki", "P1"),

            ("Zbalansowany", "P3"),

            ("Jakość", "P5"),

        ])

        self.cmb_nvidia_quality.setCurrentText("P3")

        self.cmb_nvidia_quality.setToolTip(

            tr("Profil jakości/szybkości kodowania NVIDIA NVENC:\n"

            "Szybki: preset P1 (Real-Time, maksymalna wydajność).\n"

            "Zbalansowany: preset P3 (rekomendowany zbalansowany).\n"

            "Jakość: preset P5 (wysoka jakość; developerski override przez SC_H_NVIDIA_QUALITY_PRESET / TELEM_NVIDIA_QUALITY_PRESET).")

        )

        layout_nvidia.addRow(tr("Profil encodera:"), self.cmb_nvidia_quality)





        # ── CPU Options (libx265) ──────────────────────────────────

        self.widget_cpu_options = QWidget()

        layout_cpu = QFormLayout(self.widget_cpu_options)

        layout_cpu.setContentsMargins(0, 0, 0, 0)

        layout_cpu.setSpacing(4)



        self.cmb_cpu_profile = DiscreteSlider([

            ("Szybki", "fast"),

            ("Zbalansowany", "balanced"),

            ("Jakość", "quality"),

        ])

        self.cmb_cpu_profile.setCurrentIndex(self.cmb_cpu_profile.findData("balanced"))

        self.cmb_cpu_profile.setToolTip(

            tr("Profil kodowania CPU libx265 (Main10):\n"

            "Szybki: preset ultrafast (najszybszy, najniższa efektywność kompresji).\n"

            "Zbalansowany: preset faster.\n"

            "Jakość: preset medium (najwolniejszy).")

        )

        self.cmb_x265_preset = self.cmb_cpu_profile  # legacy alias

        layout_cpu.addRow(tr("Profil enkodera:"), self.cmb_cpu_profile)



        self.cmb_cpu_rate_mode = QComboBox()

        self.cmb_cpu_rate_mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

        self.cmb_cpu_rate_mode.setMinimumContentsLength(10)

        self.cmb_cpu_rate_mode.addItem(tr("Bitrate (średni, ABR)"), "abr")

        self.cmb_cpu_rate_mode.addItem(tr("Stała jakość (CRF 24)"), "crf")

        self.cmb_cpu_rate_mode.setToolTip(

            tr("Bitrate (ABR): enkoder dąży do średniego bitrate z suwaka; to nie jest CBR\n"

            "i nie ma twardego limitu, krótkie filmy mogą odbiegać od wartości.\n"

            "Stała jakość (CRF 24): rozmiar zależy od treści, suwak bitrate jest ignorowany.\n"

            "Projekty zapisane przed P0.3 zachowują dotychczasowe kodowanie: Jakość (medium) + CRF 24.")

        )

        layout_cpu.addRow(tr("Kontrola bitrate:"), self.cmb_cpu_rate_mode)



# ── Intel Options (Etap 8B) ──────────────────────────────────

        self.widget_intel_options = QWidget()

        layout_intel = QFormLayout(self.widget_intel_options)

        layout_intel.setContentsMargins(0, 0, 0, 0)

        layout_intel.setSpacing(6)



        self.cmb_intel_codec = QComboBox()

        self.cmb_intel_codec.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

        self.cmb_intel_codec.setMinimumContentsLength(14)

        self.cmb_intel_codec.setToolTip(

            tr("Wybór sprzętowego enkodera Intel Quick Sync Video (oneVPL).\n"

            "AV1: 10-bit na obsługiwanych GPU.\n"

            "H.264: 8-bit SDR (BT.709 tone-mapped z zachowaniem świateł).\n"

            "H.265: Main10 (10-bit) lub 8-bit SDR.\n"
            "SDR lub HDR/HLG zależy od konfiguracji kolorów eksportu.")

        )



        self.lbl_intel_codec_info = QLabel(tr("Format: HDR 10-bit (HLG / BT.2020)"))

        self.lbl_intel_codec_info.setWordWrap(True)

        self.lbl_intel_codec_info.setStyleSheet("color: #72b0ff; font-size: 11px; font-weight: normal;")



        self._populate_intel_codecs(preserve_selection=False)

        self.cmb_intel_codec.currentIndexChanged.connect(self._on_intel_codec_changed)



        row_intel_codec = QVBoxLayout()

        row_intel_codec.setSpacing(2)

        row_intel_codec.addWidget(self.cmb_intel_codec)

        row_intel_codec.addWidget(self.lbl_intel_codec_info)

        layout_intel.addRow(tr("Koder wideo:"), row_intel_codec)



        # Intel Encoder Profile

        from src.ffmpeg.encoder_profile import EncoderProfile, DEFAULT_ENCODER_PROFILE, LEGACY_DEFAULT_ENCODER_PROFILE

        self.cmb_intel_profile = DiscreteSlider([

            ("Szybki", "fast"),

            ("Zbalansowany", "balanced"),

            ("Jakość", "quality"),

        ])

        idx_bal = self.cmb_intel_profile.findData(DEFAULT_ENCODER_PROFILE.value)

        if idx_bal >= 0:

            self.cmb_intel_profile.setCurrentIndex(idx_bal)

        self.cmb_intel_profile.setToolTip(

            tr("Profil jakości/szybkości enkodera Intel Quick Sync (oneVPL):\n"

            "Szybki: maksymalna wydajność kodowania.\n"

            "Zbalansowany: domyślny profil produkcyjny.\n"

            "Jakość: wyższa złożoność i jakość kodowania.")

        )

        layout_intel.addRow(tr("Profil enkodera:"), self.cmb_intel_profile)

        self.cmb_encoder_profile = self.cmb_intel_profile

        form.addRow(self.widget_intel_options)

        def _update_backend_visibility():

            enc = self.cmb_encoder.currentText().strip().lower()

            if enc == "auto":

                try:

                    from src.ffmpeg.backend_capabilities import resolve_auto_backend

                    enc = resolve_auto_backend().lower()

                except Exception:

                    enc = ""

            is_amd = enc in ("amd", "amd_native")

            is_nv = enc in ("nv", "nvidia")

            is_intel = enc in ("intel", "qsv")

            is_cpu = enc in ("cpu", "cpu_x265")

            is_generic = enc == "generic"

            self.widget_amd_options.setVisible(is_amd)

            self.widget_nvidia_options.setVisible(is_nv)

            self.widget_intel_options.setVisible(is_intel)

            if hasattr(self, "widget_generic_options"):

                self.widget_generic_options.setVisible(is_generic)

            if hasattr(self, "cmb_generic_adapter") and hasattr(self, "lbl_generic_adapter"):

                if is_generic and getattr(self, "_generic_hw_adapter_count", 0) == 0:

                    self._populate_generic_adapters(preserve_selection=True)

                show_generic_gpu = bool(is_generic and getattr(self, "_generic_hw_adapter_count", 0) >= 2)

                self.lbl_generic_adapter.setVisible(show_generic_gpu)

                self.cmb_generic_adapter.setVisible(show_generic_gpu)

            if is_intel:

                self._populate_intel_codecs(preserve_selection=True)

            if is_nv:

                self._populate_nvidia_codecs(preserve_selection=True)

                self.cmb_nvidia_codec.setEnabled(True)

                self.cmb_nvidia_quality.setEnabled(True)

                self._update_nvidia_cuda_precision_notice()

            elif hasattr(self, "lbl_nvidia_cuda_10bit_info"):

                self.lbl_nvidia_cuda_10bit_info.setVisible(False)

            if hasattr(self, "widget_cpu_options"):

                self.widget_cpu_options.setVisible(is_cpu)

            if hasattr(self, "cmb_cpu_rate_mode") and hasattr(self, "edit_bitrate"):

                self.edit_bitrate.setEnabled(

                    not (is_cpu and self.cmb_cpu_rate_mode.currentData() == "crf"))



            # Dynamic Hardware Capability Detection (AMD AMF & NVIDIA NVENC)

            if hasattr(self, "cmb_resolution"):

                try:

                    from src.ffmpeg.amd_capabilities import get_gpu_capabilities

                    caps = self._gpu_capabilities or get_gpu_capabilities()

                    max_w = caps.max_encode_width if caps.status == "OK" else None

                    max_h = caps.max_encode_height if caps.status == "OK" else None

                except Exception:

                    caps = None

                    max_w, max_h = None, None



                nv_codec_sel = (

                    (self.cmb_nvidia_codec.currentData() or self.cmb_nvidia_codec.currentText())

                    if hasattr(self, "cmb_nvidia_codec") else "hevc"

                )

                nv_backend_sel = (

                    (self.cmb_nvidia_backend.currentData() or "native_d3d11")

                    if hasattr(self, "cmb_nvidia_backend") else "native_d3d11"

                )



                from src.ffmpeg.command_builder import RESOLUTION_MAP

                for i in range(self.cmb_resolution.count()):

                    res_name = self.cmb_resolution.itemText(i)

                    target_res = RESOLUTION_MAP.get(res_name)

                    if target_res is None and res_name.strip().lower() == "source":

                        sw, sh = self._source_dimensions

                        if sw and sh:

                            target_res = (sw, sh)

                    if target_res is not None and is_amd:

                        w, h = target_res

                        supported = caps.supports_encode(w, h) if caps is not None else None

                        if supported is False:

                            tip = (

                                tr('Sprzętowy enkoder tego GPU obsługuje maksymalnie {0}×{1}.', f'{max_w}', f'{max_h}')

                            )

                            self.cmb_resolution.setItemEnabled(i, False, tip)

                        elif supported is None:

                            self.cmb_resolution.setItemEnabled(

                                i, True,

                                tr("Capabilities GPU UNKNOWN — rozdzielczość zostanie sprawdzona przed renderem."),

                            )

                        else:

                            self.cmb_resolution.setItemEnabled(i, True)

                    elif target_res is not None and is_nv:

                        w, h = target_res

                        try:

                            from src.ffmpeg.backend_capabilities import check_nvidia_encode_resolution

                            nv_ok, nv_reason, _ = check_nvidia_encode_resolution(

                                w, h, codec=str(nv_codec_sel), nvidia_backend=str(nv_backend_sel)

                            )

                        except Exception:

                            nv_ok, nv_reason = True, ""

                        if not nv_ok:

                            self.cmb_resolution.setItemEnabled(i, False, nv_reason)

                        else:

                            self.cmb_resolution.setItemEnabled(i, True)

                    else:

                        # CPU x265, Intel have no resolution limit here

                        self.cmb_resolution.setItemEnabled(i, True)



                if is_amd or is_nv:

                    curr_idx = self.cmb_resolution.currentIndex()

                    if not self.cmb_resolution.isItemEnabled(curr_idx):

                        old_resolution = self.cmb_resolution.currentText()

                        self.cmb_resolution.setCurrentText("4k")

                        if old_resolution != "4k":

                            source_w, source_h = self._source_dimensions

                            requested = (

                                f"{source_w}x{source_h}"

                                if (old_resolution.strip().lower() == "source" and source_w and source_h)

                                else old_resolution

                            )

                            print(

                                "OUTPUT_RESOLUTION_CLAMPED=True "

                                f"FROM={requested} TO=3840x2160 "

                                "REASON=ENCODER_CAPABILITY",

                                flush=True,

                            )



        self._update_backend_visibility = _update_backend_visibility

        def _update_cpu_mode_warning() -> None:

            if not hasattr(self, "lbl_cpu_mode_warning"):

                return

            rm = str(self.cmb_render_mode.currentData() or "gpu").strip().lower()

            enc = (self.cmb_encoder.currentText() or "").strip().lower()

            if rm == "cpu":

                self.lbl_cpu_mode_warning.setText(tr("Tryb CPU (programowy libx265): znacznie wolniejszy niż GPU, wysokie obciążenie CPU."))

                self.lbl_cpu_mode_warning.setVisible(True)

            elif enc == "cpu":

                self.lbl_cpu_mode_warning.setText(tr("Wybrano jawnie Encoder=cpu (kodowanie programowe CPU libx265 zamiast GPU)."))

                self.lbl_cpu_mode_warning.setVisible(True)

            else:

                self.lbl_cpu_mode_warning.setText("")

                self.lbl_cpu_mode_warning.setVisible(False)

        self._update_cpu_mode_warning = _update_cpu_mode_warning

        self.cmb_render_mode.currentIndexChanged.connect(lambda _: self._update_cpu_mode_warning())

        self.cmb_encoder.currentIndexChanged.connect(lambda _: self._update_cpu_mode_warning())

        self.cmb_encoder.currentIndexChanged.connect(lambda _: self._update_backend_visibility())

        self._update_cpu_mode_warning()

        # Prepare-on-load: the export backend/resolution decides the map tiles

        # to prepare; a change re-prepares only what is missing.

        self.cmb_encoder.currentIndexChanged.connect(lambda _: self._on_export_target_changed())

        self.cmb_nvidia_backend.currentIndexChanged.connect(lambda _: self._populate_nvidia_codecs(preserve_selection=True))

        self.cmb_nvidia_backend.currentIndexChanged.connect(lambda _: _update_backend_visibility())

        self.cmb_nvidia_backend.currentIndexChanged.connect(lambda _: self._on_export_target_changed())

        self.cmb_nvidia_codec.currentIndexChanged.connect(lambda _: _update_backend_visibility())



        # ── Generic Options ──────────────────────────────────────────

        self.widget_generic_options = QWidget()

        layout_generic = QFormLayout(self.widget_generic_options)

        layout_generic.setContentsMargins(0, 0, 0, 0)

        layout_generic.setSpacing(6)



        self.cmb_generic_profile = DiscreteSlider([

            ("Szybki", "fast"),

            ("Zbalansowany", "balanced"),

            ("Jakość", "quality"),

        ])

        idx_bal = self.cmb_generic_profile.findData(DEFAULT_ENCODER_PROFILE.value)

        if idx_bal >= 0:

            self.cmb_generic_profile.setCurrentIndex(idx_bal)

        self.cmb_generic_profile.setToolTip(

            tr("Profil jakości/szybkości enkodera Generic (D3D11 / fallback CPU):\n"

            "Szybki: maksymalna wydajność kodowania.\n"

            "Zbalansowany: domyślny profil produkcyjny.\n"

            "Jakość: wyższa złożoność i jakość kodowania.")

        )

        layout_generic.addRow(tr("Profil enkodera:"), self.cmb_generic_profile)



        form.addRow(self.widget_nvidia_options)

        form.addRow(self.widget_cpu_options)

        form.addRow(self.widget_generic_options)



        self.cmb_resolution = DiscreteSlider([

            "480p", "720p", "1080p", "4k", "5.3k", "8k", "source",

        ])

        self.cmb_resolution.setCurrentText("source")

        form.addRow(tr("Rozdzielczość:"), self.cmb_resolution)

        self.cmb_resolution.currentIndexChanged.connect(lambda _: self._on_export_target_changed())

        _update_backend_visibility()



        self.cmb_rotation = QComboBox()

        self.cmb_rotation.addItems(["auto", "0", "90", "180", "270"])

        form.addRow(tr("Rotacja:"), self.cmb_rotation)



        self.cmb_update_rate = DiscreteSlider(["Quarter", "Half", "Full"])

        self.cmb_update_rate.setCurrentText("Full")

        form.addRow(tr("Częstotliwość HUD:"), self.cmb_update_rate)



        self.cmb_hud_resolution = DiscreteSlider(["Auto", "100%", "75%", "50%"])

        self.cmb_hud_resolution.setCurrentText("Auto")

        self.cmb_hud_resolution.setToolTip(

            tr("Rozmiar rastra HUD względem rozdzielczości eksportu; "

            "Auto wybiera zwalidowany 75% dla Intel 4K (2560x1440), "

            "dla pozostałych 100%.")

        )

        form.addRow(tr("Rozdzielczość HUD:"), self.cmb_hud_resolution)

        self.cmb_hud_resolution.currentIndexChanged.connect(lambda _: self._on_export_target_changed())



        self.edit_bitrate = BitrateControl(min_mbps=5, max_mbps=120, default_mbps=40)

        form.addRow(tr("Bitrate:"), self.edit_bitrate)

        self.cmb_cpu_rate_mode.currentIndexChanged.connect(lambda _: self._update_backend_visibility())



        row_out = QHBoxLayout()

        self.edit_output = QLineEdit("output_h265.mp4")

        self.edit_output.setMinimumHeight(28)

        self.edit_output.textEdited.connect(self._on_output_text_edited)

        row_out.addWidget(self.edit_output)

        btn_out = QPushButton(tr("Wybierz"))

        btn_out.setMinimumHeight(28)

        btn_out.clicked.connect(self._select_output)

        row_out.addWidget(btn_out)

        form.addRow(tr("Plik wyjściowy:"), row_out)



        self.chk_original_gpmf = QCheckBox(tr("Dołącz oryginalny GPMF"))

        self.chk_original_gpmf.setChecked(False)

        self.chk_original_gpmf.setToolTip(

            tr("Zachowuje oryginalny strumień telemetrii GPMF z pliku GoPro w wyeksportowanym MP4.")

        )

        form.addRow(self.chk_original_gpmf)



        # HUD Preview podczas renderowania (default ON; odświeżanie 1 Hz)

        self.chk_hud_preview = QCheckBox(tr("Podgląd HUD podczas renderowania"))

        self.chk_hud_preview.setChecked(True)

        self.chk_hud_preview.setToolTip(

            tr("Bez filmu, czarne tło, aktualizacja maksymalnie 1×/s. "

            "Nie ma wpływu na finalny rendering."))

        # Analiza QP po eksporcie (default OFF; zapamiętywana w app_preferences.json).
        # Ustawienie jest kopiowane do opcji zadania w chwili eksportu/dodania do kolejki.
        self.chk_qp_analysis = QCheckBox(tr("Analiza QP po eksporcie"))
        self.chk_qp_analysis.setChecked(self._load_qp_analysis_preference())
        self.chk_qp_analysis.setToolTip(
            tr("Po zakończeniu eksportu, finalizacji MP4 i zamknięciu pliku analizuje\n"
            "rzeczywiste QP zakodowanego HEVC (bez wpływu na FPS eksportu).\n"
            "Dotyczy tylko zadań dodanych po zmianie ustawienia."))
        self.chk_qp_analysis.toggled.connect(self._on_qp_analysis_toggled)

        form.addRow(self.chk_hud_preview)
        form.addRow(self.chk_qp_analysis)



        # Scroll — opcje mieszczą się w 25% nawet przy małym oknie

        scroll = QScrollArea()

        scroll.setWidgetResizable(True)

        scroll.setMinimumHeight(140)

        scroll.setFrameShape(QFrame.Shape.NoFrame)

        scroll.setWidget(group)

        self._settings_scroll = scroll

        right_layout.addWidget(scroll, 1)



        # ── KOLEJKA EKSPORTU ─────────────────────────────────────────────

        right_layout.addWidget(self._build_queue_panel())



        # Non-modal status przygotowania eksportu w tle (P10.61E2)

        self.lbl_export_readiness = QLabel("")

        self.lbl_export_readiness.setWordWrap(True)

        self.lbl_export_readiness.setVisible(False)

        self.lbl_export_readiness.setStyleSheet(

            "QLabel { color: #d9822b; font-size: 11px; padding: 2px 4px; }"

        )

        right_layout.addWidget(self.lbl_export_readiness)



        # Przycisk eksportu pod ustawieniami (prawa strona)

        self.btn_render = QPushButton(tr("EKSPORTUJ"))

        self.btn_render.setMinimumHeight(48)

        self.btn_render.setStyleSheet(

            "QPushButton { background-color: #d44000; color: white; "

            "font-size: 14px; font-weight: bold; border: none; "

            "border-radius: 4px; padding: 8px 24px; }"

            "QPushButton:hover { background-color: #e45010; }"

            "QPushButton:disabled { background-color: #555; }"

        )

        self.btn_render.clicked.connect(self._on_render)

        right_layout.addWidget(self.btn_render)



        self.btn_cancel = QPushButton(tr("Anuluj"))

        self.btn_cancel.setMinimumHeight(32)

        self.btn_cancel.setEnabled(False)

        self.btn_cancel.clicked.connect(self._on_cancel)

        right_layout.addWidget(self.btn_cancel)



        main.addWidget(self.right_panel, 1)



        vbox.addLayout(main, 1)



        # ── Dół: pasek postępu + statystyki ──────────────────────────────

        bottom_widget = QWidget()

        bottom_layout = QVBoxLayout(bottom_widget)

        bottom_layout.setContentsMargins(4, 0, 4, 4)

        bottom_layout.setSpacing(2)



        self.progress = QProgressBar()

        self.progress.setRange(0, 100)

        self.progress.setValue(0)

        self.progress.setVisible(False)

        # Grubszy, czytelny pasek (tylko prezentacja; logika bez zmian)

        self.progress.setMinimumHeight(10)

        self.progress.setStyleSheet(

            "QProgressBar { min-height: 10px; border: 1px solid #999; "

            "border-radius: 5px; background: #eee; text-align: center; }"

            "QProgressBar::chunk { background-color: #2e8b57; "

            "border-radius: 5px; }"

        )

        bottom_layout.addWidget(self.progress)



        # Pozwól zawinąć statystyki przy wąskim oknie, również po eksporcie.

        self.lbl_stats = QLabel(tr("Gotowy"))

        self.lbl_stats.setStyleSheet("QLabel { font-size: 12px; }")  # colour comes from the palette (_apply_theme_colors)

        self.lbl_stats.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        self.lbl_stats.setWordWrap(True)

        self.lbl_stats.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

        self.lbl_stats.setMinimumHeight(self.lbl_stats.fontMetrics().height() * 2)

        bottom_layout.addWidget(self.lbl_stats)

        # Osobny, mniejszy wskaźnik analizy QP po eksporcie (nie jest częścią
        # kodowania: główny pasek pozostaje na 100%).
        self.qp_progress = QProgressBar()
        self.qp_progress.setRange(0, 100)
        self.qp_progress.setValue(0)
        self.qp_progress.setTextVisible(False)
        self.qp_progress.setMaximumHeight(6)
        self.qp_progress.setVisible(False)
        bottom_layout.addWidget(self.qp_progress)
        self.lbl_qp_analysis = QLabel("")
        self.lbl_qp_analysis.setWordWrap(True)
        self.lbl_qp_analysis.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.lbl_qp_analysis.setVisible(False)
        bottom_layout.addWidget(self.lbl_qp_analysis)



        vbox.addWidget(bottom_widget)



    # ═════════════════════════════════════════════════════════════════════

    # KOLEJKA EKSPORTU

    # ═════════════════════════════════════════════════════════════════════



    def _build_queue_panel(self) -> QGroupBox:

        """Zbuduj panel kolejki eksportu z listą jobów."""

        group = QGroupBox(tr("Kolejka eksportu"))

        group.setStyleSheet(

            "QGroupBox { font-size: 12px; font-weight: bold; margin-top: 6px; }"

            "QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }"

        )

        vbox = QVBoxLayout(group)

        vbox.setContentsMargins(6, 14, 6, 6)

        vbox.setSpacing(4)



        # ── Lista jobów ──────────────────────────────────────────────────

        self.queue_list = QListWidget()

        if ENABLE_YOUTUBE_UPLOAD_UI:

            self.queue_list.setMaximumHeight(180)

            self.queue_list.setMinimumHeight(60)

        else:

            self.queue_list.setMaximumHeight(260)

            self.queue_list.setMinimumHeight(80)

        self.queue_list.setAlternatingRowColors(True)

        self.queue_list.setStyleSheet(

            "QListWidget { font-size: 11px; }"

            "QListWidget::item:selected { background: #2a6099; color: white; }"

        )

        self.queue_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)

        self.queue_list.setToolTip(tr("Lista zaplanowanych zadań renderowania"))

        self.queue_list.itemClicked.connect(self._on_queue_item_clicked)

        self.queue_list.itemDoubleClicked.connect(self._on_queue_item_double_clicked)

        self.queue_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        self.queue_list.customContextMenuRequested.connect(self._on_queue_context_menu)

        vbox.addWidget(self.queue_list)

        

        from PySide6.QtGui import QShortcut, QKeySequence

        shortcut_del = QShortcut(QKeySequence("Delete"), self.queue_list)

        shortcut_del.setContext(Qt.ShortcutContext.WidgetShortcut)

        shortcut_del.activated.connect(self._on_queue_remove)



        if ENABLE_YOUTUBE_UPLOAD_UI:

            # ── Opcje YouTube per-job ────────────────────────────────────────

            yt_frame = QFrame()

            yt_frame.setFrameShape(QFrame.Shape.StyledPanel)

            yt_frame.setStyleSheet("QFrame { background: #f5f5f5; border-radius: 4px; }")

            yt_layout = QFormLayout(yt_frame)

            yt_layout.setContentsMargins(6, 4, 6, 4)

            yt_layout.setSpacing(4)



            self.chk_yt_enabled = QCheckBox(tr("Upload YouTube po renderze"))

            self.chk_yt_enabled.setChecked(False)

            self.chk_yt_enabled.setToolTip(

                tr("Wymaga: pip install google-api-python-client google-auth-oauthlib\n"

                "Credentiale: %APPDATA%\\SportCamHUD\\youtube_client_secret.json")

            )

            yt_layout.addRow(self.chk_yt_enabled)



            self.edit_yt_title = QLineEdit()

            self.edit_yt_title.setPlaceholderText(tr("(domyślnie: nazwa pliku)"))

            self.edit_yt_title.setEnabled(False)

            yt_layout.addRow(tr("Tytuł YT:"), self.edit_yt_title)



            self.cmb_yt_privacy = QComboBox()

            self.cmb_yt_privacy.addItem(tr("Prywatny (private)"), "private")

            self.cmb_yt_privacy.addItem(tr("Niewidoczny (unlisted)"), "unlisted")

            self.cmb_yt_privacy.addItem(tr("Publiczny (public)"), "public")

            self.cmb_yt_privacy.setEnabled(False)

            yt_layout.addRow(tr("Prywatność:"), self.cmb_yt_privacy)



            self.edit_yt_desc = QLineEdit()

            self.edit_yt_desc.setPlaceholderText(tr("(opcjonalny opis)"))

            self.edit_yt_desc.setEnabled(False)

            yt_layout.addRow(tr("Opis:"), self.edit_yt_desc)



            def _toggle_yt(state: int) -> None:

                on = self.chk_yt_enabled.isChecked()

                self.edit_yt_title.setEnabled(on)

                self.cmb_yt_privacy.setEnabled(on)

                self.edit_yt_desc.setEnabled(on)



            self.chk_yt_enabled.stateChanged.connect(_toggle_yt)

            vbox.addWidget(yt_frame)

        else:

            self.chk_yt_enabled = None

            self.edit_yt_title = None

            self.cmb_yt_privacy = None

            self.edit_yt_desc = None



        # ── Przyciski kontrolne ──────────────────────────────────────────

        btn_row = QHBoxLayout()

        btn_row.setSpacing(4)



        self.btn_queue_add = QPushButton(tr("+ Dodaj"))

        self.btn_queue_add.setMinimumHeight(26)

        self.btn_queue_add.setToolTip(

            tr("Dodaj bieżące ustawienia eksportu jako nowe zadanie w kolejce.\n"

            "Zadanie jest zamrożonym snapshotem — późniejsze zmiany go nie dotyczą.")

        )

        self.btn_queue_add.clicked.connect(self._on_add_to_queue)

        btn_row.addWidget(self.btn_queue_add)



        self.btn_queue_remove = QPushButton(tr("Usuń"))

        self.btn_queue_remove.setMinimumHeight(26)

        self.btn_queue_remove.setToolTip(tr("Usuń zaznaczony job (nie działa gdy trwa rendering)"))

        self.btn_queue_remove.clicked.connect(self._on_queue_remove)

        btn_row.addWidget(self.btn_queue_remove)



        self.btn_queue_import = QPushButton("Import")

        self.btn_queue_import.setMinimumHeight(26)

        self.btn_queue_import.setToolTip(tr("Importuj kolejkę z pliku *.sc_h_queue.json lub *.telemqueue.json"))

        self.btn_queue_import.clicked.connect(self._on_queue_import)

        btn_row.addWidget(self.btn_queue_import)



        self.btn_queue_export = QPushButton(tr("Eksport"))

        self.btn_queue_export.setMinimumHeight(26)

        self.btn_queue_export.setToolTip(tr("Eksportuj kolejkę do pliku *.sc_h_queue.json"))

        self.btn_queue_export.clicked.connect(self._on_queue_export)

        btn_row.addWidget(self.btn_queue_export)
        btn_row.addStretch()
        vbox.addLayout(btn_row)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)



        self.btn_queue_start = QPushButton("▶ Start")

        self.btn_queue_start.setMinimumHeight(26)

        self.btn_queue_start.setToolTip(tr("Uruchom / wznów przetwarzanie kolejki"))

        self.btn_queue_start.setStyleSheet(

            "QPushButton { background-color: #2e7d32; color: white; font-weight: bold; "

            "border: none; border-radius: 3px; padding: 2px 10px; }"

            "QPushButton:hover { background-color: #388e3c; }"

            "QPushButton:disabled { background-color: #aaa; }"

        )

        self.btn_queue_start.clicked.connect(self._on_queue_start)

        btn_row.addWidget(self.btn_queue_start)



        self.btn_queue_pause = QPushButton(tr("⏸ Pauza"))

        self.btn_queue_pause.setMinimumHeight(26)

        self.btn_queue_pause.setToolTip(tr("Wstrzymaj kolejkę (aktywny render dobiegnie końca)"))

        self.btn_queue_pause.setEnabled(False)

        self.btn_queue_pause.clicked.connect(self._on_queue_pause)

        btn_row.addWidget(self.btn_queue_pause)



        self.btn_queue_stop = QPushButton(tr("⏹ STOP"))

        self.btn_queue_stop.setMinimumHeight(26)

        self.btn_queue_stop.setToolTip(tr("Zatrzymaj kolejkę i natychmiast anuluj bieżący render"))

        self.btn_queue_stop.setStyleSheet(

            "QPushButton { background-color: #c62828; color: white; font-weight: bold; "

            "border: none; border-radius: 3px; padding: 2px 10px; }"

            "QPushButton:hover { background-color: #d32f2f; }"

            "QPushButton:disabled { background-color: #aaa; }"

        )

        self.btn_queue_stop.clicked.connect(self._on_queue_stop)

        btn_row.addWidget(self.btn_queue_stop)
        btn_row.addStretch()
        vbox.addLayout(btn_row)



        # Status kolejki

        self.lbl_queue_status = QLabel(tr("Kolejka: pusta"))

        self.lbl_queue_status.setStyleSheet("QLabel { color: #666; font-size: 11px; }")

        vbox.addWidget(self.lbl_queue_status)



        return group



    def _init_export_queue(self) -> None:

        """Inicjuj ExportQueue (lazy — wywołaj po set_controller)."""

        if self._export_queue is not None:

            return

        try:

            self._export_queue = ExportQueue(signals=self.signals)

            # host_release: the next job is dispatched only after this tab confirmed
            # it is idle (_end_render finished) and the render worker thread exited.
            self._export_queue.set_render_callback(self._queue_render_callback, host_release=True)

            self._export_queue.set_on_job_updated(self._queue_job_updated_from_thread)

            # Podłącz sygnały Qt (queued connection — thread-safe GUI update & dispatch)

            self.signals.sig_queue_job_updated.connect(self._on_queue_job_updated)

            self.signals.sig_queue_dispatch_render.connect(self._dispatch_queue_job_render)

            self.signals.sig_export_readiness_changed.connect(self._on_export_readiness_changed)

            self.signals.sig_queue_started.connect(

                lambda: self._set_queue_btn_state(running=True)

            )

            self.signals.sig_queue_paused.connect(

                lambda: self._set_queue_btn_state(running=False)

            )

            self._refresh_queue_ui()

            print("[ExportQueue] Initialized", flush=True)

        except Exception as exc:

            print(f"[ExportQueue] Init error: {exc}", flush=True)



    def _queue_render_callback(self, job: ExportJob) -> None:

        """Wywołany przez ExportQueue gdy ma uruchomić render jobu (z wątku kolejki)."""

        # Emisja przez sygnał Qt zapewnia bezpieczny, cross-thread dispatch do pętli zdarzeń GUI.
        # The attempt is read here, while the queue holds the slot for it (it cannot change).

        self.signals.sig_queue_dispatch_render.emit((job, job.render_attempt))



    def _dispatch_queue_job_render(self, payload) -> None:

        """GUI-thread: uruchom render dla jobu z kolejki."""

        from pathlib import Path

        from src.gui.export_queue import log_queue_trace, validate_job_snapshot

        if isinstance(payload, tuple):
            job, attempt = payload
        else:
            job, attempt = payload, None

        q = self._export_queue
        if attempt is not None and q is not None and hasattr(q, "is_current_attempt"):
            if not q.is_current_attempt(job.job_id, attempt):
                # Cancelled/finished before this dispatch reached the GUI: never start it.
                log_queue_trace("QUEUE STALE DISPATCH", job_id=job.job_id, output_path=job.output_path,
                                input_videos=job.video_paths, extra=f"attempt={attempt} ignored=True")
                self._queue_host_settle()
                return
        akw = _queue_attempt_kw(attempt)



        # Section 4: Snapshot validation

        is_valid, error_reason = validate_job_snapshot(job, translate=tr)

        print(

            f"[QUEUE SNAPSHOT VALIDATION]\n"

            f"input_videos={job.video_paths}\n"

            f"fit_path={job.fit_path}\n"

            f"gpmf/json paths={[str(Path(p).with_suffix('.json')) for p in job.video_paths]}\n"

            f"layout snapshot keys={list((job.layout or {}).keys())}\n"

            f"output_path={job.output_path}\n"

            f"render_mode={job.options.get('render_mode', 'gpu')}\n"

            f"encoder={job.options.get('encoder', 'amd')}\n"

            f"hardware_decode={job.options.get('amd_decode_mode', 'gpu')}\n"

            f"quality={job.options.get('amd_encoder_quality', 'FAST')}\n"

            f"resolution={job.options.get('resolution', 'source')}\n"

            f"rotation={job.options.get('rotation', 'auto')}\n"

            f"hud_frequency={job.options.get('update_rate', '1')}\n"

            f"hud_resolution={job.options.get('hud_resolution_scale', 'Auto')}\n"

            f"bitrate={job.options.get('bitrate', '40M')}\n"

            f"preview={job.options.get('_gui_hud_preview_checkbox', False)}",

            flush=True,

        )



        if not is_valid:

            log_queue_trace(

                "QUEUE SNAPSHOT RESOLVE",

                job_id=job.job_id,

                output_path=job.output_path,

                input_videos=job.video_paths,

                extra=f"VALIDATION_FAILED: {error_reason}",

            )

            if self._export_queue:

                self._export_queue.notify_render_done(

                    job.job_id, success=False, error_message=error_reason, **akw

                )

            return



        log_queue_trace(

            "QUEUE SNAPSHOT RESOLVE",

            job_id=job.job_id,

            output_path=job.output_path,

            input_videos=job.video_paths,

            extra="VALIDATION_PASS",

        )



        import copy

        options = copy.deepcopy(job.options)

        # Logging is a current app preference, including for previously queued jobs.
        options.pop("export_logging_enabled", None)
        options.pop("amd_export_logging_enabled", None)

        options["output"] = job.output_path

        options["video_paths"] = list(job.video_paths)

        options["fit_path"] = job.fit_path

        options["gpx_path"] = job.gpx_path

        options["layout"] = copy.deepcopy(job.layout)

        if attempt is not None:
            options["_queue_attempt"] = attempt



        # The loaded project must be the one built from THIS job's sources. After an app restart (or

        # when another film is loaded) it is rebuilt through the normal load path from the job's own

        # MP4/FIT/GPX + layout; the render then waits for the readiness event.

        if self._queue_job_needs_project_load(job):

            self._begin_queue_project_load(job, options)

            return

        self._restore_job_snapshot_onto_controller(job)
        self._show_job_settings_in_gui(job)

        # Phase 17: Backend availability check before starting queue job

        from src.ffmpeg.backend_capabilities import query_backend_capabilities, validate_backend_available

        job_enc = str(job.options.get("encoder", "auto")).strip().lower()

        if job_enc != "auto":

            caps = query_backend_capabilities()

            is_avail, reason = validate_backend_available(job_enc, caps)

            if not is_avail:

                error_msg = f"UNSUPPORTED_BACKEND_QUEUE_START=BLOCKED: Backend '{job_enc}' is not available on this machine ({reason}). QUEUE_CROSS_VENDOR_SILENT_FALLBACK=NO."

                print(f"[QUEUE DISPATCH BLOCKED] {error_msg}", flush=True)

                self._restore_gui_after_queue_job()

                if self._export_queue:

                    self._export_queue.notify_render_done(

                        job.job_id, success=False, error_message=error_msg, **akw

                    )

                return



        # Prepare-on-load contract: the encoder starts only on READY data.

        # A job that is still being prepared waits (no encoder, no failure);

        # it resumes on the readiness event, not on a timer.

        ctrl = self._controller

        state, reason = (ctrl.export_readiness_state() if ctrl is not None and hasattr(ctrl, "export_readiness_state")

                         else ("ready", ""))

        if state == "failed":

            log_queue_trace("QUEUE READY FAILED", job_id=job.job_id, output_path=job.output_path,

                            input_videos=job.video_paths, extra=reason)

            self._restore_gui_after_queue_job()

            if self._export_queue:

                self._export_queue.notify_render_done(job.job_id, success=False, error_message=reason, **akw)

            return

        if state == "preparing":

            self._queue_wait = {"job": job, "options": options, "attempt": attempt}

            log_queue_trace("QUEUE WAIT READY", job_id=job.job_id, output_path=job.output_path,

                            input_videos=job.video_paths, extra=reason)

            if self._export_queue:

                self._export_queue.notify_render_waiting(job.job_id, reason)

            print(f"[QUEUE PREPARING] job={job.job_id} {reason}", flush=True)

            return

        self._launch_queue_job(job, options)



    def _queue_job_needs_project_load(self, job: ExportJob) -> bool:

        ctrl = self._controller

        if ctrl is None or not hasattr(ctrl, "_on_files_selected"):

            return False

        from src.project_preparation import source_key

        if getattr(ctrl, "_project_loading", False) or not getattr(ctrl, "project_ready", False):

            return True

        return not self._loaded_sources_match_job(job)



    def _loaded_sources_match_job(self, job: ExportJob) -> bool:

        """Loaded project == this job's sources. A job without FIT/GPX accepts whatever the load auto-attached."""

        from src.project_preparation import source_key

        loaded = getattr(self._controller, "_loaded_source_key", None)

        if loaded is None:

            return False

        want = source_key(job.video_paths, job.fit_path, job.gpx_path)

        return (loaded[0] == want[0] and (not job.fit_path or loaded[1] == want[1])

                and (not job.gpx_path or loaded[2] == want[2]))



    def _begin_queue_project_load(self, job: ExportJob, options: dict) -> bool:

        """Load the job's own sources into the controller (async); resume on the readiness event."""

        import copy

        from src.gui.export_queue import log_queue_trace

        ctrl = self._controller

        try:

            if job.layout:

                ctrl.layout = copy.deepcopy(job.layout)

            if job.fit_path:

                ctrl.fit_path = Path(job.fit_path)

            if job.gpx_path:

                ctrl.gpx_path = Path(job.gpx_path)

            self._queue_wait = {"job": job, "options": options, "load": True,
                                "attempt": options.get("_queue_attempt")}

            if self._export_queue:

                self._export_queue.notify_render_waiting(job.job_id, tr("Wczytywanie źródeł zadania (MP4/FIT/GPX)"))

            log_queue_trace("QUEUE PROJECT LOAD", job_id=job.job_id, output_path=job.output_path,

                            input_videos=job.video_paths, extra=f"fit={job.fit_path} gpx={job.gpx_path}")

            print(f"[QUEUE PROJECT LOAD] job={job.job_id} videos={job.video_paths} fit={job.fit_path}", flush=True)

            try:
                ctrl._on_files_selected(list(job.video_paths), job.gpx_path or "", job.fit_path or "", auto_switch_tab=False)
            except TypeError:
                ctrl._load_auto_switch_tab = False
                ctrl._on_files_selected(list(job.video_paths), job.gpx_path or "", job.fit_path or "")

            return True

        except Exception as exc:

            msg = tr('Nie udało się wczytać źródeł zadania: {0}', f'{exc}')

            print(f"[QUEUE PROJECT LOAD] FAILED {msg}", flush=True)

            self._queue_wait = None

            if self._export_queue:

                self._export_queue.notify_render_done(job.job_id, success=False, error_message=msg,
                                                      **_queue_attempt_kw(options.get("_queue_attempt")))

            return False



    _JOB_GUI_CONTROLS = (

        # (widget attr, job option key)

        ("cmb_encoder", "encoder"), ("cmb_nvidia_backend", "nvidia_backend"), ("cmb_nvidia_codec", "nvidia_codec"),

        ("cmb_nvidia_quality", "nvidia_quality"), ("cmb_amd_codec", "amd_codec"), ("cmb_amd_quality", "amd_encoder_quality"),

        ("cmb_cpu_profile", "cpu_profile"), ("cmb_encoder_profile", "encoder_profile"),

        ("cmb_generic_profile", "encoder_profile"),

        ("cmb_generic_adapter", "generic_adapter"),

    )



    def _show_job_settings_in_gui(self, job: ExportJob) -> None:

        """While a queue job renders, the encoder controls show the settings it ACTUALLY uses.

        Display only: the job snapshot is never modified; the user's own selection returns afterwards."""

        if getattr(self, "_gui_before_queue_job", None) is None:

            saved = {}

            for attr, _key in self._JOB_GUI_CONTROLS:

                w = getattr(self, attr, None)

                if w is not None:

                    saved[attr] = w.currentIndex()

            self._gui_before_queue_job = saved

        for attr, key in self._JOB_GUI_CONTROLS:

            w, val = getattr(self, attr, None), job.options.get(key)

            if w is None or val in (None, ""):

                continue

            idx = w.findData(val)

            if idx < 0:

                idx = w.findText(str(val))

            if idx < 0 and attr == "cmb_generic_adapter":

                idx = self._find_generic_adapter_combo_index(str(val))

            if idx >= 0 and idx != w.currentIndex():

                w.setCurrentIndex(idx)

        print(f"[QUEUE GUI] showing job settings: encoder={job.options.get('encoder')} "

              f"backend={job.options.get('nvidia_backend')} quality={job.options.get('nvidia_quality')}", flush=True)



    def _release_job_cuts_if_idle(self) -> None:
        """Give the controller the editor's own cuts back once no queue job owns it."""
        ctrl = self._controller
        if ctrl is None or not hasattr(ctrl, "end_job_cut_regions"):
            return
        if (getattr(self, "_rendering", False) or getattr(self, "_queue_wait", None)
                or getattr(self, "_active_queue_job_id", None)):
            return
        ctrl.end_job_cut_regions()

    def _restore_gui_after_queue_job(self) -> None:

        self._release_job_cuts_if_idle()

        saved = getattr(self, "_gui_before_queue_job", None)

        self._gui_before_queue_job = None

        if not saved:

            return

        for attr, idx in saved.items():

            w = getattr(self, attr, None)

            if w is not None and 0 <= idx < w.count() and idx != w.currentIndex():

                w.setCurrentIndex(idx)



    def _launch_queue_job(self, job: ExportJob, options: dict) -> None:

        """Start the render of a queue job whose data is READY (single entrypoint)."""

        # P10.57D: the rejected-start branch below used log_queue_trace without this import;
        # the NameError skipped notify_render_done and left the job "preparing" forever.
        from src.gui.export_queue import log_queue_trace

        self._show_job_settings_in_gui(job)

        success = self._start_render(options, job=job)

        if not success:

            self._restore_gui_after_queue_job()

            rejection = getattr(self, "_render_start_rejection", "") or "Render start rejected (busy)"

            log_queue_trace(

                "QUEUE DISPATCH FAILED",

                job_id=job.job_id,

                output_path=job.output_path,

                input_videos=job.video_paths,

                extra=rejection,

            )

            if self._export_queue:

                self._export_queue.notify_render_done(

                    job.job_id, success=False, error_message=rejection,
                    **_queue_attempt_kw(options.get("_queue_attempt"))

                )



    def _update_export_readiness_ui(self) -> None:

        """Non-modal indicator of background export readiness on the Export button (P10.61E2)."""

        btn = getattr(self, "btn_render", None)

        lbl = getattr(self, "lbl_export_readiness", None)

        if btn is None:

            return

        if getattr(self, "_rendering", False) or getattr(self, "_cancelling", False):

            if lbl is not None:

                lbl.setVisible(False)

            return

        ctrl = getattr(self, "_controller", None)

        if ctrl is None or not getattr(ctrl, "project_ready", False):

            btn.setText(tr("EKSPORTUJ"))

            btn.setToolTip("")

            if lbl is not None:

                lbl.setText("")

                lbl.setVisible(False)

            return

        state, reason = (
            ctrl.export_readiness_state()
            if hasattr(ctrl, "export_readiness_state")
            else ("ready", "")
        )

        if state == "preparing":

            btn.setText(tr("EKSPORTUJ (przygotowywanie...)"))

            detail = tr_text(str(reason or ""))

            btn.setToolTip(
                tr("Trwa przygotowywanie danych eksportu w tle: {0}. Możesz nadal edytować projekt.", detail)
                if detail else tr("Trwa przygotowywanie danych eksportu w tle. Możesz nadal edytować projekt.")
            )

            if lbl is not None:

                lbl.setStyleSheet("QLabel { color: #d9822b; font-size: 11px; padding: 2px 4px; }")

                lbl.setText(
                    tr("Przygotowywanie eksportu w tle: {0}", detail)
                    if detail else tr("Przygotowywanie eksportu w tle...")
                )

                lbl.setVisible(True)

        elif state == "failed":

            btn.setText(tr("EKSPORTUJ (błąd danych)"))

            detail = tr_text(str(reason or ""))

            btn.setToolTip(tr("Projekt nie jest gotowy do eksportu: {0}", detail))

            if lbl is not None:

                lbl.setStyleSheet("QLabel { color: #e05252; font-size: 11px; padding: 2px 4px; }")

                lbl.setText(tr("Eksport zablokowany: {0}", detail))

                lbl.setVisible(True)

        else:

            btn.setText(tr("EKSPORTUJ"))

            btn.setToolTip(tr("Dane projektu są gotowe do eksportu."))

            if lbl is not None:

                lbl.setText("")

                lbl.setVisible(False)



    def _on_export_readiness_changed(self) -> None:

        """A preparation finished: update Export button status and start waiting queue job if READY."""

        try:

            self._update_export_readiness_ui()

        except Exception:

            pass

        from src.gui.export_queue import log_queue_trace

        wait = getattr(self, "_queue_wait", None)

        if not wait or self._export_queue is None:

            return

        job, options = wait["job"], wait["options"]

        akw = _queue_attempt_kw(wait.get("attempt"))

        if self._export_queue.job_render_status(job.job_id) != "waiting_ready":

            # Cancelled or finished while waiting: the stale waiter is dropped.

            self._queue_wait = None
            self._restore_gui_after_queue_job()

            return

        ctrl = self._controller

        if wait.get("load"):

            if ctrl is None:

                self._queue_wait = None
                self._restore_gui_after_queue_job()

                self._export_queue.notify_render_done(job.job_id, success=False, error_message="brak kontrolera", **akw)

                return

            if getattr(ctrl, "_project_loading", False):

                return

            if not getattr(ctrl, "project_ready", False) or not self._loaded_sources_match_job(job):

                self._queue_wait = None
                self._restore_gui_after_queue_job()

                msg = (tr('Nie udało się wczytać źródeł zadania (MP4/FIT/GPX); szczegóły w logu (wideo: {0}; FIT: {1})', f"{', '.join(job.video_paths)}", f"{job.fit_path or '-'}"))

                log_queue_trace("QUEUE PROJECT LOAD FAILED", job_id=job.job_id, output_path=job.output_path,

                                input_videos=job.video_paths, extra=msg)

                self._export_queue.notify_render_done(job.job_id, success=False, error_message=msg, **akw)

                return

            wait.pop("load")

            self._restore_job_snapshot_onto_controller(job)  # layout, cuts, sync (sources already loaded)
            self._show_job_settings_in_gui(job)

        state, reason = ctrl.export_readiness_state() if ctrl is not None else ("failed", "brak kontrolera")

        print(f"[QUEUE READY CHECK] job={job.job_id} state={state} reason={reason}", flush=True)

        if state == "preparing":

            return

        self._queue_wait = None

        if state == "failed":

            log_queue_trace("QUEUE READY FAILED", job_id=job.job_id, output_path=job.output_path,

                            input_videos=job.video_paths, extra=reason)

            self._restore_gui_after_queue_job()

            self._export_queue.notify_render_done(job.job_id, success=False, error_message=reason, **akw)

            return

        self._export_queue.notify_render_resumed(job.job_id)

        log_queue_trace("QUEUE READY START", job_id=job.job_id, output_path=job.output_path,

                        input_videos=job.video_paths, extra="data READY")

        self._launch_queue_job(job, options)



    def _restore_controller_global_preferences(self) -> None:

        """Po zadaniu z kolejki: layout kontrolera jest kopią snapshotu zadania —

        nałóż z powrotem globalne „Pomiń pauzy” i odśwież podgląd.

        Snapshot zadania (job.layout) nie jest modyfikowany."""

        ctrl = self._controller

        if ctrl is None or not hasattr(ctrl, "_apply_global_chart_preferences"):

            return

        try:

            layout = getattr(ctrl, "layout", None)

            before = layout.get("charts_skip_pauses") if isinstance(layout, dict) else None

            ctrl._apply_global_chart_preferences()

            after = layout.get("charts_skip_pauses") if isinstance(layout, dict) else None

            if before != after:

                print(f"[RenderTab] Render end: charts_skip_pauses {before} -> {after} (global)", flush=True)

                ctrl._chart_data_cache = None

                if hasattr(ctrl, "_render_preview"):

                    QTimer.singleShot(0, ctrl._render_preview)

        except Exception as exc:

            print(f"[RenderTab] Restore global preferences failed: {exc}", flush=True)



    def _restore_job_snapshot_onto_controller(self, job: ExportJob) -> None:

        """Przywróć stan layoutu i wideo na kontrolerze z zamrożonego snapshotu."""

        ctrl = self._controller

        if ctrl is None:

            return

        # Identity of the sources (path, size, mtime) decides what is reloaded.

        # The same material keeps its telemetry and prepared data (idempotent restore).

        from src.project_preparation import source_key, restore_reload_plan

        job_key = source_key(job.video_paths, job.fit_path, job.gpx_path)

        loaded_key = getattr(ctrl, "_loaded_source_key", None)

        plan = restore_reload_plan(loaded_key, job_key, getattr(ctrl, "video_path", None))

        paths_changed, fit_changed, gpx_changed = plan["paths_changed"], plan["fit_changed"], plan["gpx_changed"]

        if paths_changed:

            ctrl.video_paths = [Path(p) for p in job.video_paths]

            ctrl.video_path = ctrl.video_paths[0] if ctrl.video_paths else None

            if hasattr(ctrl, "telemetry") and ctrl.telemetry is not None:

                ctrl.telemetry.start_dt_utc = None

                ctrl.telemetry._coverage_start = None

                if hasattr(ctrl.telemetry, "records"):

                    ctrl.telemetry.records = []

        if job.layout:

            import copy

            ctrl.layout = copy.deepcopy(job.layout)

        if job.fit_path:

            ctrl.fit_path = Path(job.fit_path)

        if job.gpx_path:

            ctrl.gpx_path = Path(job.gpx_path)

        from src.export_ranges import restore_from_options

        # The job renders with ITS frozen cuts; the editor's own cuts are kept
        # aside and return to the controller when the job releases it.
        if hasattr(ctrl, "begin_job_cut_regions"):
            ctrl.begin_job_cut_regions(restore_from_options(job.options))
        else:
            ctrl._cut_regions = restore_from_options(job.options)



        # Check if telemetry is loaded on controller

        has_telem = False

        if hasattr(ctrl, "telemetry") and ctrl.telemetry is not None:

            if getattr(ctrl.telemetry, "speed_samples", None) or getattr(ctrl.telemetry, "gps_track", None):

                has_telem = True



        if paths_changed or not has_telem:

            if hasattr(ctrl, "_load_or_generate_telemetry"):

                try:

                    ctrl._load_or_generate_telemetry()

                except Exception as exc:

                    print(f"[RenderTab] Telemetry load for job failed: {exc}", flush=True)



            if paths_changed:

                try:

                    from src.multifile import build_timeline_from_paths

                    from src.video_helpers import find_executable

                    from src.runtime_paths import get_ffmpeg_exe, get_ffprobe_exe

                    extra_ffmpeg = [str(get_ffmpeg_exe())]

                    extra_ffprobe = [str(get_ffprobe_exe())]

                    if hasattr(ctrl, "base_dir"):

                        extra_ffmpeg.append(str(ctrl.base_dir / "ffmpeg.exe"))

                        extra_ffprobe.append(str(ctrl.base_dir / "ffprobe.exe"))

                    extra_ffmpeg.append("ffmpeg.exe")

                    extra_ffprobe.append("ffprobe.exe")

                    ffmpeg_exe = find_executable("ffmpeg", extra_ffmpeg)

                    ffprobe_exe = find_executable("ffprobe", extra_ffprobe)

                    timeline = build_timeline_from_paths(

                        ctrl.video_paths,

                        ffmpeg_exe=ffmpeg_exe,

                        ffprobe_exe=ffprobe_exe,

                        base_dt=getattr(ctrl.telemetry, "start_dt_utc", None) if hasattr(ctrl, "telemetry") else None,

                        default_fps=getattr(ctrl, "fps", 30.0),

                    )

                    ctrl.video_timeline = timeline

                    ctrl.video_clips = list(timeline.clips)

                    ctrl.video_duration_s = timeline.project_duration_s

                    if timeline.clips and timeline.clips[0].absolute_start_dt is not None:

                        proj_start = timeline.clips[0].absolute_start_dt

                        if hasattr(ctrl, "telemetry") and ctrl.telemetry is not None:

                            ctrl.telemetry.start_dt_utc = proj_start

                            ctrl.telemetry._coverage_start = proj_start

                    from src.gui.export_queue import log_queue_trace

                    log_queue_trace(

                        "QUEUE TIMELINE REBUILT",

                        job_id=job.job_id,

                        output_path=job.output_path,

                        input_videos=job.video_paths,

                        extra=f"timeline_duration={timeline.project_duration_s}s",

                    )

                except Exception as e:

                    print(f"[RenderTab] Failed to rebuild timeline: {e}", flush=True)

        if job.fit_path and hasattr(ctrl, "telemetry") and ctrl.telemetry is not None:

            try:

                has_fit_track = bool(getattr(ctrl.telemetry, "fit_gps_track", None))

                if fit_changed or paths_changed or not has_fit_track:

                    ctrl.telemetry.load_fit(

                        ctrl.video_path, getattr(ctrl.telemetry, "start_dt_utc", None),

                        manual_path=Path(job.fit_path),

                    )

            except Exception as exc:

                print(f"[RenderTab] FIT load for job failed: {exc}", flush=True)

        if hasattr(ctrl, "_ensure_map_context"):

            try:

                ctrl._ensure_map_context()

            except Exception:

                pass

        # Section 5 & 6: Map prefetch handling on queue restore

        # By default (SC_H_QUEUE_RESTORE_PREFETCH=0), do not trigger background prefetch

        # when restoring a job snapshot right before immediate render dispatch.

        from src.sc_h_env import sc_h_env

        should_prefetch = (sc_h_env("QUEUE_RESTORE_PREFETCH", "0") or "0").strip().lower() in ("1", "true", "yes")

        prefetch_started = "NO"

        if should_prefetch and hasattr(ctrl, "_trigger_map_background_prefetch"):

            try:

                ctrl._trigger_map_background_prefetch(reason="queue_job_restore")

                prefetch_started = "YES"

            except Exception:

                pass

        print(f"[QUEUE PREFETCH DIAG] QUEUE_MAP_PREFETCH_STARTED={prefetch_started}", flush=True)



        if job.gpx_path and gpx_changed and hasattr(ctrl, "telemetry") and ctrl.telemetry is not None:

            try:

                ctrl.telemetry.load_gpx(

                    ctrl.video_path, getattr(ctrl.telemetry, "start_dt_utc", None),

                    manual_path=Path(job.gpx_path),

                )

            except Exception as exc:

                print(f"[RenderTab] GPX load for job failed: {exc}", flush=True)

        # The job snapshot carries the telemetry sync chosen when it was queued.

        # Idempotent: an identical sync changes no value and invalidates nothing.

        if hasattr(ctrl, "apply_layout_telemetry_sync"):

            try:

                ctrl.apply_layout_telemetry_sync(ctrl.layout)

            except Exception as exc:

                print(f"[RenderTab] Telemetry sync for job failed: {exc}", flush=True)

        ctrl._loaded_source_key = job_key

        print(f"[QUEUE RESTORE] sources_reloaded={paths_changed or fit_changed or gpx_changed} "

              f"job={job.job_id}", flush=True)



    def _apply_native_resolution_route(self, options: dict, job=None) -> str:
        """NVIDIA Native D3D11 is a fixed 3840x2160 pipeline: any other source/export size runs on Generic D3D11
        (D3D11VA decode + NVENC encode on the same GPU). Never silent, never CPU, 4K->4K Native unchanged."""
        try:
            from src.ffmpeg import resolution_route as rr
            selected = str(options.get("encoder", "")).strip().lower()
            resolved = selected
            if selected == "auto":
                from src.ffmpeg.backend_capabilities import resolve_auto_backend
                resolved = resolve_auto_backend().lower()
            if resolved not in ("nv", "nvidia", "intel"):
                return
            ctrl = getattr(self, "_controller", None)
            paths = [str(p) for p in (options.get("video_paths") or [])]
            if not paths and ctrl is not None:
                paths = [str(p) for p in (getattr(ctrl, "video_paths", None) or [])] or ([str(ctrl.video_path)] if getattr(ctrl, "video_path", None) else [])
            ffprobe = getattr(ctrl, "ffprobe_path", None) or "ffprobe"
            sizes = [rr.visible_size(ffprobe, p) for p in paths]
            if not sizes or any(s is None for s in sizes):
                return ""                                       # unknown size: keep the user's backend, the exporter validates
            clips = None
            cuts = options.get("cut_regions")
            if not cuts and ctrl is not None:
                cuts = list(getattr(ctrl, "_cut_regions", ()) or ())
            if not cuts and job is not None:
                cuts = (getattr(job, "layout", None) or {}).get("cut_regions")
            cut_regions = list(cuts or ())
            if resolved == "intel" and paths and all(os.path.exists(p) for p in paths):
                try:
                    from src.ffmpeg.intel_color import probe_intel_clips
                    ffmpeg_exe = getattr(ctrl, "ffmpeg_path", None) or ffprobe
                    clips = probe_intel_clips(paths, ffmpeg_exe)
                except Exception:
                    clips = None
            decision = rr.decide(
                resolved,
                str(options.get("nvidia_backend") or "native_d3d11"),
                sizes,
                str(options.get("resolution") or "source"),
                codec=str(options.get("intel_codec") or ""),
                clips=clips,
                cut_regions=cut_regions,
            )
            if decision.error:
                print(f"[RESOLUTION ROUTE] refused before export: {decision.reason}", flush=True)
                return decision.error
            if not decision.changed:
                return ""
            options["encoder"] = decision.encoder
            if resolved == "intel" and decision.encoder == "generic" and not options.get("generic_adapter"):
                options["generic_adapter"] = "intel"
            options["_resolution_route_notice"] = decision.notice
            vendor = "Intel QSV" if resolved == "intel" else "NVIDIA"
            print(f"[RESOLUTION ROUTE] requested={selected} -> actual={decision.encoder} ({decision.reason}); hardware decode/encode stays on {vendor}", flush=True)
            if hasattr(self, "lbl_stats"):
                self.lbl_stats.setText(decision.notice)
            if job is None:
                self._show_nonmodal_notice(tr("Backend eksportu"), decision.notice)
        except Exception as exc:                                 # routing must never block an export that would have worked
            print(f"[RESOLUTION ROUTE] skipped: {exc}", flush=True)
        return ""

    def _start_render(self, options: dict, job: ExportJob | None = None) -> bool:

        """CANONICAL RENDER ENTRYPOINT — wspólna ścieżka uruchamiania dla kolejki i EKSPORTUJ."""

        from src.gui.export_queue import log_queue_trace

        self._render_start_rejection = ""

        if options.get("encoder") == "intel":

            try:

                from src.ffmpeg.intel_native_exporter import validate_intel_codec

                validate_intel_codec(options.get("intel_codec", ""))

            except ValueError as exc:

                self._render_start_rejection = str(exc)

                from src.gui.qt.signals import get_signals

                get_signals().sig_error.emit(str(exc))

                return False

        if self._rendering or self._cancelling:

            print(

                f"[RenderTab] _start_render: busy "

                f"rendering={self._rendering} cancelling={self._cancelling}",

                flush=True,

            )

            return False



        if not self.chk_hud_preview.isChecked() and self._preview_had_lifecycle:

            self._log_preview_resource_snapshot("E_before_next_render_preview_off")

            self._preview_had_lifecycle = False





        route_error = self._apply_native_resolution_route(options, job)
        if route_error:
            self._render_start_rejection = route_error
            from src.gui.qt.signals import get_signals
            get_signals().sig_error.emit(route_error)
            return False

        from src.render_progress import next_render_generation_id

        self._render_generation_id = next_render_generation_id()

        options["_render_generation_id"] = self._render_generation_id

        self._last_export_fps = None

        self._last_power_snapshot = None

        self._last_cpu_power_snapshot = None

        self._cpu_power_monitor = None

        for key in ("_power_monitor", "_cpu_power_monitor", "_adlx_power_monitor", "_final_power_snapshot", "_final_cpu_power_snapshot"):

            options.pop(key, None)



        if job is not None:

            self._active_queue_job_id = job.job_id

            self._current_render_queue_job_id = job.job_id

            self._active_queue_attempt = options.get("_queue_attempt")

            options["_queue_job_id"] = job.job_id

            options["_export_queue"] = self._export_queue

            options["output"] = job.output_path

            from src.gui.export_queue import ExportQueue

            ExportQueue.reset_queue_diagnostic_counters()

        else:

            self._active_queue_job_id = None

            self._current_render_queue_job_id = None

            self._active_queue_attempt = None

            self._ensure_range_applied()

        # Analiza QP: dla eksportu bezpośredniego snapshot z opcji tego eksportu;
        # zadania kolejki niosą własny snapshot (ExportJob.qp_analysis_enabled).
        self._direct_qp_requested = job is None and options.get("qp_analysis_after_export") is True
        self._reset_qp_widgets()



        self._rendering = True

        self._cancelling = False

        self._render_state_enabled = True

        self._render_start = time.monotonic()

        self._active_export_hw_label = ""

        self._render_total = 0

        self._hud_ts = None

        self._hud_chart_data = None

        self._hud_prepare_cache = None

        self._stop_export_preview("queue_render" if job else "new_render")

        self._start_export_preview_generation()

        self._export_preview_logged = False

        self._preview_encoder_text = options.get("encoder", self.cmb_encoder.currentText())

        self._preview_hud_option = options.get("hud_resolution_scale", self.cmb_hud_resolution.currentText())

        self.btn_render.setEnabled(False)

        self.btn_cancel.setEnabled(True)

        self.progress.setVisible(True)

        self.progress.setRange(0, 100)

        self.progress.setValue(0)

        self._is_indeterminate = False

        self._render_target = 0.0

        self._render_display = 0.0

        self._render_timer.start()

        prep_msg = tr("Przygotowanie renderingu (kolejka)...") if job else tr("Przygotowanie renderingu...")

        self._set_stats(0, 0, 0.0, 0.0, prep_msg, item_label="Prep")

        self.signals.sig_render_state.emit(

            RenderProgressState(

                generation_id=self._render_generation_id,

                state="preparing",

                prep_label=prep_msg,

                elapsed_s=0.0,

            )

        )



        hud_on = bool(options.get("_gui_hud_preview_checkbox", self.chk_hud_preview.isChecked()))

        selected_encoder = str(options.get("encoder", "")).strip().lower()

        resolved_encoder = selected_encoder

        if selected_encoder == "auto":

            try:

                from src.ffmpeg.backend_capabilities import resolve_auto_backend

                resolved_encoder = resolve_auto_backend().lower()

            except Exception:

                try:

                    from src.ffmpeg import detect_best_encoder

                    resolved_encoder = detect_best_encoder().lower()

                except Exception:

                    pass

        if str(options.get("render_mode", "")).strip().lower() == "cpu":

            resolved_encoder = "cpu"

        resolved_amd = resolved_encoder == "amd"

        is_nv_selected = resolved_encoder in ("nv", "nvidia")

        is_nv_native = bool(

            is_nv_selected

            and options.get("nvidia_backend") in ("native_d3d11", "NVIDIA Native D3D11")

        )

        is_nv_cuda = bool(is_nv_selected and not is_nv_native)

        is_intel = resolved_encoder in ("intel", "qsv")

        is_cpu = resolved_encoder == "cpu"

        is_generic = resolved_encoder == "generic"

        self.hud_preview_label.setPreviewFitEnabled(is_intel or is_nv_selected or resolved_amd or is_cpu or is_generic)

        from src.sc_h_env import sc_h_env

        amd_use_standard_preview = bool(sc_h_env("AMD_USE_NATIVE_PREVIEW") == "1")

        self._export_preview_hevc = bool(hud_on and resolved_amd and not amd_use_standard_preview)

        self._export_preview_gpu_tap = bool(hud_on and ((resolved_amd and not amd_use_standard_preview) or is_nv_selected or is_intel or is_cpu or is_generic))

        self._export_preview_lightweight = False

        self._export_preview_native = False

        if self._export_preview_hevc:

            preview_width = max(2, int(os.environ.get("AMD_EXPORT_PREVIEW_WIDTH", "960")))

            preview_height = max(2, int(round(preview_width * 9 / 16)))

            self._amd_export_preview_session = AMDGPUNativeFrameTapPreview(

                width=preview_width,

                height=preview_height,

                target_fps=float(os.environ.get("AMD_EXPORT_PREVIEW_FPS", "2")),

                on_frame=self._on_amd_gpu_preview_frame,

                on_error=self._on_amd_gpu_preview_error,

            )

            self._amd_export_preview_session.start()

            self._preview_decoder = "native D3D11 GPU frame tap"

            self._preview_hardware_decode = "D3D11 VideoProcessor + async staging"

            self._preview_device = "AMD native D3D11"

        elif hud_on and is_nv_native:

            self._preview_decoder = "native D3D11 GPU frame tap"

            self._preview_hardware_decode = "D3D11 VideoProcessor + async staging"

            self._preview_device = "NVIDIA native D3D11"

            self._nv_preview_counters = {"polled": 0, "emitted": 0, "received": 0, "displayed": 0}

            options["hud_preview"] = True

            options["_nvidia_preview_counters"] = self._nv_preview_counters

            options["_nvidia_preview_tap"] = lambda buf, w, h, s, f, pts: self._on_amd_gpu_preview_frame(buf, w, h)

            self._update_preview_width()

        elif hud_on and is_nv_cuda:

            from src.ffmpeg.nvidia_cuda_preview import NvidiaCUDAPreviewServer

            self._preview_decoder = "CUDA GPU compositor frame tap"

            self._preview_hardware_decode = "scale_cuda + hwdownload"

            self._preview_device = "NVIDIA CUDA"

            preview_w = 960

            preview_h = 540

            preview_fps = 2.0

            out_rotation = 0

            try:

                rot_str = str(options.get("rotation", "0")).strip().lower()

                if rot_str not in ("auto", ""):

                    out_rotation = int(rot_str)

            except Exception:

                out_rotation = 0

            self._nvidia_cuda_preview_session = NvidiaCUDAPreviewServer(

                on_frame=self._on_amd_gpu_preview_frame,

                width=preview_w,

                height=preview_h,

                target_fps=preview_fps,

                rotation=out_rotation,

                enabled=hud_on,

            )

            options["_nvidia_cuda_preview_session"] = self._nvidia_cuda_preview_session

            self._update_preview_width()

        elif is_intel:

            from src.ffmpeg.intel_preview import IntelPreviewChannel

            self._preview_decoder = "native D3D11 GPU frame tap"

            self._preview_hardware_decode = "D3D11 VideoProcessor + async staging"

            self._preview_device = "Intel native D3D11"

            generation = self._preview_generation_id

            channel = IntelPreviewChannel(

                lambda raw, w, h, ticket: self.signals.sig_export_preview_ready.emit(

                    (generation, "intel_tap", raw, w, h, (channel, ticket))

                ), enabled=hud_on,

            )

            self._intel_preview_channel = channel

            options["_intel_preview_tap"] = channel

            self._update_preview_width()

        elif is_generic:

            # Default: post-composite GPU tap inside sc_h_d3d11_generic.dll (no extra decode).

            # SC_H_GENERIC_PREVIEW_MODE=ffmpeg keeps the old HEVC re-decode branch for A/B diagnostics only.

            from src.sc_h_env import sc_h_env

            _generic_legacy_preview = (sc_h_env("GENERIC_PREVIEW_MODE", "") or "").strip().lower() == "ffmpeg"

            if _generic_legacy_preview:

                from src.ffmpeg.nvidia_cuda_preview import NvidiaCUDAPreviewServer as _GenericPreviewCls

                self._preview_decoder = "FFmpeg HEVC mux-output decode (legacy diagnostic)"

                self._preview_hardware_decode = "off (preview decode and scale on CPU)"

                self._preview_device = "CPU"

            else:

                from src.ffmpeg.generic_preview import GenericNativePreviewTap as _GenericPreviewCls

                self._preview_decoder = "D3D11 post-composite GPU tap"

                self._preview_hardware_decode = "none needed (GPU box downscale + async staging, no extra decode)"

                self._preview_device = "Generic D3D11 GPU"

            preview_w = 960

            preview_h = 540

            preview_fps = 2.0

            out_rotation = 0

            try:

                rot_str = str(options.get("rotation", "0")).strip().lower()

                if rot_str not in ("auto", ""):

                    out_rotation = int(rot_str)

            except Exception:

                out_rotation = 0

            self._generic_preview_session = _GenericPreviewCls(

                on_frame=self._on_amd_gpu_preview_frame,

                width=preview_w,

                height=preview_h,

                target_fps=preview_fps,

                rotation=out_rotation,

                enabled=hud_on,

            )

            options["_generic_preview_session"] = self._generic_preview_session

            self._cpu_preview_tap = None
            options["_cpu_preview_tap"] = None

            self._update_preview_width()

        elif is_cpu:

            from src.ffmpeg.cpu_preview import CpuPreviewTap

            self._preview_decoder = "CPU HUD frame tap"

            self._preview_hardware_decode = "none (HUD frames already in the FFmpeg pipe)"

            self._preview_device = "CPU"

            # Created even when the checkbox is off so it can be enabled mid-render; a disabled tap costs

            # the pipe writer one attribute read per frame.

            self._cpu_preview_tap = CpuPreviewTap(

                self._on_amd_gpu_preview_frame, width=960, target_fps=2.0, enabled=hud_on,

            )

            options["_cpu_preview_tap"] = self._cpu_preview_tap

            self._update_preview_width()

        elif self._export_preview_native:

            self._preview_decoder = "MPV/QMedia"

            self._preview_hardware_decode = "existing preview setting"

            self._preview_device = "preview player"



        if self._export_preview_native:

            self.preview_slot.setVisible(True)

            self.hud_preview_label.setVisible(False)

            hud = getattr(self.video_preview, "hud_overlay", None)

            if hud is not None:

                hud.set_hud_pixmap(None)

                hud.sync_geometry()

                hud.show()

                hud.raise_()

        else:

            self.preview_slot.setVisible(not hud_on)

            self.hud_preview_label.setVisible(hud_on)

            self.hud_preview_label.setText(tr("Renderowanie..."))

        options["_amd_export_preview_session"] = (

            self._amd_export_preview_session if self._export_preview_hevc else None

        )

        options["_amd_export_preview_config"] = (

            {

                "enabled": True,

                "width": getattr(self._amd_export_preview_session, "width", 960),

                "height": getattr(self._amd_export_preview_session, "height", 540),

                "target_fps": getattr(self._amd_export_preview_session, "target_fps", 2.0),

            }

            if self._export_preview_hevc else None

        )

        preview_w = getattr(self._amd_export_preview_session, "width", 0) if self._export_preview_hevc else (960 if (hud_on and (is_nv_selected or is_intel or is_cpu or is_generic)) else 0)

        preview_h = getattr(self._amd_export_preview_session, "height", 0) if self._export_preview_hevc else (540 if (hud_on and (is_nv_selected or is_intel or is_cpu or is_generic)) else 0)

        preview_fps = float(os.environ.get("AMD_EXPORT_PREVIEW_FPS", "2")) if self._export_preview_hevc else (2.0 if (hud_on and (is_intel or is_nv_selected or is_cpu or is_generic)) else 0.0)

        print(

            f"[EXPORT PREVIEW] enabled={'True' if (self._export_preview_hevc or (hud_on and (is_nv_selected or is_intel or is_cpu or is_generic))) else 'False'} "

            f"backend={('ffmpeg_hevc_preview' if (sc_h_env('GENERIC_PREVIEW_MODE', '') or '').strip().lower() == 'ffmpeg' else 'generic_d3d11_gpu_tap') if (hud_on and is_generic) else ('gpu_frame_tap' if (self._export_preview_hevc or (hud_on and (is_nv_selected or is_intel))) else ('cpu_frame_tap' if (hud_on and is_cpu) else 'disabled'))} "

            f"target_fps={preview_fps:g} target_size={preview_w}x{preview_h}",

            flush=True,

        )



        # AMD samples are collected off the render thread. Generic starts the

        # monitor only once its actual AMF plan is known (it may fall back).

        try:

            amd_monitor = resolved_amd

            generic_intel = False

            generic_adapter_name = None

            generic_nv = False

            if is_generic:

                try:

                    from src.ffmpeg.generic_d3d11 import enumerate_adapters, select_adapter

                    adapter = select_adapter(enumerate_adapters(), options.get("generic_adapter"))

                    if adapter:

                        generic_adapter_name = adapter.name

                        generic_intel = (adapter.vendor_id == 0x8086)

                        generic_nv = (adapter.vendor_id == 0x10DE)

                        amd_monitor = (adapter.vendor_id == 0x1002)

                except Exception as exc:

                    print(f"[POWER MONITOR] generic adapter probe notice: {exc}", flush=True)



            if amd_monitor:

                from src.monitoring.adlx_monitor import AdlxPowerMonitor

                self._power_monitor = AdlxPowerMonitor()

                options["_power_monitor"] = self._power_monitor

                if is_generic:

                    options["_adlx_power_monitor"] = self._power_monitor

                else:

                    # AMD Native uses D3D11CreateDevice(NULL): DXGI adapter 0.

                    from src.ffmpeg.generic_d3d11 import enumerate_adapters

                    adapters = enumerate_adapters()

                    adapter = next((a for a in adapters if a.index == 0 and not a.info["is_software"]), None)

                    if adapter and adapter.vendor_id == 0x1002:

                        self._power_monitor.start(adapter.name)

                    else:

                        print("[ADLX] unavailable: AMD Native default D3D11 adapter is not uniquely AMD", flush=True)

            elif is_intel or generic_intel:

                from src.monitoring.intel_power_monitor import IntelPowerMonitor

                target_dev = generic_adapter_name or options.get("adapter") or options.get("gpu_name") or ""

                self._power_monitor = IntelPowerMonitor(target_device=str(target_dev) if target_dev else None)

                options["_power_monitor"] = self._power_monitor

                if self._power_monitor.active:

                    self._power_monitor.start()

            elif is_nv_selected or generic_nv:

                from src.monitoring.nvml_monitor import NvmlPowerMonitor

                adapter_hint = generic_adapter_name or options.get("adapter") or options.get("gpu_name") or ""

                self._power_monitor = NvmlPowerMonitor(target_gpu_name=str(adapter_hint) if adapter_hint else None)

                options["_power_monitor"] = self._power_monitor

                if self._power_monitor.active:

                    self._power_monitor.start()

            elif is_cpu:

                from src.monitoring.cpu_power_monitor import CpuPowerMonitor

                cpu_mon = CpuPowerMonitor(interval=0.5)

                self._power_monitor = cpu_mon

                self._cpu_power_monitor = cpu_mon

                options["_power_monitor"] = cpu_mon

                options["_cpu_power_monitor"] = cpu_mon

                cpu_mon.start()

            else:

                from src.monitoring.intel_power_monitor import IntelPowerMonitor

                intel_mon = IntelPowerMonitor()

                if intel_mon.active:

                    self._power_monitor = intel_mon

                    options["_power_monitor"] = self._power_monitor

                    self._power_monitor.start()

                else:

                    from src.monitoring.nvml_monitor import NvmlPowerMonitor

                    adapter_hint = options.get("adapter") or options.get("gpu_name") or ""

                    nvml_mon = NvmlPowerMonitor(target_gpu_name=str(adapter_hint) if adapter_hint else None)

                    if nvml_mon.active:

                        self._power_monitor = nvml_mon

                        options["_power_monitor"] = self._power_monitor

                        self._power_monitor.start()

            if not is_cpu:

                try:

                    from src.monitoring.cpu_power_monitor import CpuPowerMonitor

                    cpu_mon = CpuPowerMonitor(interval=0.5)

                    self._cpu_power_monitor = cpu_mon

                    options["_cpu_power_monitor"] = cpu_mon

                    cpu_mon.start()

                except Exception as _cpu_exc:

                    print(f"[CPU POWER] monitor notice: {_cpu_exc}", flush=True)

        except Exception as exc:

            print(f"[POWER MONITOR] unavailable: {exc}", flush=True)

            self._power_monitor = None



        log_queue_trace(

            "QUEUE DISPATCH",

            job_id=getattr(job, "job_id", ""),

            output_path=options.get("output", ""),

            input_videos=getattr(job, "video_paths", []),

            extra=f"encoder={selected_encoder} render_mode={options.get('render_mode')}",

        )

        self.signals.sig_render_requested.emit(options)

        return True



    def _start_render_from_options(self, options: dict, job: ExportJob | None = None) -> bool:

        """Alias dla _start_render (wsteczna kompatybilność)."""

        return self._start_render(options, job=job)





    def _queue_job_updated_from_thread(self, job: ExportJob) -> None:

        """Wywoływany z wątku kolejki — emituj sygnał Qt (thread-safe marshalowanie)."""

        try:

            self.signals.sig_queue_job_updated.emit(job)

        except Exception:

            pass



    def _on_queue_job_updated(self, job: ExportJob) -> None:

        """GUI thread — odśwież wiersz jobu w liście kolejki."""

        from src.gui.export_queue import ExportQueue

        ExportQueue._queue_gui_refresh_count += 1

        if job.render_status in ("done", "error", "cancelled", "interrupted", "qp_analysis"):

            # A terminal transition may come from any thread: once this tab is idle,
            # confirm it so the queue can hand the slot to the next job (P10.57D3).
            self._queue_host_settle()



        # Developer A/B switch: SC_H_QUEUE_PROGRESS_UI=0 suppresses UI rebuilds during active render

        from src.sc_h_env import sc_h_env

        if (sc_h_env("QUEUE_PROGRESS_UI", "1") or "1").strip().lower() == "0":

            if job.render_status in ("running", "finalizing", "preparing", "waiting_ready") and not job.is_done():

                return



        self._update_qp_widgets_from_job(job)

        # Attempt fast in-place update first if the list structure matches

        if self._update_queue_job_in_place(job):

            return



        self._refresh_queue_ui()



    def _update_queue_job_in_place(self, job: ExportJob) -> bool:

        """In-place update of a single queue item without clearing the QListWidget."""

        q = self._export_queue

        if q is None:

            return False

        jobs = q.get_jobs()

        if self.queue_list.count() != len(jobs):

            return False



        target_item = None

        for i in range(self.queue_list.count()):

            item = self.queue_list.item(i)

            if item and item.data(Qt.UserRole) == job.job_id:

                target_item = item

                break



        if target_item is None:

            return False



        # In-place text update

        new_text = self._queue_job_text(job)

        if target_item.text() != new_text:

            target_item.setText(new_text)



        # In-place color update

        from PySide6.QtGui import QColor as _QColor

        if job.render_status in ("running", "qp_analysis"):

            self._set_queue_fg(target_item, "#2e7d32")

        elif job.render_status in ("done",) and job.upload_status in ("idle", "done"):

            self._set_queue_fg(target_item, "#888")

        elif job.render_status == "error" or job.upload_status == "error":

            self._set_queue_fg(target_item, "#c62828")



        # In-place queue summary label update with light throttling

        now = time.monotonic()

        last_lbl_update = getattr(self, "_last_queue_lbl_update", 0.0)

        if now - last_lbl_update >= 0.5 or job.is_done():

            self._last_queue_lbl_update = now

            from src.gui.export_queue import queue_summary_text

            self.lbl_queue_status.setText(queue_summary_text(jobs, translate=tr))



        return True



    # ── Analiza QP po eksporcie: prezentacja (osobny, mniejszy wskaźnik) ──

    def _set_stats_status_suffix(self, status: str) -> None:
        """Replace only the trailing status of the stats line (keeps frames/FPS/time)."""
        text = self.lbl_stats.text() or ""
        base = text.rsplit("   |   ", 1)[0] if "   |   " in text else ""
        self.lbl_stats.setText(f"{base}   |   {status}" if base else status)

    def _reset_qp_widgets(self) -> None:
        self._qp_widget_job_id = None
        self.qp_progress.setVisible(False)
        self.lbl_qp_analysis.setVisible(False)
        self.lbl_qp_analysis.setText("")

    def _show_qp_running(self, done: int, total: int, started_at: float | None) -> None:
        # Główny pasek eksportu zostaje na 100% — analiza nie jest częścią kodowania.
        if not self._rendering:
            self._is_indeterminate = False
            self.progress.setRange(0, 100)
            self.progress.setValue(100)
            self.progress.setVisible(True)
            self._set_stats_status_suffix(tr("Analiza QP"))
            self.btn_cancel.setEnabled(True)
        elapsed = max(0.0, time.time() - started_at) if started_at else 0.0
        if total > 0:
            self.qp_progress.setRange(0, 100)
            self.qp_progress.setValue(int(min(100.0, 100.0 * done / total)))
            rate = done / elapsed if elapsed > 0 and done > 0 else 0.0
            eta = self._fmt_time((total - done) / rate) if rate > 0 and total > done else "--:--"
            text = tr("Analiza QP: {0} / {1} klatek   |   Czas: {2}   |   ETA: {3}", done, total, self._fmt_time(elapsed), eta)
        else:
            self.qp_progress.setRange(0, 0)  # aktywność bez sztucznego procentu
            text = tr("Analiza QP: {0} klatek   |   Czas: {1}", done, self._fmt_time(elapsed))
        self.qp_progress.setVisible(True)
        self.lbl_qp_analysis.setText(text)
        self.lbl_qp_analysis.setVisible(True)

    def _show_qp_finished(self, status: str, result: dict, error: str) -> None:
        from src.qp_post_export import format_qp_summary_lines
        self.qp_progress.setVisible(False)
        lines = format_qp_summary_lines(status, result or {}, tr_text(error or ""), translate=tr)
        self.lbl_qp_analysis.setText("   |   ".join(lines))
        self.lbl_qp_analysis.setVisible(bool(lines))
        if not self._rendering:
            self.progress.setRange(0, 100)
            self.progress.setValue(100)
            self._set_stats_status_suffix(tr("Zakończono"))
            self.btn_cancel.setEnabled(False)

    def _update_qp_widgets_from_job(self, job: ExportJob) -> None:
        """Queue job → secondary QP indicator (GUI thread)."""
        try:
            if job.render_status == "qp_analysis":
                if self._rendering:
                    return
                self._qp_widget_job_id = job.job_id
                self._show_qp_running(int(job.qp_analysis_frames_done or 0),
                                      int(job.qp_analysis_frames_total or 0),
                                      job.qp_analysis_started_at)
            elif getattr(self, "_qp_widget_job_id", None) == job.job_id and job.render_status == "done":
                self._qp_widget_job_id = None
                self._show_qp_finished(job.qp_analysis_status, job.qp_analysis_result, job.qp_analysis_error)
        except Exception as exc:
            print(f"[QP POST] widget update error: {exc}", flush=True)

    def _start_direct_qp_analysis(self, output: str, export_log_path: str = "") -> None:
        """Direct (non-queue) export: run the QP stage after the MP4 is final."""
        import threading as _threading
        from src.export_log import log_post_export_qp
        from src.qp_post_export import run_post_export_qp_analysis
        state = {"done": 0, "total": 0, "started": time.time(), "summary": None}
        cancel = _threading.Event()
        self._direct_qp_state = state
        self._direct_qp_cancel = cancel

        def _run() -> None:
            try:
                state["summary"] = run_post_export_qp_analysis(
                    output, cancel_event=cancel,
                    progress_cb=lambda pct, frames: state.__setitem__("done", int(frames)),
                    total_frames_cb=lambda n: state.__setitem__("total", int(n)),
                )
            except Exception as exc:
                state["summary"] = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
            log_post_export_qp(export_log_path, state["summary"])

        self.btn_render.setEnabled(False)  # bez nowego eksportu równolegle z analizą
        self.btn_cancel.setEnabled(True)
        _threading.Thread(target=_run, daemon=True, name="SC_H-QPAnalysis-direct").start()
        if getattr(self, "_direct_qp_timer", None) is None:
            self._direct_qp_timer = QTimer(self)
            self._direct_qp_timer.setInterval(250)
            self._direct_qp_timer.timeout.connect(self._poll_direct_qp)
        self._direct_qp_timer.start()
        self._show_qp_running(0, 0, state["started"])

    def _poll_direct_qp(self) -> None:
        state = getattr(self, "_direct_qp_state", None)
        if state is None:
            self._direct_qp_timer.stop()
            return
        summary = state.get("summary")
        if summary is None:
            self._show_qp_running(state["done"], state["total"], state["started"])
            return
        self._direct_qp_timer.stop()
        self._direct_qp_state = None
        self._direct_qp_cancel = None
        if not self._rendering:
            self.btn_render.setEnabled(True)
            self.btn_cancel.setEnabled(False)
        self._show_qp_finished(str(summary.get("status") or "error"),
                               {k: v for k, v in summary.items() if k not in ("frame_qp_avg", "histogram")},
                               str(summary.get("error") or ""))

    def _toggle_job_expansion(self, job_id: str) -> None:

        """Przełącz stan zwinięcia/rozwinięcia szczegółów ukończonego joba."""

        if not self._export_queue:

            return

        job = self._export_queue.get_job(job_id)

        if job and job.render_status == "done":

            job.is_expanded = not getattr(job, "is_expanded", False)

            self._refresh_queue_ui()



    def _on_queue_item_clicked(self, item: QListWidgetItem) -> None:

        job_id = item.data(Qt.UserRole)

        if not job_id or not self._export_queue:

            return

        from PySide6.QtWidgets import QApplication

        modifiers = QApplication.keyboardModifiers()

        if modifiers & (Qt.ShiftModifier | Qt.ControlModifier):

            return

        self._toggle_job_expansion(job_id)



    def _on_queue_item_double_clicked(self, item: QListWidgetItem) -> None:

        job_id = item.data(Qt.UserRole)

        if not job_id or not self._export_queue:

            return

        self._toggle_job_expansion(job_id)



    def _on_queue_context_menu(self, pos) -> None:

        """Menu kontekstowe pod PPM na zadaniu w kolejce."""

        if not self._export_queue:

            return

        item = self.queue_list.itemAt(pos)

        if item:

            # Jeśli kliknięty element nie był dotąd zaznaczony, zaznacz go (single selection)

            # Jeśli był już jednym z zaznaczonych elementów, zachowaj istniejące multi-selection

            if not item.isSelected():

                self.queue_list.clearSelection()

                item.setSelected(True)



        selected_items = self.queue_list.selectedItems()

        if not selected_items:

            return



        selected_job_ids = [it.data(Qt.UserRole) for it in selected_items if it.data(Qt.UserRole)]

        if not selected_job_ids:

            return



        active_id = self._export_queue.get_active_render_id()

        requeueable_ids = []

        for jid in selected_job_ids:

            j = self._export_queue.get_job(jid)

            if j and j.render_status != "queued" and not j.is_active() and jid != active_id:

                requeueable_ids.append(jid)



        from PySide6.QtWidgets import QMenu

        menu = QMenu(self.queue_list)



        act_requeue = menu.addAction(tr("Ustaw jako oczekujące"))

        if requeueable_ids:

            def _requeue_action() -> None:

                self._export_queue.requeue_jobs(requeueable_ids)

                self._refresh_queue_ui()

            act_requeue.triggered.connect(_requeue_action)

        else:

            act_requeue.setEnabled(False)

        # Analiza QP: anulowanie samej analizy / ponowienie samej analizy (bez ponownego kodowania).
        qp_running_ids = []
        qp_retry_ids = []
        for jid in selected_job_ids:
            j = self._export_queue.get_job(jid)
            if j is None:
                continue
            if j.render_status == "qp_analysis":
                qp_running_ids.append(jid)
            elif j.render_status == "done" and j.qp_analysis_status in (
                    "pending", "unavailable", "error", "cancelled", "interrupted"):
                qp_retry_ids.append(jid)
        if qp_running_ids:
            act_qp_cancel = menu.addAction(tr("Anuluj analizę QP"))
            act_qp_cancel.triggered.connect(lambda: self._export_queue.cancel_qp_analysis(qp_running_ids[0]))
        if qp_retry_ids and active_id is None:
            act_qp_retry = menu.addAction(tr("Ponów analizę QP"))
            act_qp_retry.triggered.connect(lambda: self._export_queue.retry_qp_analysis(qp_retry_ids[0]))



        menu.addSeparator()



        removable_ids = []

        for jid in selected_job_ids:

            j = self._export_queue.get_job(jid)

            if j and not j.is_active() and jid != active_id:

                removable_ids.append(jid)



        if removable_ids:

            label_remove = (

                tr('Usuń z kolejki ({0})', f'{len(removable_ids)}')

                if len(removable_ids) > 1

                else tr("Usuń z kolejki")

            )

            act_remove = menu.addAction(label_remove)

            def _remove_action() -> None:

                for jid in removable_ids:

                    self._export_queue.remove_job(jid)

                self._refresh_queue_ui()

            act_remove.triggered.connect(_remove_action)



        menu.exec(self.queue_list.mapToGlobal(pos))



    def _refresh_queue_ui(self) -> None:

        """Pełne odświeżenie listy jobów w kolejce (GUI thread)."""

        self._release_job_cuts_if_idle()

        q = self._export_queue

        if q is None:

            self.lbl_queue_status.setText(tr("Kolejka: niezainicjowana"))

            return

        jobs = q.get_jobs()

        selected_ids = {

            item.data(Qt.UserRole)

            for item in self.queue_list.selectedItems()

            if item.data(Qt.UserRole)

        }

        self.queue_list.clear()

        for job in jobs:

            text = self._queue_job_text(job)

            item = QListWidgetItem(text)

            item.setData(Qt.UserRole, job.job_id)

            # Kolor wiersza wg statusu

            from PySide6.QtGui import QColor as _QColor

            if job.render_status in ("running", "qp_analysis"):

                self._set_queue_fg(item, "#2e7d32")

            elif job.render_status in ("done",) and job.upload_status in ("idle", "done"):

                self._set_queue_fg(item, "#888")

            elif job.render_status == "error" or job.upload_status == "error":

                self._set_queue_fg(item, "#c62828")

            self.queue_list.addItem(item)

            if job.job_id in selected_ids:

                item.setSelected(True)



        from src.gui.export_queue import queue_summary_text

        self.lbl_queue_status.setText(queue_summary_text(jobs, translate=tr))



    def _queue_job_text(self, job: ExportJob) -> str:

        """Sformatuj wiersz opisu jobu dla QListWidget."""

        name = job.display_name()

        r = job.render_status

        up = job.upload_status

        # Postęp eksportu = zakodowane klatki; finalizacja i analiza QP = 100%.
        _rp = max(0.0, min(100.0, job.render_progress * 100.0))
        pct_r = (f"{_rp:.1f}%" if _rp < 100.0 else "100%") if r in ("running", "finalizing") else ""

        pct_u = f"{job.upload_progress * 100:.0f}%" if up == "running" else ""

        qp_done = int(getattr(job, "qp_analysis_frames_done", 0) or 0)
        qp_total = int(getattr(job, "qp_analysis_frames_total", 0) or 0)
        qp_prog = tr(' {0} / {1} klatek', f'{qp_done}', f'{qp_total}') if qp_total > 0 else (tr(' {0} klatek', f'{qp_done}') if qp_done else "")



        status_map = {

            "queued": tr("OCZEKUJE"),

            "preparing": tr("PRZYGOTOWANIE"),

            "waiting_ready": tr("CZEKA NA GOTOWOŚĆ"),

            "running": tr("EKSPORTOWANIE {0}", pct_r),

            "finalizing": tr("FINALIZACJA 100%"),

            "qp_analysis": tr('ANALIZA QP{0}', f'{qp_prog}'),

            "done": tr("ZAKOŃCZONO"),

            "error": tr("BŁĄD"),

            "cancelled": tr("ANULOWANO"),

            "interrupted": tr("PRZERWANO"),

        }

        r_label = status_map.get(r, r.upper())



        yt_label = ""

        if job.yt_enabled:

            upload_map = {

                "idle": "",

                "waiting": tr(" | YT: czeka"),

                "running": f" | YT: {pct_u}",

                "done": " | YT: ✓",

                "error": tr(" | YT: błąd"),

                "interrupted": tr(" | YT: przerwano"),

            }

            yt_label = upload_map.get(up, "")



        if r == "done":

            elapsed_val = getattr(job, "render_elapsed_s", 0.0)

            if elapsed_val <= 0 and job.render_finished_at and job.render_started_at:

                elapsed_val = max(0.0, job.render_finished_at - job.render_started_at)

            time_str = self._fmt_time(elapsed_val) if elapsed_val > 0 else "--:--"



            avg_fps = getattr(job, "average_fps", 0.0)

            fps_str = f"{avg_fps:.1f} FPS" if (avg_fps and avg_fps > 0) else tr("brak danych")



            raw_avg_qp = getattr(job, "average_qp", None)
            is_av1_job = "av1" in str(getattr(job, "codec", "") or "").lower()
            quality_details = (
                tr('\n   |_ Średnie QP: {0}', f'{float(raw_avg_qp):.1f}')
                if (raw_avg_qp is not None and float(raw_avg_qp) > 0.0 and not is_av1_job)
                else ""
            )

            from src.qp_post_export import format_qp_summary_lines
            for _qp_line in format_qp_summary_lines(
                    getattr(job, "qp_analysis_status", "off"),
                    getattr(job, "qp_analysis_result", {}) or {},
                    tr_text(getattr(job, "qp_analysis_error", "") or ""), translate=tr):
                quality_details += f"\n   |_ {_qp_line}"



            if getattr(job, "is_expanded", False):

                prefix = "▼ "

                timing_extra = ""

                frame_s = getattr(job, "frame_render_elapsed_s", 0.0)

                fin_s = getattr(job, "finalization_elapsed_s", 0.0)

                eff_fps = getattr(job, "effective_fps", 0.0)

                if frame_s > 0 and fin_s > 0:

                    timing_extra += tr('\n   |_ Czas renderu: {0}', f'{self._fmt_time(frame_s)}')

                    timing_extra += tr('\n   |_ Czas finalizacji: {0}', f'{self._fmt_time(fin_s)}')

                if eff_fps > 0 and abs(eff_fps - avg_fps) > 0.1:

                    timing_extra += f"\n   |_ Efektywne FPS: {eff_fps:.1f} FPS"

                power_extra = ""

                def _pv(v, unit, d=1):

                    return f"{v:.{d}f} {unit}" if v is not None else tr("niedostępne")

                if any(getattr(job, k, None) is not None for k in ("power_avg_w", "power_max_w", "power_energy_wh")):

                    tag = tr(" (częściowa)") if getattr(job, "power_partial", False) else ""

                    psrc = str(getattr(job, "power_source", "") or "")

                    is_cpu_src = "CPU Package Power" in psrc

                    lbl = "CPU Package Power" if is_cpu_src else "GPU Board Power"

                    en_lbl = tr("energia CPU") if is_cpu_src else tr("energia GPU")

                    src = f" [{psrc}]" if psrc else ""

                    power_extra += (tr('\n   |_ {0}{1}{2}: śr {3}, max {4}, {5} {6}', f'{lbl}', f'{tag}', f'{src}', f"{_pv(job.power_avg_w, 'W')}", f"{_pv(job.power_max_w, 'W')}", f'{en_lbl}', f"{_pv(job.power_energy_wh, 'Wh', 3)}"))

                if any(getattr(job, k, None) is not None for k in ("cpu_power_avg_w", "cpu_power_max_w", "cpu_power_energy_wh")):

                    ctag = tr(" (częściowa)") if getattr(job, "cpu_power_partial", False) else ""

                    csrc = f" [{job.cpu_power_source}]" if getattr(job, "cpu_power_source", "") else ""

                    power_extra += (tr('\n   |_ CPU Package Power{0}{1}: śr {2}, max {3}, energia CPU {4}', f'{ctag}', f'{csrc}', f"{_pv(job.cpu_power_avg_w, 'W')}", f"{_pv(job.cpu_power_max_w, 'W')}", f"{_pv(job.cpu_power_energy_wh, 'Wh', 3)}"))



                hw_extra = ""
                act_adapter = str(getattr(job, "actual_adapter", "") or "").strip()
                act_encoder = str(getattr(job, "actual_encoder", "") or "").strip()
                if act_adapter or act_encoder:
                    try:
                        from src.ffmpeg.generic_d3d11 import format_adapter_display_name
                        gpu_disp = format_adapter_display_name(act_adapter) if act_adapter else ""
                    except Exception:
                        gpu_disp = act_adapter
                    if gpu_disp and act_encoder:
                        hw_extra = "\n   |_ " + tr("GPU / Enkoder: {0} ({1})", gpu_disp, act_encoder)
                    elif gpu_disp:
                        hw_extra = "\n   |_ " + tr("GPU: {0}", gpu_disp)
                    else:
                        hw_extra = "\n   |_ " + tr("Enkoder: {0}", act_encoder)

                details = (

                    tr('\n   |_ Lokalizacja: {0}{1}\n   |_ Czas: {2}{3}\n   |_ Średnia wydajność: {4}{5}{6}', f'{job.output_path}', f'{hw_extra}', f'{time_str}', f'{timing_extra}', f'{fps_str}', f'{quality_details}', f'{power_extra}')

                )

            else:

                prefix = "▶ "

                details = ""

            hw_tag = ""
            act_adapter = str(getattr(job, "actual_adapter", "") or "").strip()
            act_encoder = str(getattr(job, "actual_encoder", "") or "").strip()
            if act_adapter or act_encoder:
                try:
                    from src.ffmpeg.generic_d3d11 import format_adapter_display_name
                    gpu_disp = format_adapter_display_name(act_adapter) if act_adapter else ""
                except Exception:
                    gpu_disp = act_adapter
                hw_parts = " / ".join(p for p in (gpu_disp, act_encoder) if p)
                hw_tag = f"  [{hw_parts}]" if hw_parts else ""

            return f"{prefix}{r_label}{yt_label}  {name}{hw_tag}{details}"



        req_hw_tag = ""
        if str(job.options.get("encoder", "")).strip().lower() == "generic":
            req_lbl = str(job.options.get("generic_adapter_label") or "").strip()
            if not req_lbl:
                req_raw = str(job.options.get("generic_adapter") or "").strip()
                if req_raw and req_raw.lower() != "auto":
                    try:
                        from src.ffmpeg.generic_d3d11 import format_adapter_display_name, parse_adapter_selector
                        parsed = parse_adapter_selector(req_raw)
                        req_lbl = format_adapter_display_name(parsed["name"] if parsed else req_raw)
                    except Exception:
                        req_lbl = req_raw
                elif req_raw.lower() == "auto":
                    req_lbl = "Auto"
            if req_lbl:
                req_hw_tag = f"  [Generic: {req_lbl}]"

        return f"{r_label}{yt_label}  {name}{req_hw_tag}"



    def _set_queue_btn_state(self, *, running: bool) -> None:

        self._queue_paused = not running

        self.btn_queue_start.setEnabled(not running)

        self.btn_queue_pause.setEnabled(running)

        if hasattr(self, "btn_queue_stop"):

            self.btn_queue_stop.setEnabled(True)



    def _show_cut_blocked(self, message: str) -> None:

        """Tell the user why a cut export/queue job was refused (never export uncut)."""

        try:

            from PySide6.QtWidgets import QMessageBox

            QMessageBox.warning(self, tr("Wycięcia"), tr_text(message))

        except Exception:

            print(f"[CUT BLOCKED] {message}", flush=True)



    def _on_add_to_queue(self) -> None:

        """Snapshot bieżących ustawień i dodaj do kolejki."""

        self._init_export_queue()

        q = self._export_queue

        if q is None:

            return

        ctrl = self._controller

        import copy

        # Snapshot opcji renderowania

        options = self._build_options_from_gui()

        queue_encoder = str(options.get("encoder", "")).strip().lower()

        if queue_encoder == "auto":

            try:

                from src.ffmpeg import detect_best_encoder

                queue_encoder = detect_best_encoder()

            except Exception:

                pass

        # Cuts are frozen for EVERY backend (immutable snapshot, JSON-friendly).
        # A later IN/OUT change in the GUI must not alter a queued job.

        self._ensure_range_applied()

        from src.export_ranges import ExportRangeError, cut_support, snapshot_into_options

        # The EDITOR's cuts (what the shortened bar shows), even while another
        # queue job is rendering with its own frozen snapshot.
        _cuts_now = (list(ctrl.editor_cut_regions()) if hasattr(ctrl, "editor_cut_regions")
                     else list(getattr(ctrl, "_cut_regions", []) or []))

        _proj_dur = float(getattr(ctrl, "video_duration_s", 0.0) or 0.0) or None

        try:

            _ranges = snapshot_into_options(options, _cuts_now, _proj_dur)

            _ranges.validate(_proj_dur)

        except ExportRangeError as exc:

            self._show_cut_blocked(str(exc))

            return

        if _ranges.removed:

            _ok, _msg = cut_support(queue_encoder)

            if not _ok:

                self._show_cut_blocked(_msg)

                return

        options.pop("output", None)

        # Stan „Zapisuj log eksportu AMD” zamrażany w chwili dodania zadania.

        if ctrl is not None:

            logging_val = getattr(ctrl, "export_logging_enabled", getattr(ctrl, "amd_export_logging_enabled", False))

            options["export_logging_enabled"] = bool(logging_val)

            options["amd_export_logging_enabled"] = bool(logging_val)





        # Snapshot ścieżek

        video_paths = [str(p) for p in (getattr(ctrl, "video_paths", None) or [])]

        if not video_paths:

            vp = getattr(ctrl, "video_path", None)

            if vp:

                video_paths = [str(vp)]

        if not video_paths:

            from PySide6.QtWidgets import QMessageBox

            QMessageBox.warning(self, tr("Kolejka"), tr("Nie wybrano pliku wideo."))

            return



        fit_path = str(getattr(ctrl, "fit_path", "") or getattr(getattr(ctrl, "telemetry", None), "fit_path", "") or "")

        gpx_path = str(getattr(ctrl, "gpx_path", "") or "")



        # Snapshot layoutu

        layout_snap = {}

        if hasattr(ctrl, "layout"):

            try:

                layout_snap = copy.deepcopy(ctrl.layout)

            except Exception:

                pass

        # Globalne „Pomiń pauzy” zamrażane w snapshocie w chwili dodania zadania.

        if isinstance(layout_snap, dict) and hasattr(ctrl, "charts_skip_pauses"):

            layout_snap["charts_skip_pauses"] = bool(ctrl.charts_skip_pauses)



        output = self.edit_output.text().strip() or "output_h265.mp4"

        try:

            if hasattr(self, "_resolve_gui_export_path"):

                output_path = self._resolve_gui_export_path(output, video_paths)

            else:

                output_path = Path(output)

        except RuntimeError as exc:

            QMessageBox.warning(self, tr("Kolejka"), tr_text(str(exc)))

            return

        output = str(output_path)

        options["output"] = output

        options["_render_output_raw"] = str(self.edit_output.text().strip() or "output_h265.mp4")

        options["_resolved_output_path"] = output

        raw_output = Path(options["_render_output_raw"]).expanduser()

        if not raw_output.is_absolute() and requires_deferred_validation(Path(output).parent):

            source = Path(video_paths[0]).expanduser()

            options["_fallback_output_path"] = str(source.parent / raw_output)



        yt_enabled = False

        yt_title = ""

        yt_privacy = "private"

        yt_description = ""

        if getattr(self, "chk_yt_enabled", None) is not None:

            yt_enabled = bool(self.chk_yt_enabled.isChecked())

        if getattr(self, "edit_yt_title", None) is not None:

            yt_title = self.edit_yt_title.text().strip()

        if getattr(self, "cmb_yt_privacy", None) is not None:

            yt_privacy = self.cmb_yt_privacy.currentData() or "private"

        if getattr(self, "edit_yt_desc", None) is not None:

            yt_description = self.edit_yt_desc.text().strip()



        job = ExportJob(

            video_paths=video_paths,

            fit_path=fit_path,

            gpx_path=gpx_path,

            layout=layout_snap,

            options=options,

            output_path=output,

            yt_enabled=yt_enabled,

            yt_title=yt_title,

            yt_privacy=yt_privacy,

            yt_description=yt_description,

        )

        q.add_job(job)

        # ExportQueue may select a collision-safe suffix. Keep execution and

        # GPMF finalization bound to that exact frozen path.

        job.options["output"] = job.output_path

        job.options["_resolved_output_path"] = job.output_path

        if job.options.get("_fallback_output_path"):

            job.options["_fallback_output_path"] = str(

                Path(job.options["_fallback_output_path"]).with_name(Path(job.output_path).name)

            )

        q._persist()

        self._refresh_queue_ui()

        print(f"[ExportQueue] Job added: {job.job_id} output={job.output_path}", flush=True)



    def _on_queue_start(self) -> None:

        """Uruchom/wznów kolejkę (pozostaw lub przełącz na zakładkę Rendering)."""

        ctrl = getattr(self, "_controller", None)
        win = getattr(ctrl, "ui", None) if ctrl is not None else None
        if win is not None and hasattr(win, "switch_to_render_tab"):
            win.switch_to_render_tab()
        elif win is not None and hasattr(win, "tabs"):
            if win.tabs.currentWidget() is not self:
                win.tabs.setCurrentWidget(self)

        self._init_export_queue()

        if self._export_queue:

            self._export_queue.start()



    def _on_queue_pause(self) -> None:

        """Wstrzymaj kolejkę."""

        if self._export_queue:

            self._export_queue.pause()



    def _on_queue_remove(self) -> None:

        """Usuń zaznaczone joby z kolejki."""

        q = self._export_queue

        if q is None:

            return

        selected_items = self.queue_list.selectedItems()

        if not selected_items:

            return

            

        any_active_skipped = False

        for item in selected_items:

            job_id = item.data(Qt.UserRole)

            if not job_id:

                continue

            removed = q.remove_job(job_id)

            if not removed:

                any_active_skipped = True

                

        if any_active_skipped:

            from PySide6.QtWidgets import QMessageBox

            QMessageBox.information(

                self, tr("Kolejka"),

                tr("Nie można usunąć zadania, które jest aktualnie renderowane.")

            )

        self._refresh_queue_ui()



    def _on_queue_stop(self) -> None:

        """Zatrzymaj kolejkę i natychmiast anuluj aktywny render (STOP)."""

        self._init_export_queue()

        if self._export_queue:

            self._export_queue.pause()

        if self._rendering or self._cancelling:

            self._on_cancel()

        elif self._export_queue is not None:

            # P10.57D3: a job that holds the slot but is not rendering yet (dispatch
            # pending or waiting for its project) is cancelled here, not started later.
            pending = self._export_queue.active_attempt()

            if pending is not None:

                job_id, attempt = pending

                self._export_queue.notify_render_done(job_id, success=False, cancelled=True,
                                                      error_message="Anulowano (STOP)", attempt=attempt)

                self._queue_host_settle()

        self._set_queue_btn_state(running=False)

        self._refresh_queue_ui()



    def _on_queue_export(self) -> None:

        """Eksportuj zadania kolejki do pliku *.sc_h_queue.json."""

        self._init_export_queue()

        if not self._export_queue:

            return

        from PySide6.QtWidgets import QFileDialog, QMessageBox

        path, _ = QFileDialog.getSaveFileName(

            self, tr("Eksportuj kolejkę"), "export_queue.sc_h_queue.json",

            tr("SportCamHUD Queue (*.sc_h_queue.json);;JSON (*.json);;Wszystkie pliki (*.*)")

        )

        if not path:

            return

        try:

            self._export_queue.export_to_file(Path(path))

            QMessageBox.information(self, tr("Eksport kolejki"), tr('Pomyślnie wyeksportowano kolejkę do:\n{0}', f'{path}'))

        except Exception as exc:

            QMessageBox.critical(self, tr("Błąd eksportu kolejki"), tr('Nie udało się zapisać kolejki:\n{0}', f'{exc}'))



    def _on_queue_import(self) -> None:

        """Importuj zadania do kolejki z pliku *.sc_h_queue.json, *.telemqueue.json lub *.json."""

        self._init_export_queue()

        if not self._export_queue:

            return

        from PySide6.QtWidgets import QFileDialog, QMessageBox

        path, _ = QFileDialog.getOpenFileName(

            self, tr("Importuj kolejkę"), "",

            tr("SportCamHUD Queue (*.sc_h_queue.json *.telemqueue.json);;JSON (*.json);;Wszystkie pliki (*.*)")

        )

        if not path:

            return

        try:

            count = self._export_queue.import_from_file(Path(path), mode="append")

            self._refresh_queue_ui()

            QMessageBox.information(self, tr("Import kolejki"), tr('Pomyślnie zaimportowano {0} zadań.', f'{count}'))

        except Exception as exc:

            QMessageBox.critical(self, tr("Błąd importu kolejki"), tr('Nie udało się zaimportować kolejki:\n{0}', f'{exc}'))



    def _build_inout_bar(self) -> QVBoxLayout:
        """Pasek narzędzi montażowych: znaczniki A/B, nożyczki, cofanie (jak Avidemux).

        A i B tylko ZAZNACZAJĄ fragment na skróconej osi czasu; film zmienia
        dopiero przycisk Wytnij. Zatwierdzone wycięcia żyją w kontrolerze
        (``CutMixin`` / ``ExportRanges``) i to on jest jedynym źródłem prawdy.
        """
        # Two rows (selection / editing) so the tools never widen the panel.
        bar = QVBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(2)
        row = QHBoxLayout()
        row.setContentsMargins(4, 2, 4, 0)
        row.setSpacing(4)
        row2 = QHBoxLayout()
        row2.setContentsMargins(4, 0, 4, 2)
        row2.setSpacing(4)
        bar.addLayout(row)
        bar.addLayout(row2)

        def _step_btn(text: str, tip: str, slot) -> QPushButton:
            btn = QPushButton(text)
            btn.setFixedHeight(26)
            btn.setMinimumWidth(max(38, btn.sizeHint().width()))
            btn.setToolTip(tip)
            btn.clicked.connect(slot)
            return btn

        # ── A (początek zaznaczenia) ──
        self.btn_in = QPushButton("A")
        self.btn_in.setFixedHeight(26)
        self.btn_in.setFixedWidth(34)
        self.btn_in.setToolTip(tr("Ustaw początek zaznaczenia (A) na aktualnej klatce.\n"
                               "Samo zaznaczenie niczego nie usuwa z filmu."))
        self.btn_in.clicked.connect(self._on_set_in)
        self.btn_in_prev = _step_btn("[-1f]", tr("Cofnij znacznik A o dokładnie 1 klatkę"), lambda: self._on_step_in(-1))
        self.btn_in_next = _step_btn("[+1f]", tr("Przesuń znacznik A naprzód o dokładnie 1 klatkę"), lambda: self._on_step_in(1))
        self.lbl_in = QLabel("A: --:--")
        self.lbl_in.setStyleSheet("color: #ffd75e; font-weight: bold;")

        # ── B (koniec zaznaczenia) ──
        self.btn_out = QPushButton("B")
        self.btn_out.setFixedHeight(26)
        self.btn_out.setFixedWidth(34)
        self.btn_out.setToolTip(tr("Ustaw koniec zaznaczenia (B) na aktualnej klatce.\n"
                                "Klatka B zostaje w filmie — będzie pierwszą klatką po wycięciu."))
        self.btn_out.clicked.connect(self._on_set_out)
        self.btn_out_prev = _step_btn("[-1f]", tr("Cofnij znacznik B o dokładnie 1 klatkę"), lambda: self._on_step_out(-1))
        self.btn_out_next = _step_btn("[+1f]", tr("Przesuń znacznik B naprzód o dokładnie 1 klatkę"), lambda: self._on_step_out(1))
        self.lbl_out = QLabel("B: --:--")
        self.lbl_out.setStyleSheet("color: #ff8a8a; font-weight: bold;")

        self.lbl_range_len = QLabel(tr("Zaznaczenie: --:--"))
        self.lbl_range_len.setStyleSheet("color: #aaa;")

        self.btn_cut_range = QPushButton(tr("✂ Wytnij"))
        self.btn_cut_range.setFixedHeight(26)
        self.btn_cut_range.setToolTip(
            tr("Usuń z filmu fragment między znacznikami A i B.\n"
            "Pasek od razu się skraca; kolejne A/B zaznacza się już na skróconym filmie."))
        self.btn_cut_range.clicked.connect(self._on_cut_range)
        self.btn_cut_range.setEnabled(False)

        self.btn_undo_cut = QPushButton(tr("↶ Cofnij"))
        self.btn_undo_cut.setFixedHeight(26)
        self.btn_undo_cut.setToolTip(tr("Cofnij ostatnie wycięcie (wcześniejsze pozostają)"))
        self.btn_undo_cut.clicked.connect(self._on_undo_cut)
        self.btn_undo_cut.setEnabled(False)

        self.btn_redo_cut = QPushButton(tr("↷ Ponów"))
        self.btn_redo_cut.setFixedHeight(26)
        self.btn_redo_cut.setToolTip(tr("Ponów cofnięte wycięcie"))
        self.btn_redo_cut.clicked.connect(self._on_redo_cut)
        self.btn_redo_cut.setEnabled(False)

        self.lbl_cuts = QLabel("")
        self.lbl_cuts.setStyleSheet("color: #d08a00;")
        # Informational text must never widen the panel: it takes the spare
        # room of the row and is clipped when there is none (tooltip has it all).
        from PySide6.QtWidgets import QSizePolicy
        self.lbl_cuts.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.lbl_cuts.setMinimumWidth(0)
        self.lbl_range_len.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.lbl_range_len.setMinimumWidth(0)

        self.btn_clear_selection = QPushButton("✕ A–B")
        self.btn_clear_selection.setFixedHeight(26)
        self.btn_clear_selection.setToolTip(tr("Usuń zaznaczenie A–B (nie zmienia wykonanych wycięć)"))
        self.btn_clear_selection.clicked.connect(self._on_clear_selection)
        self.btn_clear_selection.setEnabled(False)

        self.btn_clear_cuts = QPushButton(tr("Wyczyść wycięcia"))
        self.btn_clear_cuts.setFixedHeight(26)
        self.btn_clear_cuts.setToolTip(tr("Przywróć wszystkie wycięte fragmenty (cała oryginalna oś czasu)"))
        self.btn_clear_cuts.clicked.connect(self._on_clear_cuts)
        self.btn_clear_cuts.setEnabled(False)

        for w in (self.btn_in, self.btn_in_prev, self.btn_in_next, self.lbl_in):
            row.addWidget(w)
        row.addSpacing(10)
        for w in (self.btn_out, self.btn_out_prev, self.btn_out_next, self.lbl_out):
            row.addWidget(w)
        row.addSpacing(6)
        row.addWidget(self.lbl_range_len, 1)
        row.addWidget(self.btn_clear_selection)
        for w in (self.btn_cut_range, self.btn_undo_cut, self.btn_redo_cut):
            row2.addWidget(w)
        row2.addSpacing(6)
        row2.addWidget(self.lbl_cuts, 1)
        row2.addWidget(self.btn_clear_cuts)
        return bar



    # ═════════════════════════════════════════════════════════════════════

    # Sygnały

    # ═════════════════════════════════════════════════════════════════════



    def _connect_signals(self) -> None:

        s = self.signals

        s.sig_progress.connect(self._on_progress)

        s.sig_render_progress.connect(self._on_render_progress)

        s.sig_render_state.connect(self._on_render_state)

        s.sig_export_preview_ready.connect(self._on_export_preview_ready)

        s.sig_render_finished.connect(self._on_finished)

        s.sig_export_path_warning.connect(self._on_export_path_warning)

        s.sig_render_stopped.connect(self._on_stopped)

        s.sig_error.connect(self._on_error)

        typed_error_signal = getattr(s, "sig_render_error", None)

        if typed_error_signal is not None:

            typed_error_signal.connect(self._on_render_error_payload)

        s.sig_video_duration_ready.connect(self._on_video_duration_ready)

        s.sig_cut_regions_changed.connect(self._on_cuts_changed)

        s.sig_amd_decode_mode_restored.connect(self._on_amd_decode_mode_restored)

        s.sig_amd_codec_restored.connect(self._on_amd_codec_restored)

        s.sig_amd_encoder_quality_restored.connect(self._on_amd_encoder_quality_restored)

        s.sig_amd_hdr_mode_restored.connect(self._on_amd_hdr_mode_restored)

        s.sig_source_color_ready.connect(self._on_source_color_ready)

        s.sig_default_export_name_ready.connect(self._on_default_export_name_ready)

        s.sig_video_info_ready.connect(self._on_video_info_ready)



    def _on_video_info_ready(self, info: str) -> None:

        """Apply the source-resolution part of the capability gate."""

        match = re.match(r"\s*(\d+)x(\d+)\b", str(info or ""))

        if match:

            self._source_dimensions = (int(match.group(1)), int(match.group(2)))

            if hasattr(self, "_update_backend_visibility"):

                self._update_backend_visibility()



    def _show_nonmodal_notice(self, title: str, message: str, icon=None, timeout_ms: int = 20000) -> None:
        from PySide6.QtCore import QTimer, Qt
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox(
            QMessageBox.Information if icon is None else icon,
            title,
            tr_text(str(message)),
            QMessageBox.Ok,
            self,
        )
        box.setAttribute(Qt.WA_DeleteOnClose, True)
        box.setModal(False)
        box.setWindowModality(Qt.NonModal)
        box.show()  # show(), not open()/exec(): avoids blocking queues, closeEvent, or offscreen loops
        if timeout_ms > 0:
            QTimer.singleShot(timeout_ms, box.close)

    def _on_export_path_warning(self, message: str) -> None:
        if getattr(self, "_active_queue_job_id", None) or getattr(self, "_current_render_queue_job_id", None):
            print(f"[EXPORT WARNING][queue-suppressed] {message}", flush=True)
            return
        from PySide6.QtWidgets import QMessageBox
        self._show_nonmodal_notice(tr("Domyślny folder eksportu"), str(message), icon=QMessageBox.Warning)



    def _connect_preview_signals(self) -> None:

        """Podłącz sygnały podglądu — tylko gdy zakładka posiada podgląd.



        W trybie współdzielonym sygnały podglądu podłącza MainWindow (raz).

        """

        s = self.signals

        s.sig_preview_frame_ready.connect(self.video_preview.on_frame_ready)

        s.sig_bboxes_ready.connect(self.video_preview.set_bboxes)

        s.sig_video_duration_ready.connect(self.video_preview.on_duration_ready)

        s.sig_seek_position.connect(self.video_preview._on_seek_position)



    def _on_export_target_changed(self) -> None:

        ctrl = getattr(self, "_controller", None)

        if ctrl is None or self._rendering or not getattr(ctrl, "project_ready", False):

            return

        if hasattr(ctrl, "_schedule_project_map_preparation"):

            ctrl._schedule_project_map_preparation(reason="export_target_change")

        elif hasattr(ctrl, "_trigger_map_background_prefetch"):

            ctrl._trigger_map_background_prefetch(reason="export_target_change")

        if hasattr(ctrl, "_notify_readiness_changed"):

            ctrl._notify_readiness_changed()

        try:

            self._update_export_readiness_ui()

        except Exception:

            pass



    def set_controller(self, controller: object) -> None:

        """Ustaw referencję do kontrolera (wywoływane z MainWindow)."""

        self._controller = controller

        self._gpu_capabilities = getattr(controller, "gpu_capabilities", None)

        if hasattr(self, "_update_backend_visibility"):

            self._update_backend_visibility()

        try:

            setattr(controller, "preview_diagnostics_provider", self.export_preview_diagnostics)

        except Exception:

            pass

        if self._owns_preview:

            self.video_preview.set_controller(controller)

        # Autoload kolejki eksportu przy starcie aplikacji (QUEUE_AUTOLOAD_ON_START=True)

        self._init_export_queue()

        try:

            self.signals.sig_project_load_state.connect(lambda _p: self._update_export_readiness_ui())

            self._update_export_readiness_ui()

        except Exception:

            pass



    # ═════════════════════════════════════════════════════════════════════

    # Zakres eksportu IN/OUT

    # ═════════════════════════════════════════════════════════════════════



    def _fmt_time(self, secs: float) -> str:

        if secs is None or not (0 <= secs <= 3600000):

            return "--:--"

        secs = max(0, int(secs))

        h = secs // 3600

        m = (secs % 3600) // 60

        s = secs % 60

        if h:

            return f"{h}:{m:02d}:{s:02d}"

        return f"{m:02d}:{s:02d}"



    def _get_fps(self) -> float:

        fps = 30.0

        if self._controller is not None:

            fps = float(getattr(self._controller, "fps", 30.0) or 30.0)

        return fps if fps > 0 else 30.0



    def _get_total_frames(self) -> int:

        fps = self._get_fps()

        dur = self._duration_s()

        return max(1, int(round(dur * fps)))



    def _duration_s(self) -> float:

        if self._controller is None:

            return 0.0

        return float(getattr(self._controller, "video_duration_s", 0.0) or 0.0)



    # Znaczniki A/B żyją na SKRÓCONEJ osi czasu (to, co widać na pasku):
    #   _in_frame / _out_frame — numer klatki na skróconej osi,
    #   _in_orig  / _out_orig  — ten sam punkt w ORYGINALNYM czasie projektu.
    # Zatwierdzone wycięcia przechowuje wyłącznie kontroler (CutMixin).

    def _cut_ranges(self):
        """Zatwierdzone wycięcia jako ``ExportRanges`` (jedno źródło prawdy)."""
        from src.export_ranges import ExportRanges
        ctrl = self._controller
        if ctrl is not None and hasattr(ctrl, "editor_cut_regions"):
            cuts = list(ctrl.editor_cut_regions())
        else:
            cuts = list(getattr(ctrl, "_cut_regions", None) or []) if ctrl is not None else []
        return ExportRanges.from_removed(cuts, self._duration_s() or None)

    def _effective_total_frames(self) -> int:
        """Liczba klatek filmu PO wycięciach (długość skróconej osi)."""
        ranges = self._cut_ranges()
        if ranges.is_empty or ranges.duration_s is None:
            return self._get_total_frames()
        return max(1, int(round(ranges.effective_duration_s() * self._get_fps())))

    def _current_effective_pos(self) -> float:
        """Aktualna pozycja podglądu na skróconej osi czasu."""
        return float(self.video_preview.seek_bar.get_position())

    def _current_orig_pos(self) -> float:
        """Aktualna pozycja podglądu w oryginalnym czasie projektu."""
        if self._duration_s() <= 0:
            return self._current_effective_pos()
        return self._cut_ranges().to_original(self._current_effective_pos())

    def _mark_orig(self, frame: int) -> float:
        fps = self._get_fps()
        if self._duration_s() <= 0:
            return frame / fps
        return self._cut_ranges().to_original(frame / fps)

    def _seek_to_mark(self, frame: int | None) -> None:
        """Pokaż klatkę znacznika (ostatnia klatka filmu, gdy znacznik stoi na końcu)."""
        if frame is None:
            return
        shown = min(int(frame), self._effective_total_frames() - 1)
        self.signals.sig_seek_changed.emit(self._mark_orig(max(0, shown)))

    def _on_set_in(self) -> None:
        """Znacznik A na aktualnej klatce — tylko zaznacza, niczego nie wycina."""
        if self._duration_s() <= 0:
            return
        frame = int(round(self._current_effective_pos() * self._get_fps()))
        self._in_frame = max(0, min(frame, self._effective_total_frames() - 1))
        if self._out_frame is not None and self._out_frame <= self._in_frame:
            # B przed A: zostaje nowy A, B do ponownego ustawienia.
            self._out_frame = None
            self._out_orig = None
        self._update_inout_labels()

    def _on_step_in(self, delta: int) -> None:
        """Krok klatkowy znacznika A w domenie całkowitej liczby klatek."""
        if self._duration_s() <= 0:
            return
        if self._in_frame is None:
            self._in_frame = int(round(self._current_effective_pos() * self._get_fps()))
        upper = (self._out_frame - 1) if self._out_frame is not None else self._effective_total_frames() - 1
        self._in_frame = max(0, min(self._in_frame + int(delta), max(0, upper)))
        self._update_inout_labels()
        self._seek_to_mark(self._in_frame)

    def _on_set_out(self) -> None:
        """Znacznik B na aktualnej klatce — tylko zaznacza, niczego nie wycina."""
        if self._duration_s() <= 0:
            return
        frame = int(round(self._current_effective_pos() * self._get_fps()))
        self._out_frame = max(0, min(frame, self._effective_total_frames()))
        if self._in_frame is not None and self._in_frame >= self._out_frame:
            # A za B: zostaje nowy B, A do ponownego ustawienia.
            self._in_frame = None
            self._in_orig = None
        self._update_inout_labels()

    def _on_step_out(self, delta: int) -> None:
        """Krok klatkowy znacznika B w domenie całkowitej liczby klatek."""
        if self._duration_s() <= 0:
            return
        if self._out_frame is None:
            self._out_frame = int(round(self._current_effective_pos() * self._get_fps()))
        lower = (self._in_frame + 1) if self._in_frame is not None else 1
        self._out_frame = min(self._effective_total_frames(), max(lower, self._out_frame + int(delta)))
        self._update_inout_labels()
        self._seek_to_mark(self._out_frame)

    def _has_valid_selection(self) -> bool:
        return (self._in_orig is not None and self._out_orig is not None
                and self._out_orig > self._in_orig)

    def _on_cut_range(self) -> None:
        """Usuń fragment A–B z logicznej osi czasu (źródłowe MP4 pozostaje nietknięte)."""
        ctrl = self._controller
        if ctrl is None or not hasattr(ctrl, "add_cut_region"):
            return
        if not self._has_valid_selection():
            self.lbl_cuts.setText(tr("Ustaw najpierw A i B"))
            return
        # Zakres w czasie oryginalnym obejmuje ewentualne wcześniejsze wycięcia
        # leżące między A i B; normalizacja scala je bez podwójnego odejmowania.
        a, b = float(self._in_orig), float(self._out_orig)
        self._clear_range()
        ctrl.add_cut_region(a, b)
        self._update_inout_labels()

    def _on_undo_cut(self) -> None:
        ctrl = self._controller
        if ctrl is not None and hasattr(ctrl, "undo_cut_region"):
            ctrl.undo_cut_region()
            self._update_inout_labels()

    def _on_redo_cut(self) -> None:
        ctrl = self._controller
        if ctrl is not None and hasattr(ctrl, "redo_cut_region"):
            ctrl.redo_cut_region()
            self._update_inout_labels()

    def _on_clear_cuts(self) -> None:
        """Przywróć całą oryginalną oś czasu (niezależne od zaznaczenia A–B)."""
        ctrl = self._controller
        if ctrl is not None and hasattr(ctrl, "clear_cut_regions"):
            ctrl.clear_cut_regions()
            self._update_inout_labels()

    def _clear_range(self) -> None:
        """Usuń zaznaczenie A–B. Nie dotyka zatwierdzonych wycięć."""
        self._in_orig = None
        self._out_orig = None
        self._in_frame = None
        self._out_frame = None
        self._update_inout_labels()

    def _on_clear_selection(self) -> None:
        self._clear_range()

    def _on_cuts_changed(self) -> None:
        """Oś czasu zmieniła długość: stare A/B wskazywałyby inne klatki, więc znikają."""
        self._clear_range()

    def apply_export_window(self, start_s: float, end_s: float) -> None:
        """Programowo ogranicz eksport do ``[start, end)`` czasu oryginalnego.

        Dla narzędzi/benchmarków (bez GUI): to zwykłe wycięcie początku i końca.
        """
        ctrl = self._controller
        if ctrl is None or not hasattr(ctrl, "add_cut_region"):
            return
        dur = self._duration_s()
        if hasattr(ctrl, "clear_cut_regions"):
            ctrl.clear_cut_regions()
        if start_s > 0:
            ctrl.add_cut_region(0.0, float(start_s))
        if dur > 0 and end_s < dur:
            ctrl.add_cut_region(float(end_s), dur)
        self._update_inout_labels()

    def _sync_seekbar_marks(self) -> None:
        """Pokaż znaczniki A/B na pasku przewijania (tylko w tej zakładce)."""
        sb = getattr(self.video_preview, "seek_bar", None)
        if sb is None or not hasattr(sb, "set_selection_marks"):
            return
        fps = self._get_fps()
        sb.set_selection_marks(
            None if self._in_frame is None else self._in_frame / fps,
            None if self._out_frame is None else self._out_frame / fps)

    def hideEvent(self, event) -> None:
        sb = getattr(self.video_preview, "seek_bar", None)
        if sb is not None and hasattr(sb, "set_export_marks_visible"):
            sb.set_export_marks_visible(False)
        super().hideEvent(event)

    def _update_inout_labels(self) -> None:
        fps = self._get_fps()
        # Czas oryginalny znaczników zawsze wynika z klatki na skróconej osi.
        if self._in_frame is not None:
            self._in_orig = self._mark_orig(self._in_frame)
        if self._out_frame is not None:
            self._out_orig = self._mark_orig(self._out_frame)
        self._sync_seekbar_marks()

        ctrl = self._controller
        ranges = self._cut_ranges()
        if hasattr(self, "lbl_cuts"):
            dur = self._duration_s()
            if not ranges.is_empty and dur > 0:
                self.lbl_cuts.setText(
                    tr('Długość: {0} · wycięto {1} ({2})', f'{self._fmt_time(ranges.effective_duration_s())}', f'{self._fmt_time(ranges.removed_duration_s)}', f'{len(ranges.removed)}'))
                self.lbl_cuts.setToolTip(tr("Wycięte fragmenty (czas oryginalny):\n") + "\n".join(
                    f"{self._fmt_time(a)} – {self._fmt_time(b)}" for a, b in ranges.removed))
            else:
                self.lbl_cuts.setText(tr('Długość: {0}', f'{self._fmt_time(dur)}') if dur > 0 else "")
                self.lbl_cuts.setToolTip("")
            self.btn_undo_cut.setEnabled(bool(ctrl is not None and hasattr(ctrl, "can_undo_cut") and ctrl.can_undo_cut()))
            self.btn_redo_cut.setEnabled(bool(ctrl is not None and hasattr(ctrl, "can_redo_cut") and ctrl.can_redo_cut()))
            self.btn_clear_cuts.setEnabled(not ranges.is_empty)
            self.btn_cut_range.setEnabled(self._in_frame is not None and self._out_frame is not None
                                          and self._out_frame > self._in_frame)
            self.btn_clear_selection.setEnabled(self._in_frame is not None or self._out_frame is not None)

        if self._in_frame is not None:
            self.lbl_in.setText(f"A: {self._fmt_time(self._in_frame / fps)}")
            self.lbl_in.setToolTip(
                tr('Znacznik A: {0} (klatka: {1}; czas źródłowy: {2})', f'{self._fmt_time(self._in_frame / fps)}', f'{self._in_frame}', f'{self._fmt_time(self._in_orig)}'))
        else:
            self.lbl_in.setText("A: --:--")
            self.lbl_in.setToolTip("")

        if self._out_frame is not None:
            self.lbl_out.setText(f"B: {self._fmt_time(self._out_frame / fps)}")
            self.lbl_out.setToolTip(
                tr('Znacznik B: {0} (klatka: {1}; czas źródłowy: {2})', f'{self._fmt_time(self._out_frame / fps)}', f'{self._out_frame}', f'{self._fmt_time(self._out_orig)}'))
        else:
            self.lbl_out.setText("B: --:--")
            self.lbl_out.setToolTip("")

        if self._in_frame is not None and self._out_frame is not None:
            self.lbl_range_len.setText(
                tr('Zaznaczenie: {0}', f'{self._fmt_time((self._out_frame - self._in_frame) / fps)}'))
        else:
            self.lbl_range_len.setText(tr("Zaznaczenie: --:--"))

    def _on_video_duration_ready(self, _duration: float) -> None:
        """Nowy film — nowa oś czasu: usuń zaznaczenie A–B."""
        self._clear_range()
        self._user_edited_output = False

    def _on_output_text_edited(self, _text: str) -> None:
        self._user_edited_output = True

    def _on_default_export_name_ready(self, filename: str) -> None:
        if not self._user_edited_output and filename:
            self.edit_output.setText(filename)

    def _ensure_range_applied(self) -> None:
        """Zgodność wsteczna: wycięcia są zatwierdzane od razu w kontrolerze.

        Zaznaczenie A–B nie ogranicza eksportu, więc przed eksportem nie ma
        czego dopisywać; eksport bierze dokładnie ``controller._cut_regions``.
        Jedyna praca: po zadaniu kolejki kontroler odzyskuje wycięcia edytora.
        """
        self._release_job_cuts_if_idle()



    # ═════════════════════════════════════════════════════════════════════

    # Eksport

    # ═════════════════════════════════════════════════════════════════════



    def _select_output(self) -> None:

        curr = self.edit_output.text().strip()

        if curr and os.path.isabs(curr):

            initial_path = curr

        else:

            name = os.path.basename(curr) if curr else "output_h265.mp4"

            try:

                initial_path = str(self.resolve_default_export_dir() / name)

            except RuntimeError:

                initial_path = name



        path, _ = QFileDialog.getSaveFileName(

            self, tr("Plik wyjściowy"), initial_path, tr("MP4 (*.mp4);;Wszystkie pliki (*.*)"),

        )

        if path:

            self._last_output_dir = os.path.dirname(path)

            self._user_edited_output = True

            self.edit_output.setText(path)



    def resolve_default_export_dir(self) -> Path:

        """Resolve the saved global export directory or first source directory."""

        return self._resolve_gui_export_path("output_h265.mp4").parent



    def _resolve_gui_export_path(

        self, output: str | Path, source_paths: list[str] | None = None

    ) -> Path:

        ctrl = self._controller

        sources = source_paths

        if sources is None:

            sources = list(getattr(ctrl, "video_paths", None) or []) if ctrl is not None else []

            if not sources and ctrl is not None and getattr(ctrl, "video_path", None):

                sources = [str(ctrl.video_path)]

        saved = load_default_export_dir()

        legacy = ""

        if saved is None and ctrl is not None:

            legacy = str(getattr(ctrl, "default_export_dir", "") or "")

            if not legacy:

                legacy = legacy_default_export_dir(

                    getattr(ctrl, "layout", None),

                    base_dir=getattr(ctrl, "base_dir", None) or Path(__file__).resolve().parents[4],

                )

        resolved = resolve_export_path(

            output,

            source_paths=sources or [],

            configured_dir=saved,

            legacy_dir=legacy,

            defer_remote_validation=True,

        )

        preferred = saved if saved is not None else legacy

        raw = Path(output).expanduser()

        if (

            preferred

            and not raw.is_absolute()

            and Path(preferred).is_absolute()

            and not requires_deferred_validation(preferred)

            and resolved.parent != Path(preferred)

        ):

            QMessageBox.warning(

                self,

                tr("Domyślny folder eksportu"),

                tr("Skonfigurowany folder jest niedostępny lub niezapisywalny. "

                "Eksport użyje katalogu pierwszego filmu źródłowego."),

            )

        return resolved



    def _log_preview_resource_snapshot(self, label: str) -> None:

        """Emit one process/resource snapshot for Preview lifecycle forensics."""

        with self._preview_lock:

            if label in self._preview_snapshot_labels:

                return

            self._preview_snapshot_labels.add(label)

            stop_event = self._preview_stop_event

            worker = self._preview_worker_thread

            pending = self._preview_pending_ts

            decode_active = self._preview_decode_active

            preview_generation = self._preview_generation_id

            request_seq = self._preview_request_seq

        try:

            import psutil

            proc = psutil.Process(os.getpid())

            mem = proc.memory_info()

            private_bytes = getattr(mem, "private", None)

            children = proc.children(recursive=True)

            child_rows = []

            for child in children:

                try:

                    cmd = " ".join(child.cmdline())

                except Exception:

                    cmd = ""

                name = (child.name() or "").lower()

                if "ffmpeg" in name or "ffmpeg" in cmd.lower():

                    child_rows.append({"pid": child.pid, "alive": child.is_running()})

            handle_count = getattr(proc, "num_handles", lambda: None)()

            rss = int(mem.rss)

            commit = int(private_bytes if private_bytes is not None else mem.vms)

            thread_count = int(proc.num_threads())

        except Exception:

            # psutil is optional in the production install.  Keep the

            # snapshot useful on a bare Windows/Python environment too.

            rss = commit = handle_count = None

            child_rows = []

            thread_count = sum(1 for _ in threading.enumerate())

            try:

                import ctypes

                class _ProcessMemoryCounters(ctypes.Structure):

                    _fields_ = [

                        ("cb", ctypes.c_uint32),

                        ("PageFaultCount", ctypes.c_uint32),

                        ("PeakWorkingSetSize", ctypes.c_size_t),

                        ("WorkingSetSize", ctypes.c_size_t),

                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),

                        ("QuotaPagedPoolUsage", ctypes.c_size_t),

                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),

                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),

                        ("PagefileUsage", ctypes.c_size_t),

                        ("PeakPagefileUsage", ctypes.c_size_t),

                        ("PrivateUsage", ctypes.c_size_t),

                    ]

                counters = _ProcessMemoryCounters()

                counters.cb = ctypes.sizeof(counters)

                handle = ctypes.windll.kernel32.GetCurrentProcess()

                ctypes.windll.psapi.GetProcessMemoryInfo(

                    handle, ctypes.byref(counters), counters.cb,

                )

                rss = int(counters.WorkingSetSize)

                commit = int(counters.PrivateUsage)

                handles = ctypes.c_uint32()

                if ctypes.windll.kernel32.GetProcessHandleCount(handle, ctypes.byref(handles)):

                    handle_count = int(handles.value)

            except Exception:

                pass

            if not rss or not commit:

                try:

                    k32 = ctypes.windll.kernel32

                    if hasattr(k32, "K32GetProcessMemoryInfo"):

                        k32.K32GetProcessMemoryInfo(

                            handle, ctypes.byref(counters), counters.cb,

                        )

                        rss = int(counters.WorkingSetSize) or rss

                        commit = int(counters.PrivateUsage) or commit

                except Exception:

                    pass



        try:

            from src.video_helpers import _CV2_CAP_CACHE

            capture_cache = {

                "count": len(_CV2_CAP_CACHE),

                "paths": list(_CV2_CAP_CACHE.keys()),

            }

        except Exception:

            capture_cache = {"count": None, "paths": []}

        ctrl = self._controller

        mpv = getattr(ctrl, "mpv_player", None) if ctrl is not None else None

        media_player = getattr(ctrl, "media_player", None) if ctrl is not None else None

        holder = getattr(ctrl, "render_process_holder", {}) if ctrl is not None else {}

        process = holder.get("process") if isinstance(holder, dict) else None

        pump_keys = [str(k) for k in holder if "pump" in str(k).lower()] if isinstance(holder, dict) else []

        producer_keys = [str(k) for k in holder if "producer" in str(k).lower()] if isinstance(holder, dict) else []

        data = {

            "label": label,

            "pid": os.getpid(),

            "rss_bytes": rss,

            "private_or_commit_bytes": commit,

            "thread_count": thread_count,

            "preview_threads": [

                t.name for t in threading.enumerate()

                if t.name.startswith("SC_H-ExportPreview-")

            ],

            "ffmpeg_child_pids": child_rows,

            "opencv_decoder_cache": capture_cache,

            "opencv_active_decoders": decode_active,

            "mpv_state": {

                "exists": mpv is not None,

                "type": type(mpv).__name__ if mpv is not None else None,

            },

            "qmedia_state": {

                "exists": media_player is not None,

                "type": type(media_player).__name__ if media_player is not None else None,

                "state": str(media_player.playbackState()) if media_player is not None and hasattr(media_player, "playbackState") else None,

            },

            "d3d11_mf_preview_resources": 0 if self._export_preview_lightweight else "idle-player-owned",

            "open_handles": handle_count,

            "preview_generation_id": preview_generation,

            "render_generation_id": self._render_generation_id,

            "preview_stop_event": {"id": id(stop_event), "set": stop_event.is_set()},

            "render_cancel_event": {

                "id": id(getattr(ctrl, "render_cancel_event", None)),

                "set": bool(getattr(getattr(ctrl, "render_cancel_event", None), "is_set", lambda: False)()),

            },

            "pending_timestamp": pending,

            "request_sequence": request_seq,

            "preview_worker": {

                "alive": bool(worker is not None and worker.is_alive()),

                "id": id(worker) if worker is not None else None,

            },

            "producer_state": {"holder_keys": producer_keys},

            "pump_state": {"holder_keys": pump_keys},

            "ffmpeg_render_state": {

                "pid": getattr(process, "pid", None),

                "alive": bool(process is not None and process.poll() is None),

            },

        }

        print("[PREVIEW RESOURCE SNAPSHOT]", flush=True)

        print(json.dumps(data, sort_keys=True, default=str), flush=True)



    def _build_options_from_gui(self) -> dict:

        """Zbierz bieżące opcje renderowania z kontrolek GUI."""

        ctrl = getattr(self, "_controller", None)

        sources = [str(p) for p in (getattr(ctrl, "video_paths", None) or [])] if ctrl is not None else []

        if not sources and ctrl is not None and getattr(ctrl, "video_path", None):

            sources = [str(ctrl.video_path)]

        opts = {

            "encoder": self.cmb_encoder.currentText(),

            "render_mode": self.cmb_render_mode.currentData() or "gpu",

            "resolution": self.cmb_resolution.currentText(),

            "rotation": self.cmb_rotation.currentText(),

            "update_rate": self.cmb_update_rate.currentText(),

            "hud_resolution_scale": self.cmb_hud_resolution.currentText(),

            "amd_decode_mode": self.cmb_amd_decode.currentData() or "gpu",

            "amd_codec": self.cmb_amd_codec.currentData() or "hevc",

            "amd_encoder_quality": self.cmb_amd_quality.currentData() or "BALANCED",

            # ETAP 5Z.2: tryb HDR zamrażany w opcjach zadania (kolejka nie czyta ustawień globalnych).

            "amd_hdr_mode": self.cmb_hdr_mode.currentData() or "preserve_hlg",

            "bitrate": self.edit_bitrate.text().strip(),

            "cpu_profile": self.cmb_cpu_profile.currentData() or "balanced",

            "cpu_rate_mode": self.cmb_cpu_rate_mode.currentData() or "abr",

            "output": self.edit_output.text().strip(),

            "nvidia_backend": self.cmb_nvidia_backend.currentData() or "legacy_cuda",

            "nvidia_codec": self.cmb_nvidia_codec.currentData() or self.cmb_nvidia_codec.currentText(),

            "nvidia_quality": self.cmb_nvidia_quality.currentData() or self.cmb_nvidia_quality.currentText() or "P3",

            "intel_codec": self.cmb_intel_codec.currentData() or "",

            "generic_adapter": (
                (self.cmb_generic_adapter.currentData() or "auto")
                if hasattr(self, "cmb_generic_adapter") and self.cmb_generic_adapter.count() > 0
                else "auto"
            ),

            "generic_adapter_label": (
                (self.cmb_generic_adapter.currentText() or "Auto")
                if hasattr(self, "cmb_generic_adapter") and self.cmb_generic_adapter.count() > 0
                else "Auto"
            ),

            "encoder_profile": (

                (self.cmb_cpu_profile.currentData() if ((self.cmb_encoder.currentText() or "").strip().lower() == "cpu" and hasattr(self, "cmb_cpu_profile")) else

                 self.cmb_generic_profile.currentData() if ((self.cmb_encoder.currentText() or "").strip().lower() == "generic" and hasattr(self, "cmb_generic_profile")) else

                 self.cmb_encoder_profile.currentData())

                if hasattr(self, "cmb_encoder_profile")

                else "balanced"

            ) or "balanced",

            "preserve_original_gpmf": self.chk_original_gpmf.isChecked(),

            "hud_preview": self.chk_hud_preview.isChecked(),

            "_gui_hud_preview_checkbox": self.chk_hud_preview.isChecked(),

            "qp_analysis_after_export": bool(self.chk_qp_analysis.isChecked()),

        }

        if sources:

            opts["video_paths"] = sources

            opts["video_path"] = sources[0]

        return opts



    def _on_render(self) -> None:

        try:

            from src.startup_timeline import StartupTimelineTracker

            _tracker = StartupTimelineTracker.get_instance()

            _tracker.mark_event("GUI Render clicked")

            _tracker.start_stage("GUI dispatch")

        except Exception:

            pass

        if self._rendering or self._cancelling:

            return

        ctrl = getattr(self, "_controller", None)

        sources = list(getattr(ctrl, "video_paths", None) or []) if ctrl is not None else []

        if not sources and ctrl is not None and getattr(ctrl, "video_path", None):

            sources = [str(ctrl.video_path)]

        if not sources:

            QMessageBox.warning(self, tr("Eksport"), tr("Brak wczytanego pliku wideo. Wczytaj wideo przed rozpoczęciem eksportu."))

            return

        if not all(Path(p).is_file() for p in sources):

            missing = [p for p in sources if not Path(p).is_file()]

            QMessageBox.warning(self, tr("Eksport"), tr('Wskazany plik wideo nie istnieje:\n{0}', f'{missing[0]}'))

            return

        if ctrl is not None and getattr(ctrl, "_preview_telemetry_loading", False):

            QMessageBox.information(self, tr("Eksport"), tr("Trwa wczytywanie telemetrii w tle. Poczekaj na zakończenie analizy."))

            return

        # Prepare-on-load contract: Start only on a READY project.

        if getattr(self, "_queue_wait", None):

            QMessageBox.information(self, tr("Eksport"), tr("Kolejka czeka na przygotowanie projektu. Poczekaj na jej start."))

            return

        state, reason = (ctrl.export_readiness_state()

                         if ctrl is not None and hasattr(ctrl, "export_readiness_state") else ("ready", ""))

        if state == "failed":

            print(f"[PREPARE CONTRACT] Start refused state={state}: {reason}", flush=True)

            QMessageBox.information(

                self, tr("Eksport"), tr('Projekt nie jest gotowy do eksportu: {0}. Eksport wymaga poprawnie przygotowanych danych.', f'{tr_text(str(reason))}'))

            return

        elif state == "preparing":

            print(f"[PREPARE CONTRACT] Direct export requested while preparing: {reason}; pipeline will await READY asynchronously", flush=True)

        options = self._build_options_from_gui()

        raw_output = str(options.get("output") or "output_h265.mp4")

        try:

            output_path = self._resolve_gui_export_path(raw_output)

        except RuntimeError as exc:

            QMessageBox.warning(self, tr("Eksport"), tr_text(str(exc)))

            return

        deferred_target = requires_deferred_validation(output_path.parent)

        if deferred_target:

            answer = QMessageBox.question(

                self,

                tr("Eksport do dysku zewnętrznego lub sieciowego"),

                tr("Czy potwierdzasz zapis pod wskazaną ścieżką? Jeśli plik już istnieje, "

                "render może go zastąpić."),

                QMessageBox.Yes | QMessageBox.No,

                QMessageBox.No,

            )

            if answer != QMessageBox.Yes:

                return

        elif output_path.exists():

            answer = QMessageBox.question(

                self,

                tr("Plik już istnieje"),

                tr('Plik już istnieje:\n{0}\n\nCzy chcesz go nadpisać?', f'{output_path}'),

                QMessageBox.Yes | QMessageBox.No,

                QMessageBox.No,

            )

            if answer != QMessageBox.Yes:

                return

        options["_render_output_raw"] = raw_output

        options["_resolved_output_path"] = str(output_path)

        options["output"] = str(output_path)

        if not Path(raw_output).expanduser().is_absolute() and deferred_target:

            ctrl = self._controller

            sources = list(getattr(ctrl, "video_paths", None) or []) if ctrl is not None else []

            if not sources and ctrl is not None and getattr(ctrl, "video_path", None):

                sources = [str(ctrl.video_path)]

            if sources:

                options["_fallback_output_path"] = str(

                    Path(sources[0]).expanduser().parent / Path(raw_output).expanduser()

                )

        self._start_render(options, job=None)



    def _start_export_preview_generation(self) -> None:

        """Create a completely fresh Preview generation for one render."""

        with self._preview_lock:

            self._preview_stop_event = threading.Event()

            self._preview_generation_id += 1

            self._preview_pending_ts = None

            self._preview_request_seq += 1

            self._preview_worker_active = False

            self._preview_busy = False

            self._preview_worker_thread = None

            self._preview_decode_active = 0

            self._gpu_tap_pending_payload = None

            self._gpu_tap_signal_pending = False

        self._preview_failed = False

        self._preview_fault_injected = False

        self._preview_update_times_ms = []

        self._preview_worker_starts = 0

        self._preview_resources_reported = False

        self._last_continuous_hevc_stats = {}

        self._preview_cached_video_frame = None

        self._preview_last_video_decode_ts = None

        self._preview_had_lifecycle = self.chk_hud_preview.isChecked()

        self._pending_hud_switch_log = False



    def _stop_export_preview(self, reason: str, *, wait: bool = True) -> None:

        """Stop Preview and release all resources owned by its generation."""

        channel = self._intel_preview_channel

        if channel is not None:

            if reason == "checkbox_off":

                channel.set_enabled(False)

            else:

                channel.close()

                self._intel_preview_channel = None

        nv_session = getattr(self, "_nvidia_cuda_preview_session", None)

        if nv_session is not None:

            if reason == "checkbox_off":

                nv_session.set_enabled(False)

            else:

                nv_session.close()

                self._nvidia_cuda_preview_session = None

        gen_session = getattr(self, "_generic_preview_session", None)

        if gen_session is not None:

            if reason == "checkbox_off":

                gen_session.set_enabled(False)

            else:

                gen_session.close()

                self._generic_preview_session = None

        cpu_tap = self._cpu_preview_tap

        if cpu_tap is not None:

            if reason == "checkbox_off":

                cpu_tap.set_enabled(False)

            else:

                cpu_tap.close()

                self._cpu_preview_tap = None

        with self._preview_lock:

            stop_event = self._preview_stop_event

            stop_event.set()

            self._preview_pending_ts = None

            self._preview_request_seq += 1

            worker = self._preview_worker_thread

        if (

            wait and worker is not None and worker is not threading.current_thread()

        ):

            worker.join(timeout=3.0)

        alive = bool(worker is not None and worker.is_alive())

        # The AMD export-preview path uses per-snapshot VideoCapture objects,

        # but idle preview may still have an older cached capture. Closing it

        # here makes Preview OFF a real teardown boundary.

        try:

            from src.video_helpers import clear_capture_cache

            clear_capture_cache()

        except Exception as exc:

            print(f"[PREVIEW RESOURCE RELEASE] reason={reason} error={exc}", flush=True)

        self._preview_cached_video_frame = None

        self._preview_last_video_decode_ts = None

        session = self._amd_export_preview_session

        if session is not None:

            try:

                session.stop(reason)

            except Exception as exc:

                print(f"[EXPORT PREVIEW FFMPEG ERROR] stop failed: {exc}", flush=True)

        with self._preview_lock:

            if self._preview_worker_thread is worker and not alive:

                self._preview_worker_thread = None

            self._preview_worker_active = alive

            self._preview_busy = alive

        gc.collect()

        print(

            f"[PREVIEW RESOURCE RELEASE] reason={reason} worker_alive={int(alive)}",

            flush=True,

        )



    def _on_preview_checkbox_changed(self, state: int) -> None:

        """Preview OFF is an explicit teardown, not merely a rate limiter."""

        channel = self._intel_preview_channel

        nv_session = getattr(self, "_nvidia_cuda_preview_session", None)

        gen_session = getattr(self, "_generic_preview_session", None)

        is_nv_native_dev = getattr(self, "_preview_device", "") == "NVIDIA native D3D11"

        cpu_tap = self._cpu_preview_tap

        if (channel is not None or nv_session is not None or gen_session is not None or cpu_tap is not None or is_nv_native_dev) and self._rendering:

            if gen_session is not None:

                gen_session.set_enabled(bool(state))

            if channel is not None:

                channel.set_enabled(bool(state))

            if nv_session is not None:

                nv_session.set_enabled(bool(state))

            if cpu_tap is not None:

                cpu_tap.set_enabled(bool(state))

            self._export_preview_gpu_tap = bool(state)

            self.hud_preview_label.setVisible(bool(state))

            self.preview_slot.setVisible(not bool(state))

            if not state:

                self.hud_preview_label.clear()

            return

        if bool(state):

            if self._rendering and self._preview_stop_event.is_set():

                self._start_export_preview_generation()

            return

        if self._preview_had_lifecycle or self._preview_worker_active:

            self._log_preview_resource_snapshot("D_after_preview_off")

        self._stop_export_preview("checkbox_off")



    def _on_cancel(self) -> None:

        if not self._rendering:
            # Anulowanie samej analizy QP: gotowy MP4 pozostaje nietknięty.
            direct_cancel = getattr(self, "_direct_qp_cancel", None)
            if direct_cancel is not None:
                direct_cancel.set()
                return
            if self._export_queue is not None and self._export_queue.cancel_qp_analysis():
                return

        if not self._rendering or self._cancelling:

            return

        # P1-B FIX: CANCELLING state. Do NOT call _end_render() here.

        # Wait for worker thread to confirm exit via sig_render_stopped / sig_error.

        self._cancelling = True

        self.btn_render.setEnabled(False)

        self.btn_cancel.setEnabled(False)

        current = self._render_state or RenderProgressState(

            generation_id=self._render_generation_id,

            state="cancelling",

            frame=0,

            total_frames=self._render_total,

            elapsed_s=time.monotonic() - self._render_start if self._render_start else 0.0,

        )

        self._on_render_state(replace(

            current,

            state="cancelling",

            cancel_requested=True,

        ))

        # The request carries the session identity; the legacy notification

        # remains for old observers but is not connected to the controller.

        self.signals.sig_render_cancel_requested.emit(

            RenderCancelRequest(

                generation_id=self._render_generation_id,

                reason=RenderCancelReason.USER_CANCEL,

                source="GUI_BUTTON",

            )

        )

        self.signals.sig_render_cancelled.emit()



    def _on_stopped(self) -> None:

        """Potwierdzenie zakończenia workera po anulowaniu -> powrót do IDLE."""

        if not self._rendering:

            return

        if self._render_state_enabled and not self._cancelling:

            return

        self._set_stats(

            self.progress.value(), self._render_total,

            time.monotonic() - self._render_start if self._render_start else 0.0,

            0.0, "Anulowano",

        )

        self._end_render()



    def _on_progress(self, _percent: int, _text: str) -> None:

        # Legacy progress_cb — NIE ustawia już tekstu statystyk.

        # Jedyny źródło tekstu to _set_stats (przez sig_render_progress);

        # ustawianie go tutaj dawało 2× setText na event (tekst eksportera

        # 1-liniowy + 6-liniowy format) → miganie QLabel / reflow layoutu.

        return



    def _on_render_state(self, snapshot: RenderProgressState) -> None:

        """Apply the one canonical export snapshot to this tab."""

        if not isinstance(snapshot, RenderProgressState):

            return

        if snapshot.generation_id != self._render_generation_id:

            return

        if (

            not self._rendering

            and not snapshot.completed

            and not snapshot.cancelled

            and not snapshot.failed

        ):

            return

        self._render_state = snapshot

        if snapshot.power_snapshot is not None:

            self._last_power_snapshot = snapshot.power_snapshot

        elif snapshot.completed or snapshot.cancelled or snapshot.failed:

            from src.monitoring.power_stats import freeze_power_stats

            self._last_power_snapshot = freeze_power_stats(

                getattr(self, "_power_monitor", None), partial=not snapshot.completed)

            self._power_monitor = None

        if getattr(snapshot, "cpu_power_snapshot", None) is not None:

            self._last_cpu_power_snapshot = snapshot.cpu_power_snapshot

        elif snapshot.completed or snapshot.cancelled or snapshot.failed:

            c_mon = getattr(self, "_cpu_power_monitor", None)

            if c_mon is not None and c_mon is not getattr(self, "_power_monitor", None):

                from src.monitoring.power_stats import freeze_power_stats

                self._last_cpu_power_snapshot = freeze_power_stats(c_mon, partial=not snapshot.completed)

            self._cpu_power_monitor = None

        if getattr(snapshot, "phase", "") in ("render", "finalize") and snapshot.total_frames:
            # P10.53B: a "prep" snapshot carries the preparation work units
            # (e.g. all HUD model frames) in total_frames, not export frames.
            self._render_total = max(self._render_total, int(snapshot.total_frames))

        if snapshot.global_percent > self._render_target:

            # 100% = wszystkie klatki zakodowane (także w trakcie finalizacji).
            self._render_target = min(100.0, snapshot.global_percent)

        is_indeterminate = getattr(snapshot, "progress_mode", "determinate") == "indeterminate"

        if is_indeterminate:

            if not getattr(self, "_is_indeterminate", False):

                self._is_indeterminate = True

                self.progress.setRange(0, 0)

        else:

            if getattr(self, "_is_indeterminate", False):

                self._is_indeterminate = False

                self.progress.setRange(0, 100)

                self.progress.setValue(int(round(self._render_display)))

            if snapshot.phase == "finalize" and self._render_target >= 100.0:
                # Every frame is encoded: finalization is shown at 100%, not while the bar animation catches up.
                self._render_display = 100.0
                self.progress.setValue(100)

        # Section 7: Routing postępu do kolejki z jedynego kanonicznego źródła (sig_render_state)

        if self._export_queue and getattr(self, "_active_queue_job_id", None):

            pct = max(0.0, min(1.0, snapshot.global_percent / 100.0))

            self._export_queue.notify_render_progress(

                self._active_queue_job_id, pct, phase=snapshot.phase or snapshot.state,

            )

        # The bar target, flags and queue above follow every snapshot; the text

        # (FPS, ETA, time, power) is re-laid out only when due or on a transition.

        if self._stats_throttle.ready(render_state_key(snapshot)):

            self._stats_pending = None

            self._show_render_state_stats(snapshot)

        else:

            self._stats_pending = snapshot

        if snapshot.completed:

            self._is_indeterminate = False

            self.progress.setRange(0, 100)

            self._render_target = 100.0

            self._render_display = 100.0

            self.progress.setValue(100)

            self._end_render()

        elif snapshot.cancelled or snapshot.failed:

            self._end_render()



    def _show_render_state_stats(self, snapshot: RenderProgressState) -> None:

        is_indeterminate = getattr(snapshot, "progress_mode", "determinate") == "indeterminate"

        if snapshot.completed:

            status = tr("Zakończono")

        elif snapshot.cancelled:

            status = tr("Anulowano")

        elif snapshot.failed:

            status = tr("Błąd")

        elif snapshot.cancel_requested:

            status = tr("Anulowanie...")

        elif snapshot.state == "finalizing" or snapshot.phase == "finalize":

            status = tr_text(snapshot.finalization_stage or "Finalizacja...")

        elif snapshot.state == "preparing" or snapshot.phase == "prep":

            status = tr_text(snapshot.prep_label or "Przygotowywanie HUD...")

        elif snapshot.total_frames > 0 and snapshot.frame >= snapshot.total_frames:

            status = tr_text(snapshot.finalization_stage or "Finalizacja...")

        else:

            status = tr("Eksportowanie...")

        if snapshot.state == "finalizing" or snapshot.phase == "finalize":

            text = format_render_progress_status(snapshot, tr)

            monitor = getattr(self, "_power_monitor", None)

            c_mon = getattr(self, "_cpu_power_monitor", None)

            p1 = self._format_monitor_power(monitor)

            p2 = self._format_monitor_power(c_mon) if c_mon is not monitor else ""

            power = "   |   ".join(p for p in (p1, p2) if p)

            self.lbl_stats.setText(text + (f"   |   {power}" if power else ""))

        else:

            eta = None if snapshot.eta_s is None else self._fmt_time(snapshot.eta_s)

            item_label = "HUD" if snapshot.state == "preparing" else tr("Frame")

            completed_val = snapshot.prep_done if snapshot.state == "preparing" and snapshot.prep_total > 0 else snapshot.frame

            total_val = snapshot.prep_total if snapshot.state == "preparing" and snapshot.prep_total > 0 else snapshot.total_frames



            # Only display rate-control / QP diagnostics when the backend explicitly
            # reports an active rate_control mode (e.g. AMD/NVIDIA Native VBR);
            # legacy/retired QP fields without rate_control stay hidden.
            has_rc = bool(str(getattr(snapshot, "rate_control", "") or "").strip())

            self._set_stats(

                completed_val, total_val, snapshot.elapsed_s,

                snapshot.fps, status, final_eta=eta,

                item_label=item_label,

                is_indeterminate=is_indeterminate,

                qp=snapshot.qp if has_rc else None,

                avg_qp=snapshot.avg_qp if has_rc else None,

                rate_text=(getattr(snapshot, "compression_text", "") or "") if has_rc else "",

                global_pct=snapshot.global_percent,

            )



    def _on_render_progress(self, completed: int, total: int, elapsed: float,

                            fps: float, hud_state) -> None:

        """Rzeczywisty progress pipeline'u (completed/total, nie timer).



        Obsługuje dwa kontrakty na tym samym sygnale:

        - raport fazy ({"phase": "prep"|"finalize", "pct", "label"}) — mapowany

          na zakres wspólnego paska (Przygotowywanie HUD / Finalizacja);

        - raport klatki (completed/total, {"frame","ts"}) — mapowany na zakres

          10..98% wspólnego paska.

        """

        if self._cancelling and not (

            isinstance(hud_state, dict) and hud_state.get("phase") == "finalize"

        ):

            return



        # Faza finalizacji (opróżnianie klatek, zamykanie enkodera, zapis MP4, postprocess)

        if self._render_state_enabled:

            if (

                hud_state is not None

                and isinstance(hud_state, dict)

                and "ts" in hud_state

                and self.chk_hud_preview.isChecked()

            ):

                self._hud_ts = hud_state.get("ts")

                now = time.monotonic()

                if now - self._last_preview_time >= self._EXPORT_PREVIEW_INTERVAL_S:

                    self._last_preview_time = now

                    self._trigger_async_preview(self._hud_ts)

            return



        if hud_state is not None and isinstance(hud_state, dict) and hud_state.get("phase") == "finalize":

            if not self._in_finalize:

                self._in_finalize = True

                self._finalize_start_mono = time.monotonic()

            self._finalize_stage = str(hud_state.get("finalize_stage", hud_state.get("label", "Finalizacja: zapis MP4")))

            self._finalize_drain_pct = hud_state.get("drain_pct")

            self._finalize_file_size = int(hud_state.get("file_size_bytes", 0) or 0)

            self._finalize_write_speed = float(hud_state.get("write_speed_mbps", 0.0) or 0.0)

            self._finalize_stall_warning = bool(hud_state.get("stall_warning", False))

            self._finalize_stall_seconds = int(hud_state.get("stall_seconds", 0) or 0)



            if "global_pct" in hud_state:

                overall = max(self._render_target, float(hud_state.get("global_pct", 0.0)))

            elif self._finalize_drain_pct is not None:

                overall = 95.0 + (max(0.0, min(100.0, float(self._finalize_drain_pct))) / 100.0) * 3.0

            else:

                overall = max(self._render_target, 98.0)

            self._render_target = min(99.9, overall)

            self._update_finalize_status_label()

            return



        if hud_state is not None and isinstance(hud_state, dict) and "global_pct" in hud_state:

            overall = max(self._render_target, float(hud_state.get("global_pct", 0.0)))

            self._render_target = min(99.9, overall)

            phase = hud_state.get("phase")

            status = tr_text(str(hud_state.get("label", "Renderowanie...")))

            if phase == "render":

                self._render_total = total or self._render_total

                item_label = tr("Frame")

            else:

                completed = hud_state.get("work_done", completed)

                total = hud_state.get("work_total", total)

                item_label = "HUD"



            self._set_stats(

                completed, total, elapsed, fps, status,

                item_label=item_label,



            )

            if phase == "render" and "ts" in hud_state and self.chk_hud_preview.isChecked():

                self._hud_ts = hud_state.get("ts")

                now = time.monotonic()

                if now - self._last_preview_time >= self._EXPORT_PREVIEW_INTERVAL_S:

                    self._last_preview_time = now

                    self._trigger_async_preview(self._hud_ts)

            return

        if hud_state is not None and isinstance(hud_state, dict) and "phase" in hud_state:

            self._on_render_phase(hud_state, elapsed)

            return



        if total > 0:

            self._render_total = total

        total = self._render_total or total or 1

        frac = min(1.0, completed / total)

        overall = self._RENDER_START + frac * (self._RENDER_END - self._RENDER_START)

        if completed >= total:

            # Wszystkie klatki wypisane — finalizacja (mux/flush) jeszcze trwa

            overall = min(overall, self._RENDER_END)

            status = tr("Finalizacja...")

        else:

            status = tr("Renderowanie...")

        # Nigdy nie cofaj paska

        if overall > self._render_target:

            self._render_target = overall





        self._set_stats(completed, total, elapsed, fps, status)



        # HUD Preview — latest-state, tylko dla raportów klatek (mają "ts")

        if hud_state is not None and isinstance(hud_state, dict) and "ts" in hud_state and self.chk_hud_preview.isChecked():

            self._hud_ts = hud_state.get("ts")

            now = time.monotonic()

            if now - self._last_preview_time >= self._EXPORT_PREVIEW_INTERVAL_S:

                self._last_preview_time = now

                self._trigger_async_preview(self._hud_ts)



    def _update_finalize_status_label(self) -> None:

        """Sformatuj czytelny status finalizacji bez fałszywego ETA, z timerem i rozmiarem/MB/s."""

        if not self._in_finalize:

            return

        now = time.monotonic()

        elapsed_s = max(0.0, (now - self._finalize_start_mono) if self._finalize_start_mono is not None else 0.0)

        time_txt = self._fmt_time(elapsed_s)



        sz = self._finalize_file_size

        if sz >= 1024 * 1024 * 1024:

            size_txt = f"{sz / (1024.0 ** 3):.1f} GB"

        elif sz >= 1024 * 1024:

            size_txt = f"{sz / (1024.0 ** 2):.1f} MB"

        elif sz > 0:

            size_txt = f"{sz / 1024.0:.0f} KB"

        else:

            size_txt = "-- GB"



        speed_txt = f"{self._finalize_write_speed:.0f} MB/s"



        if self._finalize_stall_warning:

            text = (

                tr('Finalizacja trwa — brak postępu zapisu od {0} s   |   {1}   |   {2}   |   {3}', f'{self._finalize_stall_seconds}', f'{time_txt}', f'{size_txt}', f'{speed_txt}')

            )

        elif self._finalize_drain_pct is not None or "opróżnianie" in (self._finalize_stage or ""):

            drain_txt = f"{self._finalize_drain_pct:.0f}%" if self._finalize_drain_pct is not None else "--"

            text = tr('Finalizacja: klatki {0}   |   {1}   |   {2}', f'{drain_txt}', f'{time_txt}', f'{size_txt}')

        else:

            stage_name = tr_text(self._finalize_stage or "Finalizacja: zapis MP4")

            text = f"{stage_name}   |   {time_txt}   |   {size_txt}   |   {speed_txt}"



        monitor = getattr(self, "_power_monitor", None)

        c_mon = getattr(self, "_cpu_power_monitor", None)

        p1 = self._format_monitor_power(monitor)

        p2 = self._format_monitor_power(c_mon) if c_mon is not monitor else ""

        power = "   |   ".join(p for p in (p1, p2) if p)

        self.lbl_stats.setText(text + (f"   |   {power}" if power else ""))



    def _on_render_phase(self, hud_state: dict, elapsed: float) -> None:

        """Raport fazy eksportu (prep/finalize) — mapowany na wspólny pasek."""

        phase = hud_state.get("phase", "")

        pct = max(0.0, min(1.0, float(hud_state.get("pct", 0.0) or 0.0)))

        label = tr_text(str(hud_state.get("label", "") or "Renderowanie..."))

        if phase == "prep":

            if "global_pct" in hud_state:

                overall = float(hud_state.get("global_pct"))

            else:

                overall = self._HUD_PREP_START + pct * (self._HUD_PREP_END - self._HUD_PREP_START)

            work_done = int(hud_state.get("work_done", 0))

            work_total = int(hud_state.get("work_total", 0))

            item_label = "HUD"

            completed = work_done

            total = work_total

        elif phase == "finalize":

            if "global_pct" in hud_state:

                overall = float(hud_state.get("global_pct"))

            else:

                overall = self._FINALIZE_START + pct * (self._FINALIZE_END - self._FINALIZE_START)

            item_label = tr("Frame")

            completed = 0

            total = 0

        else:

            return

        if overall > self._render_target:

            self._render_target = overall

        self._set_stats(completed, total, elapsed, 0.0, label, item_label=item_label)



    def _render_tick(self) -> None:

        """Płynna animacja wspólnego paska postępu eksportu oraz timer finalizacji."""

        if not self._rendering:

            self._render_timer.stop()

            return

        delta = self._render_target - self._render_display

        if delta <= 0.2:

            self._render_display = self._render_target

        else:

            self._render_display += max(delta * 0.5, 0.8)

            if self._render_display > self._render_target:

                self._render_display = self._render_target

        if not getattr(self, "_is_indeterminate", False):

            self.progress.setValue(int(round(self._render_display)))

        pending = self._stats_pending

        if pending is not None and self._stats_throttle.ready(render_state_key(pending)):

            self._stats_pending = None

            self._show_render_state_stats(pending)

        # Niezależny timer finalizacji co 1 s w GUI

        if self._in_finalize and self._finalize_start_mono is not None:

            sec = int(time.monotonic() - self._finalize_start_mono)

            if sec != self._last_finalize_tick_sec:

                self._last_finalize_tick_sec = sec

                self._update_finalize_status_label()



    @staticmethod
    def _format_monitor_power(monitor) -> str:
        """Format live monitor status with GUI localization, tolerant of 0-arg test mocks."""
        if monitor is None:
            return ""
        try:
            return tr_text(monitor.format_status(translate=tr))
        except TypeError:
            return tr_text(monitor.format_status())

    def _set_stats(self, completed: int, total: int, elapsed: float, fps: float,

                   status: str, final_eta: str | None = None,

                   item_label: str | None = None, is_indeterminate: bool = False,

                   qp: float | None = None, avg_qp: float | None = None,

                   is_cqp: bool = False, global_pct: float | None = None,

                   is_av1: bool = False, quant_metric: str = "",

                   rate_text: str = "") -> None:

        """Render timing/progress; deprecated quantizer kwargs are ignored."""

        if item_label is None:

            item_label = tr("Frame")

        total = max(total, 0)

        if not is_indeterminate and total and completed >= 0:

            if global_pct is not None and global_pct > 0:

                pct = global_pct

            else:

                pct = (completed / total) * 100.0

            frame_txt = f"{completed} / {total}"

            pct_txt = f"{pct:.1f}%"

        elif is_indeterminate and total:

            frame_txt = f"{completed} / {total}"

            pct_txt = "--"

        else:

            frame_txt = "--"

            pct_txt = "--"

        if final_eta is not None and not is_indeterminate:

            eta_txt = final_eta

        elif not is_indeterminate and fps > 0.05 and total and 0 <= completed < total:

            eta = (total - completed) / fps

            eta_txt = self._fmt_time(eta) if eta <= 360000 else "--:--"

        else:

            eta_txt = "--:--"

        elapsed_txt = self._fmt_time(elapsed) if (elapsed is not None and 0 < elapsed <= 3600000) else "--:--"

        fps_txt = f"{fps:.1f}" if (fps > 0.05 and not is_indeterminate) else "--"

        qp_part = ""

        if rate_text:

            qp_part = f"   |   {rate_text}"

        elif qp is not None and float(qp) > 0.0:

            qp_part = f"   |   QP: {float(qp):.1f}"

        elif avg_qp is not None and float(avg_qp) > 0.0:

            qp_part = f"   |   QP avg: {float(avg_qp):.1f}"

        # Jedna linia — bez newline, bez łamania; stała wysokość labela

        # (Fixed + wordWrap=False) → brak przeskakiwania layoutu.

        from src.monitoring.power_stats import format_power_pair

        p_mon = getattr(self, "_power_monitor", None)

        c_mon = getattr(self, "_cpu_power_monitor", None)

        saved_power = getattr(self, "_last_power_snapshot", None)

        saved_cpu_power = getattr(self, "_last_cpu_power_snapshot", None)

        if saved_power is not None:

            p_txt = format_power_pair(saved_power, saved_cpu_power, compact=True, separator="   |   ", translate=tr)

            tip_txt = format_power_pair(saved_power, saved_cpu_power, compact=False, separator="\n", translate=tr)

        else:

            p1 = self._format_monitor_power(p_mon)

            p2 = self._format_monitor_power(c_mon) if c_mon is not p_mon else ""

            p_txt = "   |   ".join(p for p in (p1, p2) if p)

            tip_txt = "\n".join(p for p in (p1, p2) if p)

        if tip_txt != self.lbl_stats.toolTip():
            self.lbl_stats.setToolTip(tip_txt)

        power_part = f"   |   {p_txt}" if p_txt else ""

        hw_lbl = self._current_export_hw_label()
        hw_part = f"   |   {hw_lbl}" if hw_lbl else ""



        self.lbl_stats.setText(

            tr('{0}: {1}   |   {2}   |   FPS: {3}{4}{5}{6}   |   Czas: {7}   |   ETA: {8}   |   {9}', f'{item_label}', f'{frame_txt}', f'{pct_txt}', f'{fps_txt}', f'{qp_part}', f'{hw_part}', f'{power_part}', f'{elapsed_txt}', f'{eta_txt}', f'{status}')

        )



    def _on_finished(self, _stats: dict, output: str) -> None:

        if self._render_state_enabled:

            return



        _stats = dict(_stats or {})

        if getattr(self, "_last_power_snapshot", None) is None:

            from src.monitoring.power_stats import freeze_power_stats

            self._last_power_snapshot = freeze_power_stats(getattr(self, "_power_monitor", None))

            self._power_monitor = None

        if getattr(self, "_last_cpu_power_snapshot", None) is None:

            c_mon = getattr(self, "_cpu_power_monitor", None)

            if c_mon is not None and c_mon is not getattr(self, "_power_monitor", None):

                from src.monitoring.power_stats import freeze_power_stats

                self._last_cpu_power_snapshot = freeze_power_stats(c_mon)

            self._cpu_power_monitor = None

        is_queue_job = bool(

            getattr(self, "_active_queue_job_id", None)

            or getattr(self, "_current_render_queue_job_id", None)

            or (_stats and _stats.get("_queue_job_id"))

        )

        # P10.57D3: the worker's own job id/attempt win over the tab's current job,
        # so a late finish can never be booked onto the next queue job.
        q_job_id = (

            (_stats.get("_queue_job_id") if _stats else None)

            or getattr(self, "_active_queue_job_id", None)

            or getattr(self, "_current_render_queue_job_id", None)

        )

        q_attempt = (_stats.get("_queue_attempt") if _stats else None)

        if q_attempt is None and q_job_id and q_job_id == getattr(self, "_active_queue_job_id", None):

            q_attempt = getattr(self, "_active_queue_attempt", None)



        elapsed = time.monotonic() - self._render_start if self._render_start else 0.0

        avg_fps = (

            _stats.get("real_export_fps")

            or _stats.get("true_fps")

            or _stats.get("render_fps")

            or (self._render_total / elapsed if elapsed > 0 and self._render_total else 0.0)

        ) if _stats else (self._render_total / elapsed if elapsed > 0 and self._render_total else 0.0)



        if self._last_power_snapshot is None and getattr(self, "_power_monitor", None) is not None:

            from src.monitoring.power_stats import freeze_power_stats

            self._last_power_snapshot = freeze_power_stats(self._power_monitor)

            self._power_monitor = None

        if self._last_cpu_power_snapshot is None and getattr(self, "_cpu_power_monitor", None) is not None:

            from src.monitoring.power_stats import freeze_power_stats

            self._last_cpu_power_snapshot = freeze_power_stats(self._cpu_power_monitor)

            self._cpu_power_monitor = None

        if is_queue_job:

            # QUEUE JOB: ZERO POPUPS! Record isolated stats directly to the queue job.

            if q_job_id and self._export_queue:

                frame_render_s = _stats.get("frame_render_seconds", 0.0) if _stats else 0.0

                fin_s = _stats.get("finalization_seconds", 0.0) if _stats else 0.0

                eff_fps = _stats.get("user_effective_fps", 0.0) if _stats else 0.0

                from src.ffmpeg.export_stats import resolve_render_avg_qp

                qp_val = resolve_render_avg_qp(_stats, generation_id=getattr(self, "_render_generation_id", 0)) if _stats else None

                self._export_queue.notify_render_done(

                    q_job_id,

                    success=True,

                    output_path=output,

                    elapsed_s=elapsed,

                    average_fps=avg_fps,

                    average_qp=float(qp_val) if qp_val is not None else None,

                    codec=(
                        _stats.get("actual_encoder")
                        or _stats.get("codec", "")
                    ) if _stats else "",

                    actual_adapter=str(_stats.get("actual_adapter") or "") if _stats else "",

                    actual_encoder=str(_stats.get("actual_encoder") or "") if _stats else "",

                    frame_render_elapsed_s=frame_render_s,

                    finalization_elapsed_s=fin_s,

                    effective_fps=eff_fps,

                    power=self._last_power_snapshot,

                    cpu_power=getattr(self, "_last_cpu_power_snapshot", None),

                    **_queue_attempt_kw(q_attempt),

                )

                from src.gui.export_queue import ExportQueue

                print(f"[QUEUE DIAG] QUEUE_PROGRESS_UPDATE={ExportQueue.get_queue_progress_update_count()}", flush=True)

                print(f"[QUEUE DIAG] QUEUE_GUI_REFRESH={ExportQueue.get_queue_gui_refresh_count()}", flush=True)

            self._current_render_queue_job_id = None

            if not self._rendering:

                return

            self._end_render()

            return



        # DIRECT / SINGLE EXPORT:

        self._current_render_queue_job_id = None

        if not self._rendering:

            if self._render_state is not None and self._render_state.completed:

                if getattr(self, "_direct_qp_requested", False):

                    self._direct_qp_requested = False

                    self._start_direct_qp_analysis(output, (_stats or {}).get("_export_log_path", ""))

                self._show_export_finished_popup(_stats, output, elapsed)

            return

        # Koniec — dopiero teraz 100% i status "Gotowe"

        self._is_indeterminate = False

        self.progress.setRange(0, 100)

        self._render_target = 100.0

        self._render_display = 100.0

        self._render_timer.stop()

        self.progress.setValue(100)





        qp_fin = _stats.get("avg_qp") if _stats else None
        is_av1_fin = "av1" in str((_stats or {}).get("actual_encoder") or (_stats or {}).get("codec") or "").lower()
        qp_fin_val = float(qp_fin) if (qp_fin is not None and not is_av1_fin and float(qp_fin) > 0.0) else None

        hw_lbl = self._format_hw_summary_label(
            _stats.get("actual_adapter") if _stats else "",
            _stats.get("actual_encoder") if _stats else "",
        )
        if hw_lbl:
            self._active_export_hw_label = hw_lbl

        self._set_stats(self._render_total, self._render_total, elapsed, avg_fps,

                        tr("Zakończono"), final_eta="00:00", qp=qp_fin_val)

        self._end_render()

        if getattr(self, "_direct_qp_requested", False):

            self._direct_qp_requested = False

            self._start_direct_qp_analysis(output, (_stats or {}).get("_export_log_path", ""))

        self._show_export_finished_popup(_stats, output, elapsed)



    def _show_export_finished_popup(self, stats: dict, output: str, elapsed: float = 0.0) -> None:

        time_str = self._fmt_time(elapsed) if elapsed > 0 else "--:--"

        

        avg_fps = (
            stats.get("real_export_fps")
            or stats.get("true_fps")
            or stats.get("render_fps")
        )
        used_wall_fallback = False
        if not avg_fps and elapsed > 0 and self._render_total:
            avg_fps = self._render_total / elapsed
            used_wall_fallback = True
        fps_str = f"{avg_fps:.1f} FPS" if (avg_fps and avg_fps > 0) else tr("brak danych")

        self._last_export_fps = avg_fps or 0.0

        fps_label = tr("Średnia wydajność (całkowita)") if used_wall_fallback else tr("Średnia wydajność (potok)")
        extra_fps_lines = ""
        pipe_fps = stats.get("pipeline_fps") if stats else None
        if pipe_fps and pipe_fps > 0 and (not avg_fps or abs(float(pipe_fps) - float(avg_fps)) >= 0.5):
            extra_fps_lines += tr('\nAktywny potok klatek: {0} FPS', f'{float(pipe_fps):.1f}')
        eff_fps = stats.get("user_effective_fps") if stats else None
        if eff_fps and eff_fps > 0 and not used_wall_fallback and (not avg_fps or abs(float(eff_fps) - float(avg_fps)) >= 0.5):
            extra_fps_lines += tr('\nEfektywna sesji (całkowita): {0} FPS', f'{float(eff_fps):.1f}')

        from src.ffmpeg.export_stats import is_av1_quality_metric
        raw_popup_qp = stats.get("avg_qp") if stats else None
        show_popup_qp = (
            raw_popup_qp is not None
            and float(raw_popup_qp) > 0.0
            and not is_av1_quality_metric(stats)
        )
        quality_line = tr('\nŚrednie QP: {0}', f'{float(raw_popup_qp):.1f}') if show_popup_qp else ""

        from src.monitoring.power_stats import PowerSnapshot, format_power_pair

        power = getattr(self, "_last_power_snapshot", None) or PowerSnapshot()

        cpu_power = getattr(self, "_last_cpu_power_snapshot", None)

        power_text = format_power_pair(power, cpu_power, compact=False, separator="\n", translate=tr)

        power_line = f"\n{power_text}" if power_text else ""

        hw_adapter = str((stats or {}).get("actual_adapter") or "").strip()
        hw_encoder = str((stats or {}).get("actual_encoder") or "").strip()
        hw_line = ""
        if hw_adapter or hw_encoder:
            try:
                from src.ffmpeg.generic_d3d11 import format_adapter_display_name
                hw_adapter_disp = format_adapter_display_name(hw_adapter) if hw_adapter else ""
            except Exception:
                hw_adapter_disp = hw_adapter
            if hw_adapter_disp and hw_encoder:
                hw_line = "\n" + tr("GPU / Enkoder: {0} ({1})", hw_adapter_disp, hw_encoder)
            elif hw_adapter_disp:
                hw_line = "\n" + tr("GPU: {0}", hw_adapter_disp)
            else:
                hw_line = "\n" + tr("Enkoder: {0}", hw_encoder)

        msg = (

            tr('Plik zapisany:\n{0}\n\nCzas eksportu: {1}\n{2}: {3}{4}{5}{6}\n{7}\n', f'{output}', f'{time_str}', f'{fps_label}', f'{fps_str}', f'{extra_fps_lines}', f'{hw_line}', f'{quality_line}', f'{power_line}')

        )

        QMessageBox.information(self, tr("Eksport zakończony"), msg)



    def _on_error(self, msg: str) -> None:

        self._current_render_queue_job_id = None

        if self._render_state_enabled:

            return

        if not self._rendering:

            # Note: MainWindow._on_error odpowiada centralnie za prezentacje

            # okna dialogowego bledu. Brak duplikacji z poziomu RenderTab.

            return

        self._set_stats(

            self.progress.value(), self._render_total,

            time.monotonic() - self._render_start if self._render_start else 0.0,

            0.0, tr("Błąd: {0}", msg),

        )

        self._end_render()



    def _on_render_error_payload(self, error: object) -> None:

        """Retain the typed failure alongside the legacy user-facing string signal."""

        from src.ffmpeg.render_errors import RenderError



        if isinstance(error, dict):

            try:

                error = RenderError.from_dict(error)

            except Exception:

                return

        if isinstance(error, RenderError):

            self._last_render_error = error



    def _end_render(self) -> None:

        """Powrót do stanu idle po zakończeniu / anulowaniu / błędzie.

        P10.57D3: only after the whole GUI cleanup has finished does the tab tell the
        export queue it is idle again; the next queue job is dispatched after that ack
        (and after the render worker thread exited), never while _end_render runs.
        """

        self._in_end_render = True

        try:

            self._end_render_body()

        finally:

            self._in_end_render = False

        self._queue_host_settle()



    def _queue_host_settle(self) -> None:

        """GUI thread: confirm idleness for a finished queue attempt (P10.57D3)."""

        q = getattr(self, "_export_queue", None)

        if q is None or not hasattr(q, "slot_awaiting_host"):

            return

        if getattr(self, "_in_end_render", False) or self._rendering or self._cancelling:

            return

        pending = q.slot_awaiting_host()

        if pending is None:

            return

        job_id, attempt = pending

        wait = getattr(self, "_queue_wait", None)

        if wait and getattr(wait.get("job"), "job_id", None) == job_id and wait.get("attempt") in (None, attempt):

            self._queue_wait = None  # the waiting attempt is already terminal

        if getattr(self, "_active_queue_job_id", None) == job_id:

            return  # still owned by this tab (its _end_render has not run yet)

        q.notify_host_released(job_id, attempt)



    def _end_render_body(self) -> None:

        self._rendering = False

        self._cancelling = False

        p_mon = getattr(self, "_power_monitor", None)

        if p_mon is not None:

            if getattr(self, "_last_power_snapshot", None) is None:

                from src.monitoring.power_stats import freeze_power_stats

                self._last_power_snapshot = freeze_power_stats(p_mon, partial=True)

            self._power_monitor = None

        c_mon = getattr(self, "_cpu_power_monitor", None)

        if c_mon is not None:

            if getattr(self, "_last_cpu_power_snapshot", None) is None and c_mon is not p_mon:

                from src.monitoring.power_stats import freeze_power_stats

                self._last_cpu_power_snapshot = freeze_power_stats(c_mon, partial=True)

            self._cpu_power_monitor = None

        active_q_job = getattr(self, "_active_queue_job_id", None)

        active_q_attempt = getattr(self, "_active_queue_attempt", None)

        self._active_queue_job_id = None

        self._active_queue_attempt = None

        if active_q_job:

            self._restore_gui_after_queue_job()

        # Po zadaniu (także z kolejki: sukces/błąd/anulowanie) kontroler wraca do

        # globalnego „Pomiń pauzy”; następne zadanie przywróci własny snapshot.

        self._restore_controller_global_preferences()

        if active_q_job and self._export_queue:

            is_success = bool(self._render_state and self._render_state.completed and not self._render_state.failed)

            elapsed = (

                self._render_state.elapsed_s

                if (self._render_state and getattr(self._render_state, "elapsed_s", 0.0) > 0)

                else (time.monotonic() - self._render_start if self._render_start else 0.0)

            )

            fps = getattr(self._render_state, "fps", 0.0) if self._render_state else 0.0

            ctrl = getattr(self, "_controller", None)
            holder = getattr(ctrl, "render_process_holder", None) if ctrl is not None else None
            act_adapter = str((holder or {}).get("actual_adapter") or "")
            act_encoder = str((holder or {}).get("actual_encoder") or "")

            self._export_queue.notify_render_done(

                active_q_job,

                success=is_success,

                cancelled=bool(self._render_state and self._render_state.cancelled) or self._cancelling,

                output_path=str(getattr(self._render_state, "output", "") or ""),

                elapsed_s=elapsed,

                average_fps=fps,

                codec=act_encoder,

                actual_adapter=act_adapter,

                actual_encoder=act_encoder,

                power=self._last_power_snapshot,

                cpu_power=getattr(self, "_last_cpu_power_snapshot", None),

                **_queue_attempt_kw(active_q_attempt),

            )

        self._stop_export_preview("render_end")

        self._log_export_preview_resources()

        self._render_state_enabled = False

        self._in_finalize = False

        self._finalize_start_mono = None

        self._last_finalize_tick_sec = -1

        self._render_timer.stop()

        self._stats_pending = None

        self._stats_throttle.reset()

        self._render_target = 0.0

        self._render_display = 0.0

        self.btn_render.setEnabled(True)

        self.btn_cancel.setEnabled(False)

        try:

            self._update_export_readiness_ui()

        except Exception:

            pass

        self._is_indeterminate = False

        self.progress.setRange(0, 100)

        self.progress.setVisible(False)

        self.hud_preview_label.clear()

        # Wróć do podglądu wideo (IN/OUT)

        self.hud_preview_label.setVisible(False)

        self.preview_slot.setVisible(True)

        self._update_preview_size()

        self._hud_ts = None

        self._last_preview_time = 0.0

        with self._preview_lock:

            self._preview_pending_ts = None

            self._preview_request_seq += 1

            self._gpu_tap_pending_payload = None

            self._gpu_tap_signal_pending = False

        self._export_preview_native = False

        self._export_preview_hevc = False

        self._export_preview_gpu_tap = False

        self._amd_export_preview_session = None

        self._export_preview_lightweight = False

        hud = getattr(self.video_preview, "hud_overlay", None)

        if hud is not None:

            hud.set_hud_pixmap(None)

            hud.hide()

        # Repaint the ordinary idle preview/HUD at its existing position;

        # this does not reload or decode another video stream.

        ctrl = self._controller

        if ctrl is not None and hasattr(ctrl, "_render_preview"):

            try:

                ctrl._render_preview(getattr(self.video_preview, "last_preview_ts", 0.0))

            except TypeError:

                try:

                    ctrl._render_preview()

                except Exception:

                    pass

            except Exception:

                pass



    def _update_preview_width(self) -> None:

        """Ustaw wspólny rozmiar podglądu 16:9 — spójny z ProjectTab, niezmienny przed/w trakcie/po eksporcie."""

        total_w = self.width()

        total_h = self.height()

        if total_w < 100 or total_h < 100:

            return

        right_hint_w = self.right_panel.minimumSizeHint().width() if hasattr(self, "right_panel") else 360

        scroll_widget = self._settings_scroll.widget() if hasattr(self, "_settings_scroll") else None

        group_min_w = (scroll_widget.minimumSizeHint().width() + 28) if scroll_widget is not None else 360

        min_right_w = min(max(376, right_hint_w, group_min_w), max(376, int(total_w * 0.44)))

        avail_preview_w = max(320, total_w - min_right_w - 16)

        avail_preview_h = max(160, total_h - 116)

        preview_w, preview_h = preview_aspect_size(avail_preview_h, total_w)

        if preview_w > avail_preview_w:

            preview_w = avail_preview_w

            preview_h = int(preview_w * 9.0 / 16.0)

        if preview_h > avail_preview_h:

            preview_h = avail_preview_h

            preview_w = int(preview_h * 16.0 / 9.0)

        self.left_panel.setFixedWidth(preview_w + 4)

        self.preview_slot.setFixedSize(preview_w, preview_h + 32)

        self.hud_preview_label.setFixedSize(preview_w, preview_h)



    def _update_preview_size(self) -> None:

        """Alias dla zachowania kompatybilności wstecznej."""

        self._update_preview_width()



    # -- Theme-aware colours: Windows light/dark follows the Qt palette; no restart, no re-init of the export --
    _QUEUE_ROLE = 0x0100 + 77

    def _set_queue_fg(self, item, hex_color: str) -> None:
        from src.gui.qt.theme_contrast import semantic
        from PySide6.QtGui import QPalette
        item.setData(self._QUEUE_ROLE, hex_color)
        item.setForeground(semantic(hex_color, self.palette(), QPalette.Base))

    def _apply_theme_colors(self, force: bool = False) -> None:
        """Re-derive text colours from the CURRENT palette (stats strip, progress bar, queue, helper texts)."""
        from PySide6.QtGui import QPalette
        from src.gui.qt.theme_contrast import is_dark, palette_signature, semantic, text_color
        pal = self.palette()
        sig = palette_signature(pal)
        if not force and sig == getattr(self, "_theme_sig", None):
            return
        self._theme_sig = sig
        dark = is_dark(pal)
        txt = text_color(pal).name()
        if hasattr(self, "lbl_stats"):
            self.lbl_stats.setStyleSheet(f"QLabel {{ color: {txt}; font-size: 12px; }}")
        muted = {"lbl_queue_status": ("#666", "font-size: 11px;"), "lbl_hdr_mode_desc": ("#888", ""), "lbl_range_len": ("#aaa", ""),
                 "lbl_qp_analysis": ("#666", "font-size: 11px;")}
        from src.gui.qt.theme_manager import current_palette
        theme = current_palette()
        if theme.is_dark:      # Ciemny: wspólny kolor drugorzędny SportCamEvaluator zamiast rozproszonych szarości
            muted = {k: (theme.muted, v[1]) for k, v in muted.items()}
        for name, (hex_color, extra) in muted.items():
            w = getattr(self, name, None)
            if w is not None:
                w.setStyleSheet(f"QLabel {{ color: {semantic(hex_color, pal).name()}; {extra} }}")
        if hasattr(self, "lbl_nvidia_cuda_10bit_info"):
            self.lbl_nvidia_cuda_10bit_info.setStyleSheet(
                f"QLabel {{ color: {semantic('#d08000', pal).name()}; font-size: 11px; font-weight: normal; }}"
            )
        if hasattr(self, "progress"):
            bg = theme.panel2 if dark else "#eee"
            chunk = theme.success_chunk if dark else "#2e8b57"   # text stays >= 4.5:1 over the chunk in the dark theme
            border = theme.line if dark else "#999"
            self.progress.setStyleSheet(
                f"QProgressBar {{ min-height: 10px; border: 1px solid {border}; border-radius: 5px; background: {bg}; "
                f"color: {txt}; text-align: center; }}"
                f"QProgressBar::chunk {{ background-color: {chunk}; border-radius: 5px; }}"
            )
        queue = getattr(self, "queue_list", None)
        if queue is not None:
            for i in range(queue.count()):
                item = queue.item(i)
                hex_color = item.data(self._QUEUE_ROLE)
                if hex_color:
                    item.setForeground(semantic(hex_color, pal, QPalette.Base))

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        from PySide6.QtCore import QEvent
        if event.type() in (QEvent.PaletteChange, QEvent.ApplicationPaletteChange, QEvent.ThemeChange):
            self._apply_theme_colors()

    def showEvent(self, event) -> None:

        super().showEvent(event)

        self._update_preview_width()

        sb = getattr(self.video_preview, "seek_bar", None)
        if sb is not None and hasattr(sb, "set_export_marks_visible"):
            sb.set_export_marks_visible(True)
            self._sync_seekbar_marks()



    def resizeEvent(self, event) -> None:

        super().resizeEvent(event)

        self._update_preview_width()



    # ═════════════════════════════════════════════════════════════════════

    # HUD Preview — renderowany w wątku GUI, 1 Hz, bez GPU readback

    # ═════════════════════════════════════════════════════════════════════



    def _build_hud_prepare_cache(self) -> None:

        """Wartości zakresów (const dla całego wideo) — jak PreviewMixin."""

        ctrl = self._controller

        telemetry = getattr(ctrl, "telemetry", None)

        if telemetry is None:

            self._hud_prepare_cache = {}

            return

        self._hud_prepare_cache = build_activity_range_cache(

            getattr(ctrl, "layout", {}) or {},

            speed_samples=telemetry.speed_samples,

            track_samples=telemetry.track_samples,

            alt_samples=telemetry.alt_samples,

            gpx_speed_samples=telemetry.gpx_speed_samples,

            gpx_track_samples=telemetry.gpx_track_samples,

            gpx_alt_samples=telemetry.gpx_alt_samples,

            fit_data=telemetry.fit_data,

        )



    def _on_amd_hevc_preview_frame(self, raw: bytes, width: int, height: int) -> None:

        """Forward one latest-only FFmpeg BGRA frame to the GUI thread."""

        if not self._rendering or self._cancelling or not self._export_preview_hevc:

            return

        # Use the Preview generation, not the render cancel generation.  The

        # sidecar is intentionally independent from render cancellation and

        # stale callbacks must be rejected after a new Preview generation.

        with self._preview_lock:

            generation = self._preview_generation_id

        try:

            self.signals.sig_export_preview_ready.emit(

                (generation, "hevc", bytes(raw), int(width), int(height))

            )

        except Exception as exc:

            self._record_export_preview_error(

                generation=generation, timestamp=0.0,

                stage="frame_signal", exc=exc,

                worker=threading.current_thread().name,

                stop_event=self._preview_stop_event,

            )



    def _on_amd_hevc_preview_error(self, message: str) -> None:

        if not self._rendering or not self._export_preview_hevc:

            return

        with self._preview_lock:

            generation = self._preview_generation_id

        self.signals.sig_export_preview_ready.emit((generation, "error", str(message)))



    def _on_amd_gpu_preview_frame(self, raw: bytes, width: int, height: int) -> None:

        """Publish one latest-only native GPU tap frame to the GUI thread."""

        if not self._rendering or self._cancelling or not self._export_preview_gpu_tap:

            return

        with self._preview_lock:

            nv_cnt = getattr(self, "_nv_preview_counters", None)

            if isinstance(nv_cnt, dict):

                nv_cnt["received"] = int(nv_cnt.get("received", 0)) + 1

            generation = self._preview_generation_id

            self._gpu_tap_pending_payload = (

                generation, "gpu_tap", bytes(raw), int(width), int(height)

            )

            if self._gpu_tap_signal_pending:

                return

            self._gpu_tap_signal_pending = True

        try:

            self.signals.sig_export_preview_ready.emit((generation, "gpu_tap_latest"))

        except Exception as exc:

            self._record_export_preview_error(

                generation=generation, timestamp=0.0,

                stage="gpu_tap_signal", exc=exc,

                worker=threading.current_thread().name,

                stop_event=self._preview_stop_event,

            )



    def _on_amd_gpu_preview_error(self, message: str) -> None:

        if not self._rendering or not self._export_preview_gpu_tap:

            return

        with self._preview_lock:

            generation = self._preview_generation_id

        self.signals.sig_export_preview_ready.emit((generation, "error", str(message)))



    def _on_export_preview_ready(self, payload) -> None:

        """Odbiera wyrenderowaną klatkę podglądu w głównym wątku GUI."""

        if isinstance(payload, tuple) and len(payload) == 6 and payload[1] == "intel_tap":

            generation, _, raw, width, height, (channel, ticket) = payload

            try:

                if channel.valid(ticket) and generation == self._preview_generation_id:

                    self._on_export_preview_ready((generation, "gpu_tap", raw, width, height))

            finally:

                channel.release(ticket)

            return

        if isinstance(payload, tuple) and len(payload) == 2 and payload[1] == "gpu_tap_latest":

            with self._preview_lock:

                latest = self._gpu_tap_pending_payload

                self._gpu_tap_pending_payload = None

            if latest is None:

                with self._preview_lock:

                    self._gpu_tap_signal_pending = False

                return

            self._on_export_preview_ready(latest)

            with self._preview_lock:

                newer = self._gpu_tap_pending_payload

                if newer is None:

                    self._gpu_tap_signal_pending = False

            if newer is not None:

                try:

                    self.signals.sig_export_preview_ready.emit(

                        (int(newer[0]), "gpu_tap_latest")

                    )

                except Exception:

                    with self._preview_lock:

                        self._gpu_tap_signal_pending = False

            return

        worker_generation = self._preview_generation_id

        qimg = payload

        continuous_hevc = False

        gpu_tap = False

        preview_profile_t0 = time.perf_counter()

        if isinstance(payload, tuple) and len(payload) == 5 and payload[1] in ("hevc", "gpu_tap"):

            worker_generation, _kind, raw, raw_w, raw_h = payload

            gpu_tap = _kind == "gpu_tap"

            try:

                qimg = QImage(

                    raw, int(raw_w), int(raw_h), int(raw_w) * 4,

                    QImage.Format_ARGB32,

                ).copy()

                continuous_hevc = True

            except Exception as exc:

                self._record_export_preview_error(

                    generation=int(worker_generation), timestamp=0.0,

                    stage="qimage", exc=exc,

                    worker=threading.current_thread().name,

                    stop_event=self._preview_stop_event,

                )

                return

        if isinstance(payload, tuple) and len(payload) == 3 and payload[1] == "error":

            worker_generation, _kind, message = payload

            if worker_generation == self._preview_generation_id and self._rendering:

                self.hud_preview_label.setText(tr("Preview unavailable"))

            return

        if isinstance(payload, tuple) and len(payload) == 2:

            worker_generation, qimg = payload

        if worker_generation != self._preview_generation_id:

            return

        if not self._rendering or self._cancelling or qimg is None:

            return

        preview_profile_t1 = time.perf_counter()

        pix = QPixmap.fromImage(qimg)

        if continuous_hevc or gpu_tap:

            if gpu_tap:

                # Export dimming is a GUI-only affordance.  It is applied after

                # the tap readback and therefore cannot alter the MP4.

                qimg = dim_export_preview_qimage(

                    qimg,

                    render_active=self._rendering,

                )

                pix = QPixmap.fromImage(qimg)

            preview_profile_t2 = time.perf_counter()

            self.hud_preview_label.setPixmap(

                pix if (getattr(self, "_intel_preview_channel", None) is not None or getattr(self, "_nvidia_cuda_preview_session", None) is not None or getattr(self.hud_preview_label, "_fit", False))

                else pix.scaled(self.hud_preview_label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)

            )

            nv_cnt = getattr(self, "_nv_preview_counters", None)

            if isinstance(nv_cnt, dict):

                nv_cnt["displayed"] = int(nv_cnt.get("displayed", 0)) + 1

            from src.sc_h_env import sc_h_env

            if gpu_tap and sc_h_env("INTEL_PREVIEW_PROFILE") == "1":

                print(f"[INTEL PREVIEW GUI PROFILE] qimage_ms={(preview_profile_t1 - preview_profile_t0) * 1000.0:.3f} "

                      f"dim_pixmap_ms={(preview_profile_t2 - preview_profile_t1) * 1000.0:.3f} "

                      f"scale_set_ms={(time.perf_counter() - preview_profile_t2) * 1000.0:.3f}", flush=True)

            if gpu_tap and sc_h_env("INTEL_ACCEPTANCE_DIR"):

                print(f"[INTEL PREVIEW GUI] qpc_s={time.perf_counter():.6f} visible={int(self.hud_preview_label.isVisible())}",flush=True)

            _gen_sess = getattr(self, "_generic_preview_session", None)

            generic_native_tap = bool(getattr(_gen_sess, "native_tap", False))

            generic_mux_preview = _gen_sess is not None and not generic_native_tap

            src_tag = ("encoded_hevc_mux_output" if generic_mux_preview else

                       ("generic_d3d11_post_composite_surface" if generic_native_tap else

                        ("INTEL_D3D11_FINAL_FRAME" if getattr(self, "_preview_device", "") == "Intel native D3D11" else "final_d3d11_frame")))

            self._log_export_preview_once(

                source=src_tag,

                has_video_frame=True,

                has_hud=True,

                frame_size=f"{qimg.width()}x{qimg.height()}",

                preview_update_path="ffmpeg_hevc_preview" if generic_mux_preview else ("generic_d3d11_gpu_tap" if generic_native_tap else "gpu_frame_tap" if gpu_tap else ("native_hud_overlay" if self._export_preview_native else "preview_label")),

            )

            return

        if self._export_preview_native:

            dpr = self.video_preview.get_dpr()

            if abs(pix.devicePixelRatio() - dpr) > 1e-4:

                pix.setDevicePixelRatio(dpr)

            hud = getattr(self.video_preview, "hud_overlay", None)

            if hud is not None:

                hud.set_hud_pixmap(pix)

                hud.sync_geometry()

                hud.show()

                hud.raise_()

            self._log_export_preview_once(

                source="native_video_widget",

                has_video_frame=True,

                has_hud=True,

                frame_size=f"{qimg.width()}x{qimg.height()}",

                preview_update_path="native_hud_overlay",

            )

            return

        self.hud_preview_label.setPixmap(

            pix.scaled(self.hud_preview_label.size(),

                       Qt.KeepAspectRatio, Qt.SmoothTransformation)

        )

        self._log_export_preview_once(

            source="last_src_pil",

            has_video_frame=True,

            has_hud=True,

            frame_size=f"{qimg.width()}x{qimg.height()}",

            preview_update_path="pil_composite",

        )



    def _uses_native_export_video(self) -> bool:

        """Whether idle preview paints video outside the PIL image path."""

        ctrl = self._controller

        return bool(

            self.video_preview.is_using_mpv()

            or getattr(ctrl, "_preview_mode", "hud") == "gpu_video"

        )



    def _log_export_preview_once(

        self, *, source: str, has_video_frame: bool, has_hud: bool,

        frame_size: str, preview_update_path: str,

    ) -> None:

        if self._export_preview_logged:

            return

        with self._export_preview_log_lock:

            if self._export_preview_logged:

                return

            self._export_preview_logged = True

            print(

                "[ExportPreview] "

                f"source={source} has_video_frame={int(has_video_frame)} "

                f"has_hud={int(has_hud)} frame_size={frame_size} "

                f"preview_update_path={preview_update_path}",

                flush=True,

            )



    def _sync_export_video_to_timestamp(self, global_ts: float) -> None:

        """Move the visible source video to the exporter HUD timestamp."""

        if self._controller is None:

            return

        ctrl = self._controller

        if (

            not self._export_preview_native

            and getattr(ctrl, "media_player", None) is None

        ):

            return

        try:

            global_ts = max(0.0, float(global_ts))

            resolve_time = getattr(ctrl, "_resolve_preview_time", None)

            if not callable(resolve_time):

                return

            resolved = resolve_time(global_ts)

            local_ts = float(resolved.get("local_time", global_ts))

            clip_index = resolved.get("clip_index")

            clip = resolved.get("clip")

            old_clip_index = getattr(ctrl, "_active_preview_clip_index", None)



            mpv = getattr(ctrl, "mpv_player", None)

            mpv_path_before = (

                getattr(mpv, "path", None) or getattr(mpv, "filename", None)

            ) if mpv is not None else None



            ensure_clip = getattr(ctrl, "_preview_ensure_active_clip", None)

            switched = bool(

                callable(ensure_clip)

                and ensure_clip(clip_index, clip, local_ts, global_ts)

            )



            if mpv is not None:

                if switched:

                    self._pending_hud_switch_log = True

                    file_loaded_ok = False

                    # Bounded event-driven wait for MPV to finish loading the new clip

                    if hasattr(mpv, "wait_for_event"):

                        try:

                            file_loaded_ok = bool(mpv.wait_for_event("file-loaded", timeout=0.5))

                        except Exception:

                            file_loaded_ok = False

                    if not file_loaded_ok and hasattr(mpv, "wait_for_property"):

                        try:

                            file_loaded_ok = bool(mpv.wait_for_property("seekable", lambda v: v is True, timeout=0.3))

                        except Exception:

                            pass



                    mpv_path_after = getattr(mpv, "path", None) or getattr(mpv, "filename", None)

                    dur = getattr(mpv, "duration", None)

                    seek_result = "PENDING"

                    try:

                        mpv.seek(local_ts, reference="absolute")

                        mpv.pause = True

                        ctrl._source_transition_in_progress = False

                        seek_result = "OK"

                    except Exception as e:

                        seek_result = f"FAILED ({e})"

                        ctrl._mpv_pending_seek_s = local_ts



                    time_pos = getattr(mpv, "time_pos", None)

                    clip_path_str = str(getattr(clip, "path", "?"))

                    file_loaded_str = "YES" if file_loaded_ok else "NO"



                    print(

                        f"[MultiFile Export Preview Switch]\n"

                        f"  requested global timestamp: {global_ts:.3f}\n"

                        f"  old clip index: {old_clip_index}\n"

                        f"  new clip index: {clip_index}\n"

                        f"  new file path: {clip_path_str}\n"

                        f"  requested local timestamp: {local_ts:.3f}\n"

                        f"  mpv path before load: {mpv_path_before}\n"

                        f"  loadfile issued: YES\n"

                        f"  file-loaded received: {file_loaded_str}\n"

                        f"  mpv path after load: {mpv_path_after}\n"

                        f"  duration: {dur}\n"

                        f"  seek issued: {local_ts:.3f}\n"

                        f"  seek result: {seek_result}\n"

                        f"  time-pos: {time_pos}",

                        flush=True,

                    )

                    return

                else:

                    try:

                        if getattr(ctrl, "_source_transition_in_progress", False):

                            if getattr(mpv, "seekable", False):

                                mpv.seek(local_ts, reference="absolute")

                                mpv.pause = True

                                ctrl._source_transition_in_progress = False

                        else:

                            mpv.seek(local_ts, reference="absolute")

                            mpv.pause = True

                    except Exception as e:

                        # Transient seek warning - do not kill preview generation!

                        print(f"[Export Preview] Transient MPV seek warning at global_ts={global_ts:.3f}, local_ts={local_ts:.3f}: {e}", flush=True)

                    return



            media_player = getattr(ctrl, "media_player", None)

            if media_player is not None:

                try:

                    media_player.setPosition(max(0, int(round(local_ts * 1000.0))))

                    # QVideoSink needs the player running to deliver a new frame;

                    # _on_video_frame pauses it again after the pending seek.

                    if not getattr(ctrl, "_playing", False):

                        ctrl._seek_pending = True

                        media_player.play()

                except Exception as exc:

                    print(f"[Export Preview] QMedia seek warning: {exc}", flush=True)

        except Exception as exc:  # noqa: BLE001

            print(f"[Export Preview] Warning in video sync at global_ts={global_ts:.3f}: {exc}", flush=True)



    def _preview_is_foreground(self) -> bool:

        """Preview is an optional foreground consumer, never a render dependency."""

        try:

            window = self.window()

            return bool(

                window is not None

                and window.isVisible()

                and not window.isMinimized()

                and window.isActiveWindow()

            )

        except Exception:

            return False



    def export_preview_diagnostics(self) -> dict[str, object]:

        """Read-only Export Preview state; it never controls final export."""

        with self._preview_lock:

            pending = self._preview_pending_ts

            active = self._preview_worker_active

            seq = self._preview_request_seq

            timings = list(self._preview_update_times_ms)

        hevc_stats = (

            self._amd_export_preview_session.stats()

            if self._amd_export_preview_session is not None

            else dict(self._last_continuous_hevc_stats)

        )

        ctrl = self._controller

        render_holder = getattr(ctrl, "render_process_holder", {}) if ctrl is not None else {}

        child_process = render_holder.get("process") if isinstance(render_holder, dict) else None

        try:

            window = self.window()

        except Exception:

            window = None

        return {

            "enabled": bool(self.chk_hud_preview.isChecked()),

            "worker_active": active,

            "pending_latest": pending is not None,

            "pending_timestamp": pending,

            "request_sequence": seq,

            "preview_generation_id": self._preview_generation_id,

            "worker_thread_alive": bool(

                self._preview_worker_thread is not None

                and self._preview_worker_thread.is_alive()

            ),

            "active_decoders": self._preview_decode_active,

            "last_timestamp": self._hud_ts,

            "failed": self._preview_failed,

            "decoder": self._preview_decoder,

            "updates": len(timings),

            "mean_ms": (sum(timings) / len(timings)) if timings else 0.0,

            "foreground": self._preview_is_foreground(),

            "visible": bool(window is not None and window.isVisible()),

            "minimized": bool(window is not None and window.isMinimized()),

            "continuous_hevc": hevc_stats,

            "render_child": {

                "pid": getattr(child_process, "pid", render_holder.get("child_pid") if isinstance(render_holder, dict) else None),

                "alive": bool(child_process is not None and child_process.poll() is None),

                "generation_id": render_holder.get("child_generation_id") if isinstance(render_holder, dict) else None,

            },

        }



    def notify_window_state_changed(self) -> None:

        """Resume exactly one newest preview request after foreground return."""

        if self._rendering and not self._cancelling and self.chk_hud_preview.isChecked():

            if self._preview_is_foreground() and self._hud_ts is not None:

                self._trigger_async_preview(self._hud_ts)



    def _trigger_async_preview(self, ts: float) -> None:

        """Uruchamia asynchroniczny render klatki podglądu w tle (zero backpressure)."""

        if (
            self._intel_preview_channel is not None
            or getattr(self, "_nvidia_cuda_preview_session", None) is not None
            or getattr(self, "_generic_preview_session", None) is not None
            or getattr(self, "_export_preview_gpu_tap", False)
        ):
            return  # Intel, NVIDIA and Generic D3D11 GPU taps display only the final GPU surface, never a second HUD.

        if self._export_preview_hevc:

            return

        if (

            not self._rendering or self._cancelling or self._controller is None

            or self._preview_stop_event.is_set() or self._preview_failed

        ):

            return



        # Qt widgets and video players stay on the GUI thread.  AMD's

        # lightweight mode deliberately does not seek MPV/QMedia at all.

        if self._export_preview_native:

            self._sync_export_video_to_timestamp(ts)

            if self._preview_failed:

                return

            phys = self.video_preview.get_physical_video_rect()

            tw = phys.width() if phys.width() > 10 else 640

            th = phys.height() if phys.height() > 10 else 360

        else:

            available_w = self.hud_preview_label.width()

            tw = min(480, available_w) if available_w > 100 else 480

            layout = getattr(self._controller, "layout", None) or {}

            lw = int(layout.get("width", 1920) or 1920)

            lh = int(layout.get("height", 1080) or 1080)

            th = max(1, int(tw * lh / lw)) if lw > 0 else int(tw * 9 / 16)

        with self._preview_lock:

            self._preview_pending_ts = float(ts)

            self._preview_request_seq += 1

            if self._preview_worker_active or not self._preview_is_foreground():

                return

            self._preview_worker_active = True

            self._preview_busy = True

            self._preview_worker_starts += 1

            first_worker = self._preview_worker_starts == 1



        worker_stop_event = self._preview_stop_event

        worker_generation = self._render_generation_id



        def worker():

            if first_worker:

                self._log_preview_resource_snapshot("B_during_preview_on")

            try:

                while not worker_stop_event.is_set():

                    with self._preview_lock:

                        next_ts = self._preview_pending_ts

                        seq = self._preview_request_seq

                        self._preview_pending_ts = None

                    if next_ts is None:

                        break

                    from src.sc_h_env import sc_h_env

                    if (

                        sc_h_env("EXPORT_PREVIEW_FAULT_INJECTION", "0") == "1"

                        and not self._preview_fault_injected

                    ):

                        self._preview_fault_injected = True

                        raise RuntimeError("preview fault injection")

                    started = time.perf_counter()

                    qimg = self._build_preview_qimage(next_ts, tw, th)

                    elapsed_ms = (time.perf_counter() - started) * 1000.0

                    with self._preview_lock:

                        self._preview_update_times_ms.append(elapsed_ms)

                        still_latest = seq == self._preview_request_seq

                        if still_latest and qimg is not None:

                            self._preview_emitted_seq = seq

                    if qimg is not None and still_latest and not worker_stop_event.is_set():

                        # Carry the generation through the queued Qt signal;

                        # a result queued before Preview OFF/new render must

                        # never paint the next generation.

                        self.signals.sig_export_preview_ready.emit(

                            (worker_generation, qimg)

                        )

            except BaseException as exc:  # Preview failure must never escape.

                self._record_export_preview_error(

                    generation=worker_generation,

                    timestamp=float(next_ts if "next_ts" in locals() and next_ts is not None else ts),

                    stage="preview_worker", exc=exc,

                    worker=threading.current_thread().name,

                    stop_event=worker_stop_event,

                )

            finally:

                with self._preview_lock:

                    if worker_stop_event is self._preview_stop_event:

                        self._preview_worker_active = False

                        self._preview_busy = False

                        if self._preview_worker_thread is threading.current_thread():

                            self._preview_worker_thread = None



        preview_thread = threading.Thread(

            target=worker, daemon=True,

            name=f"SC_H-ExportPreview-{worker_generation}",

        )

        with self._preview_lock:

            self._preview_worker_thread = preview_thread

        preview_thread.start()



    def _record_export_preview_error(

        self, *, generation: int, timestamp: float, stage: str,

        exc: BaseException, worker: str, stop_event: threading.Event,

    ) -> None:

        """Disable only this Preview generation and print its full traceback."""

        with self._preview_lock:

            if (

                stop_event is not self._preview_stop_event

                or generation != self._render_generation_id

            ):

                stop_event.set()

                return

            self._preview_failed = True

            self._preview_pending_ts = None

        stop_event.set()

        self._log_preview_resource_snapshot("C_after_preview_error")

        trace = "".join(

            traceback.format_exception(type(exc), exc, exc.__traceback__)

        ).rstrip()

        print("[EXPORT PREVIEW ERROR]", flush=True)

        print(f"generation={generation}", flush=True)

        print(f"preview_generation={self._preview_generation_id}", flush=True)

        print(f"timestamp={timestamp:.6f}", flush=True)

        print(f"worker={worker}", flush=True)

        print(f"stage={stage}", flush=True)

        print(f"exception_type={type(exc).__name__}", flush=True)

        print(f"exception={exc}", flush=True)

        print(f"traceback={trace}", flush=True)



    def _log_export_preview_resources(self) -> None:

        if self._preview_resources_reported:

            return

        with self._preview_lock:

            timings = sorted(self._preview_update_times_ms)

            workers = self._preview_worker_starts

        mean_ms = sum(timings) / len(timings) if timings else 0.0

        if timings:

            p95_index = min(

                len(timings) - 1,

                max(0, int(round(0.95 * (len(timings) - 1)))),

            )

            p95_ms = timings[p95_index]

        else:

            p95_ms = 0.0

        self._preview_resources_reported = True

        hevc_stats = (

            self._amd_export_preview_session.stats()

            if self._amd_export_preview_session is not None else {}

        )

        if hevc_stats:

            self._last_continuous_hevc_stats = dict(hevc_stats)

        print("[EXPORT PREVIEW RESOURCES]", flush=True)

        print(f"decoder={self._preview_decoder}", flush=True)

        print(f"hardware_decode={self._preview_hardware_decode}", flush=True)

        print(f"device={self._preview_device}", flush=True)

        print(f"workers={min(1, workers)}", flush=True)

        nv_cnt = getattr(self, "_nv_preview_counters", None)

        if getattr(self, "_preview_device", "") == "NVIDIA native D3D11" and isinstance(nv_cnt, dict):

            print(f"updates={nv_cnt.get('displayed', 0)}", flush=True)

            print(f"preview_polled={nv_cnt.get('polled', 0)}", flush=True)

            print(f"preview_emitted={nv_cnt.get('emitted', 0)}", flush=True)

            print(f"preview_received={nv_cnt.get('received', 0)}", flush=True)

            print(f"preview_displayed={nv_cnt.get('displayed', 0)}", flush=True)

        else:

            print(f"updates={hevc_stats.get('updates', len(timings))}", flush=True)

        print(f"mean_ms={mean_ms:.3f}", flush=True)

        print(f"p95_ms={p95_ms:.3f}", flush=True)

        if hevc_stats:

            print(f"backend={hevc_stats.get('backend', self._preview_decoder)}", flush=True)

            print(f"preview_process_alive={int(bool(hevc_stats.get('alive')))}", flush=True)

            print(f"dropped={hevc_stats.get('dropped', hevc_stats.get('dropped_chunks', 0))}", flush=True)

            print(f"capture_inflight={hevc_stats.get('capture_inflight', 0)}", flush=True)

            print(f"avg_capture_ms={float(hevc_stats.get('avg_capture_ms', 0.0) or 0.0):.3f}", flush=True)

            print(f"max_capture_ms={float(hevc_stats.get('max_capture_ms', 0.0) or 0.0):.3f}", flush=True)

            print(f"gui_pending={hevc_stats.get('gui_pending', 0)}", flush=True)

            print(f"restarts={hevc_stats.get('restarts', 0)}", flush=True)

            print(f"last_error={hevc_stats.get('last_error', '')}", flush=True)



    def _build_preview_qimage(self, ts: float, tw: int, th: int) -> QImage | None:

        """Renderuje klatkę wideo + HUD overlay do QImage (background thread)."""

        try:

            from src.overlay_renderer import prepare_overlay_frame_data, build_chart_data, compose_overlay

            ctrl = self._controller

            telemetry = getattr(ctrl, "telemetry", None)

            layout = getattr(ctrl, "layout", None)

            if telemetry is None or layout is None or not getattr(telemetry, "start_dt_utc", None):

                return None

            if self._hud_chart_data is None:

                video_dur_tmp = float(getattr(ctrl, "video_duration_s", 0.0) or 0.0)

                end_dt_tmp = (telemetry.start_dt_utc + timedelta(seconds=video_dur_tmp)) if (telemetry.start_dt_utc and video_dur_tmp > 0) else None

                from src.indicators.chart_builder import compute_fit_activity_range
                source_ranges_tmp = {}
                fit_range_tmp = compute_fit_activity_range(getattr(telemetry, "fit_data", None))
                if fit_range_tmp is not None:
                    source_ranges_tmp["fit"] = fit_range_tmp

                act_mapper_tmp = getattr(getattr(telemetry, "fit_data", None), "active_time_mapper", None)

                self._hud_chart_data = build_chart_data(

                    layout, telemetry.get_samples_for_source, telemetry.resolve_samples,

                    start_dt_utc=telemetry.start_dt_utc, end_dt_utc=end_dt_tmp,

                    source_activity_ranges=source_ranges_tmp,

                    active_time_mapper=act_mapper_tmp,

                )

            if self._hud_prepare_cache is None:

                self._build_hud_prepare_cache()



            # Wczytaj klatkę wideo odpowiadającą aktualnemu czasowi eksportu

            base = None

            if not self._export_preview_native:

                last_src = (

                    self._preview_cached_video_frame

                    if self._export_preview_lightweight else None

                )

                if last_src is None:

                    last_src = getattr(ctrl, "last_src_pil", None)

                if last_src is None:

                    last_src = getattr(ctrl, "src_img", None)

                # Without an active native/QMedia decoder, the cached image

                # may be the first idle frame. Decode the requested exporter

                # timestamp instead of silently compositing HUD over it.

                try:

                    should_decode = (

                        not self._export_preview_lightweight

                        or self._preview_cached_video_frame is None

                        or self._preview_last_video_decode_ts is None

                        or abs(float(ts) - self._preview_last_video_decode_ts) >= 8.0

                    )

                    if (

                        should_decode

                        and (self._export_preview_lightweight or getattr(ctrl, "media_player", None) is None)

                    ):

                        from src.video_helpers import extract_frame

                        v_paths = getattr(ctrl, "video_paths", None) or [getattr(ctrl, "video_path", None)]

                        with self._preview_lock:

                            self._preview_decode_active += 1

                        try:

                            decoded = extract_frame(

                                v_paths,

                                ts,

                                ffmpeg_exe=getattr(ctrl, "ffmpeg_exe", "ffmpeg") or "ffmpeg",

                                ffprobe_exe=getattr(ctrl, "ffprobe_exe", "ffprobe") or "ffprobe",

                                target_w=tw,

                                preferred_encoder="cpu",

                                cache_capture=False,

                            )

                        finally:

                            with self._preview_lock:

                                self._preview_decode_active = max(0, self._preview_decode_active - 1)

                        if decoded is not None:

                            last_src = decoded

                            if self._export_preview_lightweight:

                                self._preview_cached_video_frame = decoded.copy()

                                self._preview_last_video_decode_ts = float(ts)

                    if isinstance(last_src, Image.Image) and last_src.width > 1 and last_src.height > 1:

                        snapshot = last_src.copy()

                        if snapshot.mode == "RGBA" and snapshot.getchannel("A").getextrema() == (0, 0):

                            snapshot = None

                        if snapshot is not None:

                            base = snapshot.convert("RGBA").resize(

                                (tw, th), Image.Resampling.BILINEAR

                            )

                except Exception:

                    base = None

            if not self._export_preview_native and base is None:

                self._log_export_preview_once(

                    source="none",

                    has_video_frame=False,

                    has_hud=False,

                    frame_size=f"{tw}x{th}",

                    preview_update_path="no_video_snapshot",

                )

                return None



            start_dt = telemetry.start_dt_utc

            # ETAP 4A: prefer the project timeline for GLOBAL -> ABSOLUTE mapping

            # (multi-file); fall back to the legacy single-start formula.

            timeline = getattr(ctrl, "video_timeline", None)

            target_dt = None

            if timeline is not None and timeline.clip_count:

                target_dt = timeline.global_to_absolute(

                    ts, base_dt=start_dt

                )

            if target_dt is None:

                if isinstance(start_dt, datetime):

                    target_dt = start_dt + timedelta(seconds=ts)

                    if target_dt.tzinfo is None:

                        target_dt = target_dt.replace(tzinfo=timezone.utc)

                elif isinstance(start_dt, (int, float)):

                    target_dt = datetime.fromtimestamp(float(start_dt) + ts, tz=timezone.utc)

                else:

                    target_dt = datetime.now(timezone.utc)



            video_dur = float(getattr(ctrl, "video_duration_s", 0.0) or 0.0)

            overlay_data = prepare_overlay_frame_data(

                layout=layout,

                target_dt=target_dt,

                tz_offset_hours=resolve_display_timezone(layout),

                start_dt_utc=telemetry.start_dt_utc,

                speed_samples=telemetry.speed_samples or [],

                track_samples=telemetry.track_samples or [],

                alt_samples=telemetry.alt_samples or [],

                iso_samples=telemetry.iso_samples,

                exposure_samples=telemetry.exposure_samples,

                temperature_samples=telemetry.temperature_samples,

                gpx_speed_samples=telemetry.gpx_speed_samples,

                gpx_track_samples=telemetry.gpx_track_samples,

                gpx_alt_samples=telemetry.gpx_alt_samples,

                gpx_power_samples=telemetry.gpx_power_samples,

                gpx_atemp_samples=telemetry.gpx_atemp_samples,

                gpx_hr_samples=telemetry.gpx_hr_samples,

                gpx_cad_samples=telemetry.gpx_cad_samples,

                fit_data=telemetry.fit_data,

                gps_track=(

                    telemetry.resolve_gps_track(

                        layout.get("indicators", {}).get("track_map", {}).get("gps_source", "auto")

                    )[0]

                    if hasattr(telemetry, "resolve_gps_track")

                    else telemetry.get_gps_track_for_source(

                        layout.get("indicators", {}).get("track_map", {}).get("gps_source", "auto")

                    )

                ),

                total_frames=max(1, int(video_dur)),

                current_index=int(ts) if ts else 0,

                chart_data=self._hud_chart_data,

                extra_field_keys=getattr(ctrl, "fit_ext_fields", None),

                resolve_cache_value=lambda k, src, dt, indicator_key=None, **kwargs: telemetry.resolve_value(

                    k, dt, source=src, indicator_key=indicator_key, **kwargs

                ),

                _range_cache=self._hud_prepare_cache,

                project_elapsed_s=ts,

            )

            if not overlay_data:

                return None

            from src.ffmpeg.streaming import resolve_hud_resolution_policy

            hud_scale, _ = resolve_hud_resolution_policy(

                encoder=self._preview_encoder_text,

                render_w=tw,

                render_h=th,

                user_option=self._preview_hud_option,

            )

            hud_w = max(2, int(round(tw * hud_scale)))

            hud_h = max(2, int(round(th * hud_scale)))

            if hud_w % 2:

                hud_w += 1

            if hud_h % 2:

                hud_h += 1

            if self._export_preview_native:

                preview_base = Image.new("RGBA", (hud_w, hud_h), (0, 0, 0, 0))

            else:

                preview_base = base if hud_scale == 1.0 else base.resize(

                    (hud_w, hud_h), Image.Resampling.BILINEAR

                )

            overlay = compose_overlay(

                preview_base.width, preview_base.height,

                layout, getattr(ctrl, "font_path", None),

                overlay_data["date_text"], overlay_data["time_text"],

                overlay_data["speed_value"],

                overlay_data["distance_m"],

                overlay_data["max_distance_m"],

                overlay_data["alt_value"],

                overlay_data["min_alt"],

                overlay_data["max_alt"],

                overlay_data["iso_value"],

                overlay_data["exposure_value"],

                overlay_data["temp_value"],

                indicator_values=overlay_data["indicator_values"],

                max_speed_kmh=overlay_data["max_speed_kmh"],

                power_value=overlay_data["power_value"],

                atemp_value=overlay_data["atemp_value"],

                hr_value=overlay_data["hr_value"],

                cad_value=overlay_data["cad_value"],

                battery_value=overlay_data["battery_value"],

                _bboxes={},

                extra_indicators=overlay_data["extra_indicators"],

                chart_data=overlay_data["chart_data"],

                current_position=(ts / max(1.0, video_dur)) if video_dur > 0 else 0.0,

                gps_track=overlay_data["gps_track"],

                map_heading=overlay_data.get("map_heading"),

                target_dt=overlay_data["target_dt"],

                start_dt_utc=overlay_data["start_dt_utc"],

                elapsed_seconds=overlay_data["elapsed_seconds"],

                avg_speed_kmh=overlay_data["avg_speed_kmh"],

                auto_ranges=overlay_data.get("auto_ranges"),

                async_map=True,

                fast_preview=True,

            )

            preview = overlay if self._export_preview_native else compose_export_preview(

                preview_base, overlay,

            )

            rgba = preview.convert("RGBA")

            if hud_scale != 1.0:

                rgba = rgba.resize((tw, th), Image.Resampling.BILINEAR)

            data = rgba.tobytes("raw", "RGBA")

            qimg = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format_RGBA8888).copy()

            if getattr(self, "_pending_hud_switch_log", False):

                self._pending_hud_switch_log = False

                print(

                    f"[MultiFile Export Preview Switch] HUD preview composition result: OK ({qimg.width()}x{qimg.height()})",

                    flush=True,

                )

            return qimg

        except Exception as exc:

            if getattr(self, "_pending_hud_switch_log", False):

                self._pending_hud_switch_log = False

                print(

                    f"[MultiFile Export Preview Switch] HUD preview composition result: FAILED ({exc})",

                    flush=True,

                )

            raise



    def _on_amd_decode_mode_restored(self, mode: str) -> None:

        """Przywraca zaznaczenie trybu dekodowania AMD w cmb_amd_decode."""

        mode_clean = (mode or "gpu").lower()

        self.cmb_amd_decode.blockSignals(True)

        idx = self.cmb_amd_decode.findData(mode_clean)

        if idx >= 0:

            self.cmb_amd_decode.setCurrentIndex(idx)

        else:

            self.cmb_amd_decode.setCurrentIndex(0)

            mode_clean = "gpu"

        self.lbl_cpu_warning.setVisible(mode_clean == "cpu")

        self.cmb_amd_decode.blockSignals(False)



    def set_amd_decode_mode(self, mode: str) -> None:

        """Publiczna metoda ustawiająca tryb dekodowania AMD w zakładce Renderowania."""

        self._on_amd_decode_mode_restored(mode)



    def _on_amd_codec_restored(self, codec: str) -> None:

        """Przywraca zaznaczenie kodeka AMD w cmb_amd_codec."""

        c_clean = (codec or "hevc").lower()

        self.cmb_amd_codec.blockSignals(True)

        idx = self.cmb_amd_codec.findData(c_clean)

        if idx >= 0:

            self.cmb_amd_codec.setCurrentIndex(idx)

        else:

            if c_clean == "av1":

                print("[AMD CAPABILITY] requested=AV1 available=NO fallback=HEVC", flush=True)

            self.cmb_amd_codec.setCurrentIndex(0)

        self.cmb_amd_codec.blockSignals(False)



    def set_amd_codec(self, codec: str) -> None:

        """Publiczna metoda ustawiająca kodek AMD w zakładce Renderowania."""

        self._on_amd_codec_restored(codec)



    def _on_amd_encoder_quality_restored(self, quality: str) -> None:

        """Przywraca zaznaczenie presetu jakości AMD w cmb_amd_quality."""

        q_clean = (quality or "FAST").upper()

        self.cmb_amd_quality.blockSignals(True)

        idx = self.cmb_amd_quality.findData(q_clean)

        if idx >= 0:

            self.cmb_amd_quality.setCurrentIndex(idx)

        else:

            self.cmb_amd_quality.setCurrentIndex(0)

        self.cmb_amd_quality.blockSignals(False)



    def set_amd_encoder_quality(self, quality: str) -> None:

        """Publiczna metoda ustawiająca preset jakości AMD w zakładce Renderowania."""

        self._on_amd_encoder_quality_restored(quality)



    def _on_amd_hdr_mode_restored(self, mode: str) -> None:

        """ETAP 5Z.2: przywraca zapisany tryb HDR (bez emitowania zmiany ustawień)."""

        from src.ffmpeg.hdr_color import HDR_MODE_DESCRIPTIONS, normalize_hdr_mode

        clean = normalize_hdr_mode(mode)

        self.cmb_hdr_mode.blockSignals(True)

        idx = self.cmb_hdr_mode.findData(clean)

        self.cmb_hdr_mode.setCurrentIndex(idx if idx >= 0 else 0)

        self.cmb_hdr_mode.blockSignals(False)

        self.lbl_hdr_mode_desc.setText(tr(HDR_MODE_DESCRIPTIONS.get(clean, "")))



    def set_amd_hdr_mode(self, mode: str) -> None:

        """Publiczna metoda ustawiająca tryb HDR (z propagacją do kontrolera)."""

        from src.ffmpeg.hdr_color import normalize_hdr_mode

        idx = self.cmb_hdr_mode.findData(normalize_hdr_mode(mode))

        if idx >= 0:

            self.cmb_hdr_mode.setCurrentIndex(idx)



    def _on_source_color_ready(self, summary: dict) -> None:

        """ETAP 5Z.2: pokaż wybór trybu HDR tylko dla HLG; dla PQ / niespójnych danych — informacja."""

        self._source_color_summary = dict(summary or {})

        kind = str(self._source_color_summary.get("kind") or "")

        error = str(self._source_color_summary.get("error") or "")

        is_hlg = kind == "hlg" and not error

        self.widget_hdr_mode.setVisible(is_hlg)

        if error and kind in ("hlg", "pq", "mixed", "ambiguous", "unknown"):

            self.lbl_hdr_source_info.setText(f"HDR: {error}")

            self.lbl_hdr_source_info.setVisible(True)

        else:

            # Confirmed HLG shows only the "Tryb HDR" selector; the label is reserved

            # for real problems (PQ, mixed segments, ambiguous/unreadable metadata).

            self.lbl_hdr_source_info.setText("")

            self.lbl_hdr_source_info.setVisible(False)

        print(f"[HDR GUI] source kind={kind or '?'} hdr_selector={'VISIBLE' if is_hlg else 'HIDDEN'} "

              f"mode={self.cmb_hdr_mode.currentData()}", flush=True)









    def get_encoder_profile(self) -> EncoderProfile:

        """Return the currently selected EncoderProfile."""

        enc = ""

        if hasattr(self, "cmb_encoder"):

            enc = (self.cmb_encoder.currentText() or "").strip().lower()

        slider = (self.cmb_cpu_profile if enc == "cpu" and hasattr(self, "cmb_cpu_profile") else
                  self.cmb_generic_profile if enc == "generic" and hasattr(self, "cmb_generic_profile") else
                  getattr(self, "cmb_encoder_profile", None))

        if slider is not None:

            val = slider.currentData()

            if isinstance(val, EncoderProfile):

                return val

            if isinstance(val, str):

                return EncoderProfile.from_str(val)

            text = slider.currentText()

            return EncoderProfile.from_str(text)

        return EncoderProfile.BALANCED



    @staticmethod
    def _load_qp_analysis_preference() -> bool:
        """Saved 'Analiza QP po eksporcie' (app_preferences.json); default OFF."""
        try:
            from src.export_paths import load_app_preferences
            return load_app_preferences().get("qp_analysis_after_export") is True
        except Exception:
            return False

    def _on_qp_analysis_toggled(self, checked: bool) -> None:
        """Persist the global default; queued jobs keep their own snapshot."""
        try:
            from src.export_paths import update_app_preferences
            update_app_preferences({"qp_analysis_after_export": bool(checked)})
        except OSError as exc:
            print(f"[QP POST] preference save failed: {exc}", flush=True)

    def apply_export_settings(self, settings: dict[str, Any]) -> None:

        """Apply export settings dict to UI widgets, honoring legacy defaults.

        

        If 'encoder_profile' is absent in settings (legacy project/preset),

        it defaults to LEGACY_DEFAULT_ENCODER_PROFILE (FAST, TU=7) to preserve

        exact historical Intel rendering behavior.

        """

        if hasattr(self, "chk_original_gpmf"):

            self.chk_original_gpmf.setChecked(bool(settings.get("preserve_original_gpmf", False)))

        if hasattr(self, "cmb_cpu_profile") and hasattr(self, "cmb_cpu_rate_mode"):

            from src.ffmpeg.cpu_x265 import settings_to_cpu_choice

            _cpu_profile, _cpu_mode, _cpu_legacy = settings_to_cpu_choice(settings)

            i = self.cmb_cpu_profile.findData(_cpu_profile)

            if i >= 0:

                self.cmb_cpu_profile.setCurrentIndex(i)

            i = self.cmb_cpu_rate_mode.findData(_cpu_mode)

            if i >= 0:

                self.cmb_cpu_rate_mode.setCurrentIndex(i)

            if _cpu_legacy:

                print("[CPU] export settings without cpu_rate_mode (saved before P0.3): "

                      "keeping previous encoding Jakość (medium) + CRF 24; choose a mode to change it",

                      flush=True)

        if "encoder_profile" in settings:

            prof = EncoderProfile.from_str(settings["encoder_profile"], default=DEFAULT_ENCODER_PROFILE)

            if hasattr(self, "cmb_encoder_profile"):

                idx = self.cmb_encoder_profile.findData(prof.value)

                if idx >= 0:

                    self.cmb_encoder_profile.setCurrentIndex(idx)

            if hasattr(self, "cmb_generic_profile"):

                idx = self.cmb_generic_profile.findData(prof.value)

                if idx >= 0:

                    self.cmb_generic_profile.setCurrentIndex(idx)

        else:

            if hasattr(self, "cmb_encoder_profile"):

                idx = self.cmb_encoder_profile.findData(LEGACY_DEFAULT_ENCODER_PROFILE.value)

                if idx >= 0:

                    self.cmb_encoder_profile.setCurrentIndex(idx)

            if hasattr(self, "cmb_generic_profile"):

                idx = self.cmb_generic_profile.findData(DEFAULT_ENCODER_PROFILE.value)

                if idx >= 0:

                    self.cmb_generic_profile.setCurrentIndex(idx)



        # NVIDIA quality / profile restoration (with backward compatibility)

        if hasattr(self, "cmb_nvidia_quality"):

            nv_qual = settings.get("nvidia_quality") or settings.get("quality_profile")

            if nv_qual is not None:

                s_val = str(nv_qual).strip().lower()

                if s_val in ("fast", "szybki", "speed", "p1") or "fast" in s_val or "speed" in s_val:

                    self.cmb_nvidia_quality.setCurrentText("P1")

                elif s_val in ("max quality", "max", "p5", "p6", "p7") or "max" in s_val:

                    self.cmb_nvidia_quality.setCurrentText("P5")

                elif "jakość" in s_val or "jakosc" in s_val:

                    self.cmb_nvidia_quality.setCurrentText("P5")

                elif s_val in ("balanced", "zbalansowany", "standard", "p3") or "balanced" in s_val or "zbalansowany" in s_val or "standard" in s_val:

                    self.cmb_nvidia_quality.setCurrentText("P3")

                elif "quality" in s_val or "qual" in s_val:

                    # In legacy config, 'Quality' was the middle position (Zbalansowany)

                    self.cmb_nvidia_quality.setCurrentText("P3")

                else:

                    idx = self.cmb_nvidia_quality.findData(nv_qual)

                    if idx >= 0:

                        self.cmb_nvidia_quality.setCurrentIndex(idx)

                    else:

                        idx_t = self.cmb_nvidia_quality.findText(str(nv_qual))

                        if idx_t >= 0:

                            self.cmb_nvidia_quality.setCurrentIndex(idx_t)



        # AMD codec & quality restoration

        if hasattr(self, "cmb_amd_codec"):

            amd_c = settings.get("amd_codec")

            if amd_c:

                self.set_amd_codec(str(amd_c))

        if hasattr(self, "cmb_amd_quality"):

            amd_q = settings.get("amd_encoder_quality")

            if amd_q:

                self.set_amd_encoder_quality(str(amd_q))

        if hasattr(self, "cmb_hdr_mode") and settings.get("amd_hdr_mode"):

            self._on_amd_hdr_mode_restored(str(settings.get("amd_hdr_mode")))

        if "encoder" in settings and hasattr(self, "cmb_encoder"):

            self._populate_encoders(preserve_selection=False, requested_encoder=settings.get("encoder"))



        if "nvidia_backend" in settings and hasattr(self, "cmb_nvidia_backend"):

            self._populate_nvidia_backends()

            req_nv_backend = settings.get("nvidia_backend")

            if req_nv_backend:

                idx_nb = self.cmb_nvidia_backend.findData(req_nv_backend)

                if idx_nb < 0:

                    idx_nb = self.cmb_nvidia_backend.findText(tr(str(req_nv_backend)))

                if idx_nb >= 0:

                    self.cmb_nvidia_backend.setCurrentIndex(idx_nb)



        if "nvidia_codec" in settings and hasattr(self, "cmb_nvidia_codec"):

            self._populate_nvidia_codecs(preserve_selection=False, requested_codec=settings.get("nvidia_codec"))



        if "nvidia_quality" in settings and hasattr(self, "cmb_nvidia_quality"):

            q = settings.get("nvidia_quality")

            idx = self.cmb_nvidia_quality.findText(q)

            if idx >= 0:

                self.cmb_nvidia_quality.setCurrentIndex(idx)



        if "intel_codec" in settings and hasattr(self, "cmb_intel_codec"):

            self._populate_intel_codecs(preserve_selection=False, requested_codec=settings.get("intel_codec"))

        if "generic_adapter" in settings and hasattr(self, "cmb_generic_adapter"):

            self._populate_generic_adapters(preserve_selection=False, requested_adapter=settings.get("generic_adapter"))



    def _resolve_current_intel_codec(self) -> str:

        """Resolve currently supported Intel codec or fallback."""

        from src.ffmpeg.intel_native_exporter import resolve_supported_intel_codec

        return resolve_supported_intel_codec()



    def _populate_intel_codecs(self, preserve_selection: bool = True, requested_codec: Optional[str] = None) -> None:

        """Refresh hardware capabilities without silently replacing HDR by SDR."""

        from src.ffmpeg.intel_native_exporter import query_intel_capabilities

        caps = query_intel_capabilities()

        self._intel_caps = caps

        previous = self.cmb_intel_codec.currentData()

        target = requested_codec if requested_codec is not None else (previous if preserve_selection else None)

        if target is None:

            target = "av1" if caps.get("AV1_10BIT") else ("hevc" if caps.get("HEVC_10BIT") else None)

        self.cmb_intel_codec.blockSignals(True)

        self.cmb_intel_codec.clear()

        for label, codec, key in (

            ("AV1 — 10-bit", "av1", "AV1_10BIT"),

            ("H.265 — Main10 (10-bit)", "hevc", "HEVC_10BIT"),

            ("H.264 — 8-bit SDR", "h264", "H264_8BIT"),

            ("H.265 — 8-bit SDR", "hevc_sdr", "HEVC_8BIT"),

        ):

            available = bool(caps.get(key, False))

            display = tr(label)

            if available and codec == ("av1" if caps.get("AV1_10BIT") else "hevc" if caps.get("HEVC_10BIT") else None):

                display = tr("{0} (Zalecany)", display)

            elif not available:

                display = tr("{0} — niedostępny", display)

            self.cmb_intel_codec.addItem(display, codec)

            item = self.cmb_intel_codec.model().item(self.cmb_intel_codec.count() - 1)

            item.setEnabled(available)

            if not available:

                item.setToolTip(tr("Brak potwierdzonego kodowania na aktualnym sprzęcie/sterowniku/runtime Intel"))

        self.cmb_intel_codec.setCurrentIndex(self.cmb_intel_codec.findData(target) if target else -1)

        self.cmb_intel_codec.blockSignals(False)

        self._on_intel_codec_changed()



    def _on_intel_codec_changed(self, _idx: int = -1) -> None:

        if not hasattr(self, "lbl_intel_codec_info") or not hasattr(self, "cmb_intel_codec"):

            return

        c = self.cmb_intel_codec.currentData()

        if c in ("h264", "hevc_sdr"):

            self.lbl_intel_codec_info.setText(tr("Format: SDR 8-bit (BT.709)"))

            self.lbl_intel_codec_info.setStyleSheet("color: #aaffaa; font-size: 11px; font-weight: normal;")

        elif c == "hevc":

            info_txt = tr("Format: HDR 10-bit (HLG / BT.2020) lub SDR 10-bit (BT.709)")
            style_css = "color: #72b0ff; font-size: 11px; font-weight: normal;"
            ctrl = getattr(self, "_controller", None)
            paths = list(getattr(ctrl, "video_paths", None) or []) if ctrl is not None else []
            if not paths and getattr(ctrl, "video_path", None):
                paths = [str(ctrl.video_path)]
            if paths and os.path.exists(str(paths[0])):
                try:
                    from src.ffmpeg.hdr_color import KIND_SDR10, KIND_SDR8, probe_video_color
                    ff = getattr(ctrl, "ffmpeg_path", None) or getattr(ctrl, "ffprobe_path", None)
                    vci = probe_video_color(str(paths[0]), ff)
                    if vci.kind in (KIND_SDR8, KIND_SDR10):
                        rng = "Full" if vci.full_range else "Limited"
                        info_txt = tr(f"Format: SDR 10-bit (BT.709 {rng})")
                        style_css = "color: #aaffaa; font-size: 11px; font-weight: normal;"
                except Exception:
                    pass
            self.lbl_intel_codec_info.setText(info_txt)

            self.lbl_intel_codec_info.setStyleSheet(style_css)

        elif c == "av1":

            self.lbl_intel_codec_info.setText(tr("Format: HDR 10-bit (HLG / BT.2020)"))

            self.lbl_intel_codec_info.setStyleSheet("color: #72b0ff; font-size: 11px; font-weight: normal;")

        else:

            self.lbl_intel_codec_info.setText(tr("Brak dostępnego kodera sprzętowego Intel"))

            self.lbl_intel_codec_info.setStyleSheet("color: #ff7777; font-size: 11px; font-weight: normal;")



    def _populate_encoders(self, preserve_selection: bool = True, requested_encoder: Optional[str] = None) -> None:

        """Populate cmb_encoder dynamically with genuinely usable backends on this host."""

        if not hasattr(self, "cmb_encoder"):

            return



        from src.ffmpeg.backend_capabilities import (

            query_backend_capabilities,

            get_available_backends,

            resolve_supported_backend,

        )

        caps = query_backend_capabilities()



        current_val = requested_encoder or (

            self.cmb_encoder.currentText().strip().lower() if (preserve_selection and self.cmb_encoder.count() > 0) else None

        )



        available_backends = get_available_backends(caps)

        # Resolve selection

        if not available_backends:

            display_backends = ["none"]

            effective_val = "none"

        else:

            display_backends = available_backends

            if current_val and current_val not in available_backends:

                effective_val = resolve_supported_backend(current_val, caps)

            elif current_val:

                effective_val = current_val

            else:

                effective_val = "auto"



        self.cmb_encoder.blockSignals(True)

        self.cmb_encoder.clear()

        for b in display_backends:

            self.cmb_encoder.addItem(b, b)

        idx = self.cmb_encoder.findText(effective_val)

        if idx >= 0:

            self.cmb_encoder.setCurrentIndex(idx)

        elif self.cmb_encoder.count() > 0:

            self.cmb_encoder.setCurrentIndex(0)

        self.cmb_encoder.blockSignals(False)

        if hasattr(self, "_update_cpu_mode_warning"):

            self._update_cpu_mode_warning()



        if hasattr(self, "widget_amd_options"):

            self._update_backend_visibility()



    def _populate_nvidia_codecs(self, preserve_selection: bool = True, requested_codec: Optional[str] = None) -> None:

        """Populate cmb_nvidia_codec with genuinely available NVENC codecs."""

        if not hasattr(self, "cmb_nvidia_codec"):

            return



        from src.ffmpeg.backend_capabilities import query_backend_capabilities

        caps = query_backend_capabilities()



        current_val = requested_codec or (

            (self.cmb_nvidia_codec.currentData() or self.cmb_nvidia_codec.currentText())

            if preserve_selection and self.cmb_nvidia_codec.count() > 0

            else None

        )



        selected_backend = (
            (self.cmb_nvidia_backend.currentData() or "")
            if hasattr(self, "cmb_nvidia_backend") and self.cmb_nvidia_backend.count() > 0
            else ""
        )
        if selected_backend == "native_d3d11":
            has_explicit_native_caps = bool(
                getattr(caps, "nvidia_native_hevc", False)
                or getattr(caps, "nvidia_native_h264", False)
                or getattr(caps, "nvidia_native_av1", False)
                or getattr(caps, "nvidia_native_codecs", None)
            )
            if has_explicit_native_caps:
                av1_ok = bool(caps.nvidia_native_av1)
                hevc_ok = bool(caps.nvidia_native_hevc)
                h264_ok = bool(caps.nvidia_native_h264)
            elif getattr(caps, "nvidia_legacy_cuda", False) and (
                caps.nvidia_av1_nvenc or caps.nvidia_hevc_nvenc or caps.nvidia_h264_nvenc
            ):
                av1_ok = bool(caps.nvidia_av1_nvenc)
                hevc_ok = bool(caps.nvidia_hevc_nvenc)
                h264_ok = bool(caps.nvidia_h264_nvenc)
            else:
                av1_ok = False
                hevc_ok = False
                h264_ok = False
        else:
            av1_ok = bool(caps.nvidia_av1_nvenc)
            hevc_ok = bool(caps.nvidia_hevc_nvenc)
            h264_ok = bool(caps.nvidia_h264_nvenc)

        items: list[tuple[str, str]] = []

        # Target items:

        # - AV1 — 10-bit (only if GPU and backend support it; disabled on Pascal P400)

        # - H.265 — Main10 (10-bit)

        # - H.264 — 8-bit SDR

        # - H.265 — 8-bit SDR

        if av1_ok:

            items.append(("AV1 — 10-bit", "av1"))

        if hevc_ok:

            items.append(("H.265 — Main10 (10-bit)", "hevc_main10"))

        if h264_ok:

            items.append(("H.264 — 8-bit SDR", "h264"))

        if hevc_ok:

            items.append(("H.265 — 8-bit SDR", "hevc_sdr"))



        if not items:

            items = [(tr("Brak NVENC"), "none")]



        self.cmb_nvidia_codec.blockSignals(True)

        self.cmb_nvidia_codec.clear()

        for label, data in items:

            self.cmb_nvidia_codec.addItem(tr(label), data)



        target_idx = -1

        if current_val:

            c_norm = str(current_val).strip().lower()

            if "av1" in c_norm:

                target_idx = self.cmb_nvidia_codec.findData("av1")

            elif "264" in c_norm or "avc" in c_norm:

                target_idx = self.cmb_nvidia_codec.findData("h264")

            elif "sdr" in c_norm:

                target_idx = self.cmb_nvidia_codec.findData("hevc_sdr")

            elif "main10" in c_norm or "hdr" in c_norm or "hevc" in c_norm or "265" in c_norm:

                target_idx = self.cmb_nvidia_codec.findData("hevc_main10")



        if target_idx < 0:

            idx_hevc = self.cmb_nvidia_codec.findData("hevc_main10")

            target_idx = idx_hevc if idx_hevc >= 0 else 0



        self.cmb_nvidia_codec.setCurrentIndex(target_idx)

        self.cmb_nvidia_codec.blockSignals(False)

        self._update_nvidia_cuda_precision_notice()



    def _update_nvidia_cuda_precision_notice(self) -> None:
        """Show 8-bit composition warning when NVIDIA CUDA is paired with a 10-bit codec."""
        if not hasattr(self, "lbl_nvidia_cuda_10bit_info"):
            return
        backend = (
            (self.cmb_nvidia_backend.currentData() or "")
            if hasattr(self, "cmb_nvidia_backend") and self.cmb_nvidia_backend.count() > 0
            else ""
        )
        codec = (
            str(self.cmb_nvidia_codec.currentData() or "").strip().lower()
            if hasattr(self, "cmb_nvidia_codec") and self.cmb_nvidia_codec.count() > 0
            else ""
        )
        self.lbl_nvidia_cuda_10bit_info.setVisible(
            backend == "legacy_cuda" and codec in ("hevc_main10", "av1")
        )

    def _populate_nvidia_backends(self) -> None:

        """Populate cmb_nvidia_backend with only genuinely usable NVIDIA backends."""

        if not hasattr(self, "cmb_nvidia_backend"):

            return



        from src.ffmpeg.backend_capabilities import query_backend_capabilities

        caps = query_backend_capabilities()



        items: list[tuple[str, str]] = []

        if caps.nvidia_native_d3d11:

            items.append(("NVIDIA Native D3D11", "native_d3d11"))

        if caps.nvidia_legacy_cuda:

            items.append(("NVIDIA CUDA", "legacy_cuda"))



        if not items:

            items = [(tr("NVIDIA (niedostępny)"), "none")]



        self.cmb_nvidia_backend.blockSignals(True)

        self.cmb_nvidia_backend.clear()

        for label, data in items:

            self.cmb_nvidia_backend.addItem(tr(label), data)

        self.cmb_nvidia_backend.setCurrentIndex(0)

        self.cmb_nvidia_backend.blockSignals(False)

        self._update_nvidia_cuda_precision_notice()

    def _populate_generic_adapters(
        self,
        preserve_selection: bool = True,
        requested_adapter: Optional[str] = None,
    ) -> int:
        """Populate cmb_generic_adapter with Auto and available hardware D3D11 adapters."""
        if not hasattr(self, "cmb_generic_adapter"):
            return 0

        current_val = requested_adapter if requested_adapter is not None else (
            (self.cmb_generic_adapter.currentData() or "auto")
            if preserve_selection and self.cmb_generic_adapter.count() > 0
            else "auto"
        )

        hw_adapters: list = []
        try:
            from src.ffmpeg.generic_d3d11 import (
                encode_adapter_selector,
                enumerate_adapters,
                format_adapter_display_name,
            )
            adapters = enumerate_adapters()
            hw_adapters = [a for a in adapters if not (a.info or {}).get("is_software")]
        except Exception:
            hw_adapters = []

        self._generic_hw_adapters = hw_adapters
        self._generic_hw_adapter_count = len(hw_adapters)

        items: list[tuple[str, str]] = [("Auto", "auto")]
        seen_labels: dict[str, int] = {}
        for ad in hw_adapters:
            disp = format_adapter_display_name(ad.name)
            seen_labels[disp] = seen_labels.get(disp, 0) + 1
        emitted_labels: dict[str, int] = {}
        for ad in hw_adapters:
            disp = format_adapter_display_name(ad.name)
            if seen_labels.get(disp, 0) > 1:
                emitted_labels[disp] = emitted_labels.get(disp, 0) + 1
                disp = f"{disp} ({ad.luid})"
            items.append((disp, encode_adapter_selector(ad)))

        self.cmb_generic_adapter.blockSignals(True)
        self.cmb_generic_adapter.clear()
        for label, data in items:
            self.cmb_generic_adapter.addItem(label, data)

        target_idx = 0
        if current_val and str(current_val).strip().lower() != "auto":
            found = self._find_generic_adapter_combo_index(str(current_val))
            if found >= 0:
                target_idx = found
        self.cmb_generic_adapter.setCurrentIndex(target_idx)
        self.cmb_generic_adapter.blockSignals(False)

        if hasattr(self, "lbl_generic_adapter") and hasattr(self, "cmb_encoder"):
            enc = (self.cmb_encoder.currentText() or "").strip().lower()
            show_row = (enc == "generic") and (len(hw_adapters) >= 2)
            self.lbl_generic_adapter.setVisible(show_row)
            self.cmb_generic_adapter.setVisible(show_row)
        return len(hw_adapters)

    def _find_generic_adapter_combo_index(self, requested: str) -> int:
        """Resolve a saved/queued generic_adapter value to an item index (resilient across reboots)."""
        if not hasattr(self, "cmb_generic_adapter"):
            return -1
        req = str(requested or "").strip()
        if not req or req.lower() == "auto":
            return self.cmb_generic_adapter.findData("auto")
        idx = self.cmb_generic_adapter.findData(req)
        if idx >= 0:
            return idx
        idx_txt = self.cmb_generic_adapter.findText(req)
        if idx_txt >= 0:
            return idx_txt
        hw_adapters = getattr(self, "_generic_hw_adapters", None) or []
        if hw_adapters:
            try:
                from src.ffmpeg.generic_d3d11 import encode_adapter_selector, select_adapter
                matched = select_adapter(hw_adapters, req)
                if matched is not None:
                    return self.cmb_generic_adapter.findData(encode_adapter_selector(matched))
            except Exception:
                pass
        return -1

    @staticmethod
    def _format_hw_summary_label(adapter_name: Any, encoder_name: Any) -> str:
        """Format concise GPU + encoder label for export status display."""
        ad = str(adapter_name or "").strip()
        enc = str(encoder_name or "").strip()
        if not ad and not enc:
            return ""
        if ad:
            try:
                from src.ffmpeg.generic_d3d11 import format_adapter_display_name
                ad = format_adapter_display_name(ad)
            except Exception:
                pass
        if ad and enc:
            return tr("GPU: {0} ({1})", ad, enc)
        if ad:
            return tr("GPU: {0}", ad)
        return tr("Enkoder: {0}", enc)

    def _current_export_hw_label(self) -> str:
        """Return active/finished GPU+encoder label when Generic/native routing provides one."""
        saved = str(getattr(self, "_active_export_hw_label", "") or "").strip()
        if saved:
            return saved
        if not getattr(self, "_rendering", False):
            return ""
        ctrl = getattr(self, "_controller", None)
        holder = getattr(ctrl, "render_process_holder", None) if ctrl is not None else None
        if isinstance(holder, dict) and (holder.get("actual_backend") == "generic_d3d11" or holder.get("actual_adapter")):
            return self._format_hw_summary_label(holder.get("actual_adapter"), holder.get("actual_encoder"))
        return ""

