"""Mixin for preview generation, compositing queue, scaling, and PIL to QImage conversion.
"""

from __future__ import annotations

import os
import time
import queue

import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QImage
from PIL import Image, ImageDraw

from src.overlay_renderer import (
    prepare_overlay_frame_data,
    build_chart_data,
    render_preview,
    compose_overlay,
)
from src.video_helpers import extract_frame
from src.benchmark import BenchmarkTracker
from src.telemetry_resolver import distance_max_m, resolve_distance_samples
from src.telemetry_compass_hybrid import hybrid_enabled, is_compass_active
from src.gui.qt.i18n import tr

try:
    from PySide6.QtMultimedia import QMediaPlayer
    _QT_MULTIMEDIA_AVAILABLE = True
except ImportError:
    _QT_MULTIMEDIA_AVAILABLE = False


class PreviewMixin:
    # ── Multi-file preview time resolution (ETAP 4A) ─────────────────────
    # Three distinct times exist at any moment and must never be conflated:
    #   GLOBAL  — position on the compressed project axis (seek bar),
    #   LOCAL   — position inside the currently loaded MP4 (decoder),
    #   ABSOLUTE— real telemetry timestamp (FIT/GPMF/GPX).
    #   global_time -> active clip -> local_time (decoder) -> absolute (telemetry)

    def _resolve_preview_time(self, global_time: float) -> dict:
        """Resolve a GLOBAL preview time to clip / local / absolute.

        Returns a dict with keys:
            global_time (float), clip_index (int|None), clip (VideoClip|None),
            local_time (float), absolute_dt (datetime|None).
        When no timeline exists (legacy single-file) it reduces to
        ``local == global`` and ``absolute == start_dt_utc + global``.
        """
        g = float(global_time if global_time is not None else 0.0)
        timeline = getattr(self, "video_timeline", None)
        if timeline is not None and timeline.clip_count:
            idx, local = timeline.global_to_clip(g)
            clip = timeline.clips[idx] if idx is not None else None
            abs_dt = timeline.clip_local_to_absolute(
                idx, local, base_dt=self.telemetry.start_dt_utc
            )
            return {
                "global_time": g,
                "clip_index": idx,
                "clip": clip,
                "local_time": local,
                "absolute_dt": abs_dt,
            }
        # Legacy single-file fallback.
        abs_dt = None
        if getattr(self.telemetry, "start_dt_utc", None):
            abs_dt = self.telemetry.start_dt_utc + timedelta(seconds=g)
            if abs_dt.tzinfo is None:
                abs_dt = abs_dt.replace(tzinfo=timezone.utc)
        return {
            "global_time": g,
            "clip_index": 0,
            "clip": None,
            "local_time": g,
            "absolute_dt": abs_dt,
        }

    def _local_to_global(self, local_time: float) -> float:
        """Convert the player's LOCAL position to GLOBAL project time."""
        idx = getattr(self, "_active_preview_clip_index", None)
        timeline = getattr(self, "video_timeline", None)
        if timeline is not None and getattr(timeline, "clip_count", 0):
            return timeline.clip_local_to_global(idx, local_time)
        return float(local_time)

    def _log_preview_clip_switch(
        self, idx: int, global_time: float, local_time: float,
        absolute_dt, clip,
    ) -> None:
        """Diagnostic logged once per clip switch (not per frame)."""
        total = getattr(self.video_timeline, "clip_count", 0)
        abs_txt = (
            absolute_dt.isoformat(timespec="milliseconds")
            if absolute_dt is not None else "N/A"
        )
        source = getattr(clip, "timestamp_source", "?")
        quality = getattr(clip, "timestamp_quality", "?")
        print(
            f"[MultiFile Preview] Switch clip {idx + 1}/{total} "
            f"global={global_time:.3f} local={local_time:.3f} "
            f"absolute={abs_txt} source={source} quality={quality}",
            flush=True,
        )

    def _is_nvidia_native_preview_active(self) -> bool:
        """Return True if NVIDIA Native D3D11 backend is currently selected in RenderTab."""
        try:
            render_tab = getattr(getattr(self, "ui", None), "render_tab", None)
            if render_tab is not None:
                enc = render_tab.cmb_encoder.currentText().strip().lower()
                if enc == "auto":
                    from src.ffmpeg_pipeline import detect_best_encoder
                    enc = detect_best_encoder().lower()
                if enc in ("nv", "nvidia"):
                    return render_tab.cmb_nvidia_backend.currentData() == "native_d3d11"
        except Exception:
            pass
        return False

    def _close_native_preview_renderer(self) -> None:
        """Release native D3D11 preview renderer resources."""
        renderer = getattr(self, "_nv_native_preview_renderer", None)
        self._nv_native_preview_renderer = None
        if renderer is not None:
            # GUI never waits for a D3D readback; the renderer serializes its own close.
            threading.Thread(target=renderer.close, name="CloseNativePreview", daemon=True).start()

    def _preview_ensure_active_clip(
        self, clip_index, clip, local_time: float, global_time: float = 0.0
    ) -> bool:
        """Switch the preview decoder source only when the clip changed.

        Returns True when a source switch happened (and, for QMediaPlayer, a
        seek is deferred to ``_on_media_status_changed``).
        """
        active = getattr(self, "_active_preview_clip_index", None)
        if clip_index is None or clip is None:
            return False
        if active == clip_index:
            return False
        self._log_preview_clip_switch(
            clip_index,
            global_time,
            local_time,
            getattr(clip, "absolute_start_dt", None),
            clip,
        )
        # Unify generation tracking & transition state for both MPV and QMedia
        self._source_generation = getattr(self, "_source_generation", 0) + 1
        self._source_transition_in_progress = True
        self._expected_source_path = str(clip.path)

        if self.is_using_mpv():
            try:
                self._mpv_pending_seek_s = float(local_time)
                # Open the new file directly AT the target: its first frame
                # (local 0) may lie in a removed region and must never flash.
                start_s = max(0.0, float(local_time))
                try:
                    if start_s > 0.0:
                        self.mpv_player.loadfile(str(clip.path), "replace", start=f"{start_s:.6f}")
                    else:
                        self.mpv_player.play(str(clip.path))
                except Exception:
                    self.mpv_player.play(str(clip.path))
                # Set pause state matching current playback mode
                if not self._playing:
                    self.mpv_player.pause = True
                else:
                    self.mpv_player.pause = False
            except Exception as exc:
                print(f"[MultiFile Preview] MPV source switch failed: {exc}", flush=True)
                self._source_transition_in_progress = False
        elif _QT_MULTIMEDIA_AVAILABLE and hasattr(self, "media_player"):
            try:
                # QMediaPlayer loads asynchronously — record the target seek
                # and apply it in _on_media_status_changed after loading.
                self._pending_seek_ms = int(max(0.0, float(local_time) * 1000.0))
                self.media_player.setSource(
                    QUrl.fromLocalFile(str(clip.path))
                )
            except Exception as exc:
                print(f"[MultiFile Preview] QMedia source switch failed: {exc}", flush=True)
                self._source_transition_in_progress = False
        self._active_preview_clip_index = clip_index
        return True


    def _start_compositing_worker(self) -> None:
        """Worker: odbiera PIL Image z kolejki i kompozytuje w tle."""
        def worker() -> None:
            while self._comp_worker_running:
                try:
                    task = self._comp_queue.get(timeout=0.2)
                    if task is None:
                        break
                    pil_img, seek_seconds = task
                    # Compositing w tle — nie blokuje GUI
                    self._render_preview_from_pil(pil_img, seek_seconds)
                except queue.Empty:
                    continue
                except Exception as e:
                    print(f"[CompWorker] {e}", flush=True)

        self._comp_thread = threading.Thread(target=worker, daemon=True)
        self._comp_thread.start()

    def _on_video_frame(self, frame) -> None:
        """Szybki handler — tylko zapisz klatkę, compositing w workerze."""
        if getattr(self, "_preview_telemetry_loading", False):
            return
        if self._preview_mode == "gpu_video":
            return

        # ── KLUCZOWA OPTYMALIZACJA: wczesny return gdy worker jest zajęty ──
        # Nie wywołujemy frame.toImage() ani nie kopiujemy 33MB VRAM->RAM gdy kolejka jest pełna!
        if self._comp_queue.full():
            return

        # Frame-dropping podczas playbacku
        if self._playing:
            self._frame_counter += 1
            if self._frame_counter % self._composite_every_n != 0:
                return

        # FIX D (early): discard all frames while a source switch is in flight.
        # The old HEVC demuxer can keep delivering decoded frames after
        # setSource() is called; accepting them would feed stale position()
        # values into _local_to_global and produce garbage global timestamps
        # (root cause of the 84:59 display regression).
        if getattr(self, "_source_transition_in_progress", False):
            return

        bt = BenchmarkTracker.get_instance()
        bt.start_timer("video_decode")
        try:
            qimg = frame.toImage()
            if qimg is None or qimg.isNull():
                return
            self.last_src_qimg = qimg
            from src.project_load_log import is_load_logging_active, record_milestone
            if is_load_logging_active():
                record_milestone("first_visible_frame", detail="qmediaplayer first video frame")

            # Seek pending → pauzuj po pierwszej klatce
            if self._seek_pending:
                self._seek_pending = False
                if not self._playing:
                    self.media_player.pause()

            # Skaluj i konwertuj QImage → PIL szybko w GUI wątku (~1-2ms)
            # Resztę robi worker.
            preview_qimg = self._scale_qimg_to_preview(qimg)
            pil_img = self._qimage_to_pil(preview_qimg)
            self.last_src_pil = pil_img
            # QMediaPlayer reports the LOCAL position of the active clip;
            # map it back to the GLOBAL project axis (ETAP 4A).
            local_ts = self.media_player.position() / 1000.0

            # FIX D: secondary guards against stale position() values that
            # slip through after the transition flag is cleared:
            # (a) Bilateral clip-duration check: local_ts must not exceed the
            #     canonical clip duration by more than 1 s.  The old decoder
            #     can briefly report its last-known position which may equal
            #     the GLOBAL start of the new clip (e.g. 2549 s for clip 2),
            #     yielding a bogus global_ts = 2*global_start ≈ 5098 s = 84:58.
            # (b) Source path identity: the player source must match the clip
            #     we expect to be decoding.
            _idx_d = getattr(self, "_active_preview_clip_index", None)
            _tl_d = getattr(self, "video_timeline", None)
            if _tl_d is not None and _idx_d is not None and 0 <= _idx_d < _tl_d.clip_count:
                _clip_d = _tl_d.clips[_idx_d]
                if local_ts > _clip_d.duration_s + 1.0:
                    from src.sc_h_env import sc_h_env
                    if sc_h_env("MULTIFILE_DEBUG", "0") == "1":
                        print(
                            f"[MFPreview] frame DISCARD stale pos "
                            f"local_ts={local_ts:.3f}s "
                            f"clip_dur={_clip_d.duration_s:.3f}s idx={_idx_d}",
                            flush=True,
                        )
                    return
                _exp_path = getattr(self, "_expected_source_path", None)
                if _exp_path is not None:
                    try:
                        import os as _os_d2
                        _act = self.media_player.source().toLocalFile()
                        if _act and (
                            _os_d2.path.normcase(_os_d2.path.abspath(_act))
                            != _os_d2.path.normcase(_os_d2.path.abspath(_exp_path))
                        ):
                            return  # frame from wrong source
                    except Exception:
                        pass

            global_ts = self._local_to_global(local_ts)
            self.last_preview_ts = global_ts

            # Push do kolejki workera — compositing w tle
            try:
                self._comp_queue.get_nowait()
            except queue.Empty:
                pass
            self._comp_queue.put((pil_img, global_ts))
        finally:
            bt.stop_timer("video_decode")

    def _on_media_status_changed(self, status: Any) -> None:  # noqa: C901
        """Handle QMediaPlayer status changes for multi-file source switching.

        On ``LoadedMedia``/``BufferedMedia``: apply the pending seek that was
        recorded before ``setSource()`` was called and clear the transition
        flag (FIX B).

        On ``EndOfMedia``: apply a five-condition compound guard (FIX C) before
        advancing to the next clip:

        1. No source transition is in progress (``_source_transition_in_progress``
           is False) — setSource() was called very recently; the event is stale.
        2. EOF has not already been consumed for the current
           ``_source_generation`` (idempotency guard).
        3. ``_active_preview_clip_index`` is the expected clip index (sanity).
        4. ``media_player.source()`` matches ``_expected_source_path`` (identity
           guard — frame from wrong source cannot trigger clip advance).
        5. ``media_player.position()`` lies within ±1000 ms of the canonical
           clip duration from VideoTimeline (bilateral window guard — rejects
           both too-early spurious EOFs and stale old-decoder positions that
           happen to be >= clip_dur because the old clip was longer).

        Only when ALL five conditions are met is the EOF consumed and
        ``_on_media_end()`` deferred via ``QTimer.singleShot``.
        """
        try:
            from src.sc_h_env import sc_h_env
            from PySide6.QtMultimedia import QMediaPlayer as _QMP
            _dbg = sc_h_env("MULTIFILE_DEBUG", "0") == "1"

            if status in (_QMP.MediaStatus.LoadedMedia, _QMP.MediaStatus.BufferedMedia):
                # FIX B: new source confirmed loaded — clear transition flag so
                # frames and subsequent EndOfMedia events are processed normally.
                self._source_transition_in_progress = False
                pending = getattr(self, "_pending_seek_ms", None)
                if pending is not None:
                    self.media_player.setPosition(int(pending))
                    self._pending_seek_ms = None
                    # After setSource(), QMediaPlayer is in Stopped state.
                    # Resume play() if the project is in playback mode.
                    if self._playing:
                        self.media_player.play()

            elif status == _QMP.MediaStatus.EndOfMedia:
                # ── FIX C: Compound guard — all five conditions required ───
                cur_gen = getattr(self, "_source_generation", 0)
                cur_idx = getattr(self, "_active_preview_clip_index", None)
                timeline = getattr(self, "video_timeline", None)

                def _reject(reason: str) -> None:
                    if _dbg:
                        print(
                            f"[MFPreview] EOF REJECTED ({reason}) "
                            f"gen={cur_gen} idx={cur_idx}",
                            flush=True,
                        )

                # Guard 1: transition in progress
                if getattr(self, "_source_transition_in_progress", False):
                    _reject("transition_in_progress")
                    return

                # Guard 2: already consumed for this generation (idempotency)
                if getattr(self, "_eof_consumed_for_generation", -1) == cur_gen:
                    _reject("already_consumed")
                    return

                # Guards 3–5 require a known clip from the timeline
                if timeline is not None and cur_idx is not None and 0 <= cur_idx < timeline.clip_count:
                    clip = timeline.clips[cur_idx]

                    # Guard 4: source path identity
                    exp_path = getattr(self, "_expected_source_path", None)
                    if exp_path is not None:
                        try:
                            act_path = self.media_player.source().toLocalFile()
                            if act_path and (
                                _os_c.path.normcase(_os_c.path.abspath(act_path))
                                != _os_c.path.normcase(_os_c.path.abspath(exp_path))
                            ):
                                _reject(f"source_mismatch act={act_path}")
                                return
                        except Exception:
                            pass

                    # Guard 5: bilateral ±1000 ms window around canonical duration
                    # Uses VideoTimeline duration (frame-count based), NOT
                    # player.duration() (container-based, may differ by >1 s).
                    canonical_dur_ms = int(clip.duration_s * 1000)
                    player_pos_ms = self.media_player.position()
                    epsilon_ms = 1000
                    if abs(player_pos_ms - canonical_dur_ms) > epsilon_ms:
                        _reject(
                            f"position_outside_window "
                            f"pos={player_pos_ms}ms "
                            f"canonical={canonical_dur_ms}ms "
                            f"window=±{epsilon_ms}ms"
                        )
                        return

                # All guards passed — consume this generation's EOF
                self._eof_consumed_for_generation = cur_gen
                if _dbg:
                    print(
                        f"[MFPreview] EOF ACCEPTED gen={cur_gen} idx={cur_idx}",
                        flush=True,
                    )
                QTimer.singleShot(0, self._on_media_end)

        except Exception as exc:
            print(f"[MultiFile Preview] mediaStatusChanged: {exc}", flush=True)

    def _render_preview_from_pil(self, pil_img: Image.Image, seek_seconds: float) -> None:
        """Renderuje nakładki na PIL Image (wołane z wątku workera).

        Emituje gotowy QImage z powrotem do GUI (QueuedConnection).
        """
        self.src_img = pil_img
        self.last_src_pil = pil_img
        self.last_preview_ts = seek_seconds
        self._render_preview(seek_seconds)

    def set_preview_widget(self, widget: object) -> None:
        """Zapamiętuje instancję widgetu VideoPreview."""
        self.video_preview_widget = widget

    def refresh_preview_geometry_and_hud(self, force: bool = False) -> None:
        """Synchronizuje fizyczny rozmiar podglądu z VideoPreview i wykonuje natychmiastowy render."""
        preview_widget = getattr(self, "video_preview_widget", None)
        if preview_widget is not None and hasattr(preview_widget, "get_physical_video_rect"):
            try:
                if (hasattr(preview_widget, "is_geometry_ready") and preview_widget.is_geometry_ready()) or force:
                    prect = preview_widget.get_physical_video_rect()
                    dpr = preview_widget.get_dpr()
                    if prect.width() > 10 and prect.height() > 10:
                        self.set_preview_target_size(prect.width(), prect.height(), dpr=dpr)
                        return
            except (RuntimeError, Exception):
                pass
        if getattr(self, "video_path", None) and getattr(self, "_preview_target_w", None) and getattr(self, "_preview_target_h", None):
            self._render_preview()

    def set_preview_target_size(self, w: int, h: int, dpr: float = 1.0) -> None:
        """Ustawia docelowy fizyczny rozmiar podglądu 1:1 z geometrią obszaru wideo (DPI-aware)."""
        w = max(10, int(w))
        h = max(10, int(h))
        cur_w = getattr(self, "_preview_target_w", None)
        cur_h = getattr(self, "_preview_target_h", None)
        cur_dpr = getattr(self, "_preview_dpr", 1.0)
        size_changed = (cur_w != w or cur_h != h or abs(cur_dpr - dpr) > 1e-4)
        if size_changed:
            old_target = f"{cur_w}x{cur_h}@{cur_dpr:.2f}" if cur_w else "None"
            self._preview_target_w = w
            self._preview_target_h = h
            self._preview_dpr = dpr
            # The Preview map zoom changes only at 960*2**k; prepare that
            # zoom's tiles when the window crosses a bucket (missing only).
            # Never schedule background map preparation while an export is active.
            from src.project_preparation import contract as _prep_contract, preview_canvas_bucket
            _render_worker = getattr(self, "render_worker_thread", None)
            _export_running = (
                _prep_contract.export_active
                or bool(getattr(self, "_rendering", False))
                or (_render_worker is not None and _render_worker.is_alive())
            )
            if (cur_w is None or preview_canvas_bucket(cur_w) != preview_canvas_bucket(w)) \
                    and not _export_running \
                    and getattr(self, "project_ready", False) and hasattr(self, "_trigger_map_background_prefetch"):
                self._trigger_map_background_prefetch(reason="preview_zoom_bucket")
            new_target = f"{w}x{h}@{dpr:.2f}"
            # Invalidate cached render buffers/charts when preview size changes
            self._chart_data_cache = None
            from src.sc_h_env import sc_h_env
            if sc_h_env("PREVIEW_DEBUG") or sc_h_env("RENDER_DEBUG"):
                print(f"[PreviewInit] event=geometry_changed old_target={old_target} new_target={new_target} rerender={not getattr(self, '_playing', False) and bool(getattr(self, 'video_path', None))}", flush=True)
            if not getattr(self, "_playing", False) and getattr(self, "video_path", None):
                self._render_preview()



    def _invalidate_layout_visual_state(self) -> None:
        """Invalidate layout visual state and caches."""
        self._preview_visual_generation = getattr(self, "_preview_visual_generation", 0) + 1
        if hasattr(self, "indicator_bboxes") and isinstance(self.indicator_bboxes, dict):
            self.indicator_bboxes.clear()
        self._chart_data_cache = None
        if hasattr(self, "_prepare_cache") and isinstance(self._prepare_cache, dict):
            self._prepare_cache.clear()
        self.last_src_pil = None
        self.last_src_qimg = None

    def _scale_qimg_to_preview(self, qimg: QImage) -> QImage:
        """Skaluje QImage do `_preview_target_w` (zachowując proporcje)."""
        src_w, src_h = qimg.width(), qimg.height()
        target_w = getattr(self, "_preview_target_w", 960)
        target_h = getattr(self, "_preview_target_h", None)
        if target_h is None or target_h <= 0:
            target_h = max(1, int(src_h * target_w / src_w))
        if src_w == target_w and src_h == target_h:
            return qimg  # już wystarczająco małe
        return qimg.scaled(
            target_w, target_h,
            Qt.KeepAspectRatio,
            Qt.FastTransformation,
        )

    @staticmethod
    def _qimage_to_pil(qimg: QImage) -> Image.Image:
        """Konwertuje QImage → PIL Image (RGB). Handluje stride padding."""
        if qimg.format() != QImage.Format_RGB888:
            qimg = qimg.convertToFormat(QImage.Format_RGB888)
        w, h = qimg.width(), qimg.height()
        stride = qimg.bytesPerLine()
        raw = bytes(qimg.bits())
        if stride == w * 3:
            data = raw[: w * h * 3]
        else:
            rows = [raw[y * stride : y * stride + w * 3] for y in range(h)]
            data = b"".join(rows)
        return Image.frombuffer("RGB", (w, h), data, "raw", "RGB", 0, 1)

    def _build_prepare_cache(self) -> None:
        """Oblicza raz wartości zakresów (const dla całego wideo)."""
        if is_compass_active(self.layout):
            compass_cfg = self.layout.get("indicators", {}).get("compass", {})
            if not compass_cfg:
                for v in self.layout.get("indicators", {}).values():
                    if isinstance(v, dict) and is_compass_active(v):
                        compass_cfg = v
                        break
            self.telemetry._compass_cfg = dict(compass_cfg)
            self.telemetry.request_compass_preparation(compass_cfg, self.signals.sig_compass_prepared.emit)
        # Export start reuses the IMU roll timelines of enabled Lean gauges;
        # prepare them in the background like the compass instead of at Start.
        if hasattr(self.telemetry, "request_lean_preparation"):
            for lean_key, lean_cfg in self.layout.get("indicators", {}).items():
                if (isinstance(lean_cfg, dict) and lean_cfg.get("enabled", True)
                        and (lean_cfg.get("form") == "lean" or lean_key == "lean_indicator")
                        and str(lean_cfg.get("source", "gyro")).strip().lower() != "grade"):
                    lean_axis = str(lean_cfg.get("axis", "x")).strip().lower()
                    self.telemetry.request_lean_preparation(
                        lean_axis if lean_axis in ("x", "y", "z") else "x",
                        float(lean_cfg.get("lean_smoothing_s", 0.0) or 0.0))
        spd = self.telemetry.speed_samples or []
        trk = self.telemetry.track_samples or []
        alt = self.telemetry.alt_samples or []
        gpx_spd = self.telemetry.gpx_speed_samples or []
        gpx_trk = self.telemetry.gpx_track_samples or []
        gpx_alt = self.telemetry.gpx_alt_samples or []
        fit_data = self.telemetry.fit_data or {}

        # Odczytać źródła z layoutu (tak samo jak prepare_overlay_frame_data)
        indic = self.layout.get("indicators", {})

        # max_distance_m — per source
        max_dist = None
        dist_ind = indic.get("dist_visual") or indic.get("dist_text") or indic.get("fit_distance_text") or {}
        dist_src = dist_ind.get("source", "fit" if "fit_distance_text" in indic else "gpmf")
        if dist_src == "gpx":
            trk_for_range = gpx_trk
        elif dist_src == "fit":
            trk_for_range = resolve_distance_samples("fit", fit_data=fit_data)
        else:
            trk_for_range = trk
        max_dist = distance_max_m(trk_for_range)

        # max_speed_kmh — per source
        max_spd = None
        spd_ind = indic.get("speed_visual") or indic.get("speed_text") or indic.get("fit_speed_text") or indic.get("fit_enhanced_speed_text") or {}
        spd_src = spd_ind.get("source", "fit" if ("fit_speed_text" in indic or "fit_enhanced_speed_text" in indic) else "gpmf")
        if spd_src == "gpx":
            spd_for_range = gpx_spd or spd
        elif spd_src == "fit":
            spd_for_range = fit_data.get("speed", []) or spd
        else:
            spd_for_range = spd
        if spd_for_range:
            vals = [s for _, s in spd_for_range]
            if vals:
                max_spd = max(vals)

        # min_alt / max_alt — per source
        min_a = max_a = None
        alt_ind = indic.get("alt_visual") or indic.get("alt_text") or indic.get("fit_altitude_text") or indic.get("fit_enhanced_altitude_text") or {}
        alt_src = alt_ind.get("source", "fit" if ("fit_altitude_text" in indic or "fit_enhanced_altitude_text" in indic) else "gpmf")
        if alt_src == "gpx":
            alt_for_range = gpx_alt_s = gpx_alt or alt
        elif alt_src == "fit":
            alt_for_range = fit_alt_s = fit_data.get("alt", []) or alt
        else:
            alt_for_range = alt
        if alt_for_range:
            alts = [a for _, a in alt_for_range]
            if alts:
                min_a = min(alts)
                max_a = max(alts)

        auto_ranges = {}
        try:
            from src.indicators.frame_data import compute_indicator_auto_ranges
            auto_ranges = compute_indicator_auto_ranges(
                self.layout,
                speed_samples=spd,
                track_samples=trk,
                alt_samples=alt,
                iso_samples=getattr(self.telemetry, "iso_samples", None),
                exposure_samples=getattr(self.telemetry, "exposure_samples", None),
                temperature_samples=getattr(self.telemetry, "temperature_samples", None),
                gpx_speed_samples=gpx_spd,
                gpx_track_samples=gpx_trk,
                gpx_alt_samples=gpx_alt,
                gpx_power_samples=getattr(self.telemetry, "gpx_power_samples", None),
                gpx_atemp_samples=getattr(self.telemetry, "gpx_atemp_samples", None),
                gpx_hr_samples=getattr(self.telemetry, "gpx_hr_samples", None),
                gpx_cad_samples=getattr(self.telemetry, "gpx_cad_samples", None),
                fit_data=fit_data,
            )
        except Exception:
            auto_ranges = {}

        self._prepare_cache = {
            "max_distance_m": max_dist,
            "max_speed_kmh": max_spd,
            "min_alt": min_a,
            "max_alt": max_a,
            "auto_ranges": auto_ranges,
        }

    def _on_compass_prepared(self, token) -> None:
        # Readiness is re-evaluated on every completion, including the early
        # returns below (a stale token starts a new computation instead).
        if hasattr(self, "_notify_readiness_changed"):
            self._notify_readiness_changed()
        if not is_compass_active(self.layout):
            return
        cfg = self.layout.get("indicators", {}).get("compass", {})
        if not cfg:
            for v in self.layout.get("indicators", {}).values():
                if isinstance(v, dict) and is_compass_active(v):
                    cfg = v
                    break
        if token != self.telemetry._compass_token or self.telemetry._compass_result is None:
            result = self.telemetry.request_compass_preparation(cfg, self.signals.sig_compass_prepared.emit)
            if result is None:
                return
        prep = self._hud_prep_current() if hasattr(self, "_hud_prep_current") else None
        if prep is not None and prep.state_of("compass") == "active":
            self._hud_prep_finish_compass(prep, self.telemetry._compass_result)
        self._render_preview()

    def _render_preview(self, seek_seconds: float | None = None) -> None:
        import threading
        lock = self.__dict__.setdefault("_preview_schedule_lock", threading.Lock())
        # Ensure we only have one background render at a time to prevent queue buildup
        with lock:
            if getattr(self, "_preview_is_rendering", False):
                # Coalesce into one follow-up render. A request without a
                # seek (e.g. the preview resized when its tab became
                # visible) used to be dropped here, leaving a HUD rendered
                # at the old, smaller size until the next seek.
                self._preview_pending_seek = seek_seconds
                self._preview_rerender_pending = True
                return
            self._preview_is_rendering = True
            self._preview_pending_seek = None
            self._preview_rerender_pending = False

        def _worker():
            try:
                self._render_preview_sync(seek_seconds)
            finally:
                with lock:
                    self._preview_is_rendering = False
                    again = getattr(self, "_preview_rerender_pending", False)
                    pending = getattr(self, "_preview_pending_seek", None)
                    self._preview_rerender_pending = False
                if again:
                    self._render_preview(pending)
                    
        threading.Thread(target=_worker, daemon=True).start()

    def _render_preview_sync(self, seek_seconds: float | None = None) -> None:
        """Renderuje podgląd nakładki i wysyła QImage do GUI."""
        load_generation = getattr(self, "_project_load_generation", 0)
        # Async map: expose the prepared MapContext to the map renderers so
        # they show the overview/placeholder instead of blocking on tiles.
        try:
            from src.indicators.map_prepare import set_current_map_context
            set_current_map_context(getattr(self, "map_context", None))
        except Exception:
            pass
        bt = BenchmarkTracker.get_instance()
        bt.start_timer("preview_cycle")
        bt.count("preview_frames")
        try:
            if not self.video_path:
                return
            if getattr(self, "_preview_telemetry_loading", False):
                return

            # ── ETAP 4A: resolve GLOBAL preview time → clip/local/absolute ──
            # GLOBAL -> active clip -> LOCAL time (decoder) -> ABSOLUTE (telemetry).
            res = self._resolve_preview_time(
                seek_seconds if seek_seconds is not None
                else getattr(self, "last_preview_ts", 0.0)
            )
            global_time = res["global_time"]
            local_time = res["local_time"]
            clip_index = res["clip_index"]
            clip = res["clip"]
            target_dt = res["absolute_dt"]
            from src.telemetry_resolver import presentation_debug
            self._presentation_generation = getattr(self, '_presentation_generation', 0) + 1
            presentation_debug('preview_begin', generation=self._presentation_generation,
                               global_time=global_time, local_time=local_time, target_dt=target_dt)

            target_w = getattr(self, "_preview_target_w", 960)
            target_h = getattr(self, "_preview_target_h", None)
            if target_h is None or target_h <= 0:
                vw = getattr(self, "video_width", 0) or (self.video_info.get("width", 0) if isinstance(getattr(self, "video_info", None), dict) else 0) or self.layout.get("width", 16) or 16
                vh = getattr(self, "video_height", 0) or (self.video_info.get("height", 0) if isinstance(getattr(self, "video_info", None), dict) else 0) or self.layout.get("height", 9) or 9
                target_h = max(1, int(round(target_w * vh / vw))) if vw > 0 else 540

            if self.is_using_mpv():
                self.src_img = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
                self.last_src_pil = self.src_img
                if seek_seconds is not None:
                    self.last_preview_ts = global_time
            elif self._preview_mode == "gpu_video":
                self.src_img = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
                self.last_src_pil = self.src_img
                if seek_seconds is not None:
                    self.last_preview_ts = global_time
            else:
                if seek_seconds is not None:
                    last_ts = getattr(self, "last_preview_ts", -1.0)
                    if self.last_src_pil is None or abs(global_time - last_ts) > 0.05:
                        # Prefer QMediaPlayer path — hardware-accelerated decode
                        # (d3d11va on AMD, NVDEC on NVIDIA, QSV on Intel).
                        # QMediaPlayer delivers frames asynchronously via
                        # _on_video_frame → _render_preview_from_pil, which will
                        # call _render_preview again with the decoded frame already
                        # in self.last_src_pil / self.src_img.
                        if _QT_MULTIMEDIA_AVAILABLE and hasattr(self, "media_player"):
                            # Switch source only when the clip changed; seek the
                            # decoder to the clip's LOCAL time.
                            switched = self._preview_ensure_active_clip(
                                clip_index, clip, local_time, global_time
                            )
                            self._seek_pending = True
                            if not switched:
                                self.media_player.setPosition(
                                    max(0, int(local_time * 1000))
                                )
                            if not self._playing:
                                self.media_player.play()
                            self.last_preview_ts = global_time
                            # Use the last available frame while waiting for the
                            # new one to arrive from QMediaPlayer.
                            if self.last_src_pil is not None:
                                self.src_img = self.last_src_pil
                            else:
                                # No frame yet — create placeholder
                                self.src_img = Image.new(
                                    "RGBA",
                                    (target_w, target_h),
                                    (0, 0, 0, 0),
                                )
                                self.last_src_pil = self.src_img
                        else:
                            # Fallback: synchronous CPU decode via OpenCV / FFmpeg.
                            # extract_frame is multi-clip aware — it maps GLOBAL
                            # time internally to the right clip / local offset.
                            from src.video_helpers import extract_frame
                            frame = extract_frame(
                                self.video_paths or [self.video_path], global_time,
                                ffmpeg_exe=self.ffmpeg_exe or "ffmpeg",
                                ffprobe_exe=self.ffprobe_exe or "ffprobe",
                                target_w=target_w,
                                preferred_encoder=self.ui.render_tab.cmb_encoder.currentText() if getattr(self, "ui", None) and getattr(self.ui, "render_tab", None) else ""
                            )
                            if load_generation != getattr(self, "_project_load_generation", 0):
                                return
                            if frame:
                                if frame.size != (target_w, target_h):
                                    frame = frame.resize((target_w, target_h), Image.LANCZOS)
                                self.src_img = frame.convert("RGBA")
                                self.last_src_pil = self.src_img
                                self.last_preview_ts = global_time
                elif self.last_src_pil is not None:
                    self.src_img = self.last_src_pil


            try:
                src_w, src_h = self.src_img.size
                if src_w < 10 or src_h < 10:
                    return

                date_txt, time_txt = "----.--.--", "--:--:--"
                overlay_data = None

                if target_dt is None and self.telemetry.start_dt_utc:
                    # Legacy fallback (no timeline / no clip absolute start):
                    # start_dt_utc + global time.
                    target_dt = self.telemetry.start_dt_utc + timedelta(seconds=global_time)
                    if target_dt.tzinfo is None:
                        target_dt = target_dt.replace(tzinfo=timezone.utc)

                from src.gui.preview_continuity import preview_layout_snapshot
                render_layout, render_signature = preview_layout_snapshot(self.layout)
                provider = getattr(self, "_prepared_hud_provider", None)
                if getattr(self, "_project_loading", False) or not getattr(self, "project_ready", False):
                    provider = None
                if provider is not None:
                    from src.ffmpeg.intel_native_exporter import intel_hud_data_layout, is_hud_provider_reusable
                    # The per-frame HUD model covers the whole ORIGINAL timeline and is
                    # addressed by original time, so cutting never invalidates it in the
                    # preview (the export derives its own frame-index view of the cuts).
                    _prov_cuts = (getattr(provider, "data_layout", None) or {}).get("cut_regions")
                    current_data_layout = intel_hud_data_layout(dict(self.layout,
                        cut_regions=list(_prov_cuts or [])))
                    if current_data_layout == getattr(provider, "data_layout", None):
                        pass
                    elif is_hud_provider_reusable(provider, current_data_layout):
                        provider.data_layout = current_data_layout
                    else:
                        provider = None
                if provider is None and getattr(self, "project_ready", False) and not getattr(self, "_project_loading", False):
                    live = getattr(self, "_live_preview_provider", None)
                    if (
                        live is not None
                        and not live.is_closed()
                        and getattr(live, "load_generation", None) == load_generation
                    ):
                        try:
                            live.refresh_for_layout(
                                self.layout,
                                source_token=self._hud_source_token() if hasattr(self, "_hud_source_token") else (load_generation,),
                            )
                            provider = live
                        except Exception as exc:
                            print(f"[LivePreview] refresh failed: {exc}", flush=True)
                if provider is None and getattr(self, "project_ready", False):
                    previous = getattr(self, "_preview_previous_hud_provider", None)
                    if (previous is not None and
                            getattr(self, "_preview_previous_source_token", None) == self._hud_source_token()):
                        from src.gui.preview_continuity import covered_preview_layout
                        render_layout = covered_preview_layout(render_layout, previous.data_layout)
                        provider = previous
                if provider is not None and provider is getattr(self, "_prepared_hud_provider", None):
                    self._last_ready_preview_layout = render_layout
                # Map tile loading runs asynchronously in the background.
                # Do NOT suppress the HUD provider during tile download,
                # as the map widget gracefully falls back to placeholders
                # while all other telemetry indicators remain immediately responsive.
                if provider is not None:
                    from src.prepared_hud_frames import HUDNotReady
                    try:
                        # The preview reads the same mmaps as an export: hold the provider while reading.
                        with provider.lease("preview"):
                            overlay_data = provider.at_time(global_time)
                            self._last_preview_hud_frame = provider.frame_index(global_time)
                    except HUDNotReady:
                        provider = None  # evicted and released meanwhile: wait for the new model
                if provider is not None:
                    target_dt = overlay_data["target_dt"]
                    date_txt, time_txt = overlay_data["date_text"], overlay_data["time_text"]
                    self._last_preview_hud_data = overlay_data
                else:
                    # Preparing/invalidated: video remains responsive; do not
                    # present stale numbers or resolve telemetry on the GUI path.
                    self._last_preview_hud_data = None

                # Pozycja dla kursora na wykresach (GLOBAL axis)
                current_position = (
                    global_time / max(1.0, self.video_duration_s)
                    if self.video_duration_s > 0
                    else 0.0
                )

                # Cut regions are marked on the Export-tab seek bar only; the
                # preview frame itself is never replaced by a cut overlay.
                self.indicator_bboxes.clear()

                bt.start_timer("overlay_rendering")
                try:
                    if overlay_data is not None:
                        native_rendered = False
                        if not getattr(provider, "is_live", False) and self._is_nvidia_native_preview_active():
                            try:
                                from src.gui.preview_continuity import preview_layout_snapshot
                                native_layout, native_signature = preview_layout_snapshot(render_layout)
                                if (
                                    getattr(self, "_nv_native_preview_renderer", None) is None
                                    or getattr(self, "_nv_native_preview_layout_signature", None) != native_signature
                                    or self._nv_native_preview_renderer.provider is not provider
                                ):
                                    from src.ffmpeg.nvidia_native_preview import NvidiaNativePreviewRenderer
                                    if getattr(self, "_nv_native_preview_renderer", None) is not None:
                                        try:
                                            self._nv_native_preview_renderer.close()
                                        except Exception:
                                            pass
                                    self._nv_native_preview_renderer = NvidiaNativePreviewRenderer(
                                        layout=native_layout, telemetry=self.telemetry, prepared_hud_provider=provider
                                    )
                                    self._nv_native_preview_layout_signature = native_signature

                                from src.prepared_native_hud import (
                                    apply_time_display_override_to_native_states,
                                    native_states,
                                )
                                with provider.lease("preview_native"):
                                    st = native_states(provider, provider.frame_index(global_time), 1)[0]
                                    apply_time_display_override_to_native_states([st], native_layout, provider)
                                renderer = self._nv_native_preview_renderer
                                native_qimg = renderer.render_state_qimage(st, target_w, target_h) if renderer else None
                                if native_qimg is not None and not native_qimg.isNull():
                                    hud_pil = Image.fromqimage(native_qimg)
                                    if self.is_using_mpv():
                                        preview = hud_pil
                                    else:
                                        preview = self.src_img.convert("RGBA").copy()
                                        preview.alpha_composite(hud_pil)
                                    native_rendered = True
                            except Exception as ex:
                                print(f"[NATIVE PREVIEW ERROR] {ex}", flush=True)
                                native_rendered = False

                        if not native_rendered:
                            preview = render_preview(
                                self.src_img, render_layout, self.font_path,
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
                                _bboxes=self.indicator_bboxes,
                                extra_indicators=overlay_data["extra_indicators"],
                                chart_data=overlay_data["chart_data"],
                                current_position=current_position,
                                gps_track=overlay_data["gps_track"],
                                map_heading=overlay_data.get("map_heading"),
                                target_dt=overlay_data["target_dt"],
                                start_dt_utc=overlay_data["start_dt_utc"],
                                elapsed_seconds=overlay_data["elapsed_seconds"],
                                avg_speed_kmh=overlay_data["avg_speed_kmh"],
                                inplace=self._playing,
                                async_map=True,
                                auto_ranges=overlay_data.get("auto_ranges"),
                                indicator_availability=overlay_data.get("indicator_availability"),
                                pending_indicators=overlay_data.get("pending_indicators"),
                            )
                    else:
                        # Check if preview already set (cut region or no telemetry)
                        try:
                            _ = preview
                        except NameError:
                            preview = None
                        if preview is None:
                            preview = self.src_img.convert("RGBA").copy()
                        self.indicator_bboxes.clear()
                finally:
                    bt.stop_timer("overlay_rendering")

                bt.start_timer("frame_conversion")
                try:
                    dpr = getattr(self, "_preview_dpr", 1.0)
                    # Konwertuj PIL Image → QImage (thread-safe, GUI wątek zrobi QPixmap)
                    if self.is_using_mpv():
                        img_rgba = preview.convert("RGBA")
                        data = img_rgba.tobytes("raw", "RGBA")
                        qimg = QImage(
                            data, img_rgba.width, img_rgba.height,
                            img_rgba.width * 4, QImage.Format_RGBA8888,
                        )
                        if dpr > 0:
                            qimg.setDevicePixelRatio(dpr)
                        qimg.nd = data
                    else:
                        data = preview.tobytes("raw", "RGBA")
                        qimg = QImage(
                            data, preview.width, preview.height,
                            preview.width * 4, QImage.Format_RGBA8888,
                        )
                        if dpr > 0:
                            qimg.setDevicePixelRatio(dpr)
                        qimg.nd = data

                finally:
                    bt.stop_timer("frame_conversion")

                if load_generation != getattr(self, "_project_load_generation", 0):
                    return
                # QImage metadata survives the queued Qt copy. A load can
                # supersede this frame after emit but before GUI delivery.
                # Reject a completed worker frame if the GUI changed the layout meanwhile.
                if preview_layout_snapshot(self.layout)[1] != render_signature:
                    return
                qimg.setText("SportCamHUD.layout_signature", render_signature)
                qimg.setText("SportCamHUD.load_generation", str(load_generation))
                if overlay_data is not None:
                    qimg.setText("SportCamHUD.hud_provider", str(id(provider)))
                    qimg.setText("SportCamHUD.hud_live", "1" if getattr(provider, "is_live", False) else "0")
                self.signals.sig_preview_frame_ready.emit(qimg)
                presentation_debug('preview_emitted', generation=self._presentation_generation,
                                   target_dt=target_dt)
                self.signals.sig_bboxes_ready.emit(
                    dict(self.indicator_bboxes),
                    self.src_img.width, self.src_img.height,
                )

            except Exception as e:
                import traceback
                traceback.print_exc()
                if load_generation == getattr(self, "_project_load_generation", 0):
                    prep = self._hud_prep_current()
                    if prep is not None:
                        prep.finish("hud_frame", error=str(e))
                    self.signals.sig_progress.emit(100, tr('Błąd podglądu HUD: {0}', f'{e}'))
        finally:
            bt.stop_timer("preview_cycle")
            # Periodically print summary during playback
            if self._playing and bt.counters["preview_frames"] % 150 == 0:
                bt.print_summary()
