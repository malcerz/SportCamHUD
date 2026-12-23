"""Mixin for MPV & QMediaPlayer playback setup, play/pause controls, seek, and tickers.
"""

from __future__ import annotations

import os
import time as _time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer, QUrl, Qt

from src.gui.qt.mpv_hwdec import (
    build_mpv_options,
    detect_preview_vendor,
    get_hwdec_diagnostics,
)
from src.gui.qt.mpv_hwdec import vendor_label as _vendor_label

from src.runtime_paths import get_app_root

_bundled_mpv = get_app_root() / "libmpv-2.dll"
_use_bundled_mpv = os.name == "nt" and _bundled_mpv.is_file()
_original_path = os.environ.get("PATH")
try:
    if _use_bundled_mpv:
        # python-mpv probes alternative DLL names using ctypes.find_library().
        # Restrict that probe to the application root and restore the process PATH.
        os.environ["PATH"] = str(_bundled_mpv.parent)
    import mpv
    if _use_bundled_mpv and not _bundled_mpv.samefile(mpv.backend._name):
        raise OSError(f"Unexpected libmpv module: {mpv.backend._name}")
    _MPV_AVAILABLE = True
except Exception:
    _MPV_AVAILABLE = False
finally:
    if _use_bundled_mpv:
        if _original_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = _original_path

try:
    from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QVideoSink
    _QT_MULTIMEDIA_AVAILABLE = True
except ImportError:
    _QT_MULTIMEDIA_AVAILABLE = False


class PlaybackMixin:
    def shutdown_playback(self) -> None:
        """Join preview users while their Qt widgets and native HWND still exist."""
        if getattr(self, "_playback_shutdown", False):
            return
        self._playing = False
        for timer in self.findChildren(QTimer):
            timer.stop()
        for name in ("_mpv_timer", "_cut_jump_timer", "_playback_timer"):
            timer = getattr(self, name, None)
            if timer is not None:
                timer.stop()
        self._comp_worker_running = False
        worker = getattr(self, "_comp_thread", None)
        if worker is not None:
            worker.join(timeout=5.0)
            if worker.is_alive():
                raise RuntimeError("Preview compositing worker did not stop")
        renderer = getattr(self, "_nv_native_preview_renderer", None)
        if renderer is not None:
            renderer.close()
            self._nv_native_preview_renderer = None
        player = getattr(self, "mpv_player", None)
        if player is not None:
            # python-mpv terminate() waits for its event thread and native core.
            player.terminate()
            self.mpv_player = None
        media = getattr(self, "media_player", None)
        if media is not None:
            media.stop()
            media.setVideoOutput(None)
            media.setSource(QUrl())
        self._playback_shutdown = True
        print("[PROC] playback stopped; MPV and compositing worker joined", flush=True)

    def is_using_mpv(self) -> bool:
        return self.mpv_player is not None

    def set_video_widget(self, widget: object, mpv_widget: object = None) -> None:
        """Ustawia widget QVideoWidget do natywnego odtwarzania sprzętowego."""
        self.video_widget = widget
        self.mpv_widget = mpv_widget or widget
        if _MPV_AVAILABLE and self.mpv_widget is not None:
            try:
                if getattr(self, "mpv_player", None):
                    try:
                        self.mpv_player.terminate()
                    except Exception:
                        pass

                # Resolve 'auto' to actual vendor for initialisation
                vendor = self.mpv_preview_vendor
                if vendor == "auto":
                    vendor = detect_preview_vendor()
                    self.mpv_preview_vendor = vendor  # remember resolved

                opts = build_mpv_options(vendor)
                self.mpv_player = mpv.MPV(
                    wid=str(int(self.mpv_widget.winId())),
                    **opts,
                )
                @self.mpv_player.property_observer("seekable")
                def _on_mpv_seekable(_name, value):
                    if value and getattr(self, "_mpv_pending_seek_s", None) is not None:
                        target = self._mpv_pending_seek_s
                        self._mpv_pending_seek_s = None
                        self._source_transition_in_progress = False
                        try:
                            self.mpv_player.seek(target, reference="absolute+exact")
                            if not getattr(self, "_playing", False):
                                self.mpv_player.pause = True
                        except Exception:
                            pass
                @self.mpv_player.property_observer("vo-configured")
                def _on_mpv_vo_configured(_name, value):
                    if value:
                        from src.project_load_log import is_load_logging_active, record_milestone
                        if is_load_logging_active():
                            record_milestone("first_visible_frame", detail="mpv vo-configured")
                @self.mpv_player.property_observer("time-pos")
                def _on_mpv_first_frame_pos(_name, value):
                    if value is not None:
                        from src.project_load_log import is_load_logging_active, record_milestone
                        if is_load_logging_active():
                            record_milestone("first_visible_frame", detail=f"mpv time-pos={float(value):.3f}s")
                label = _vendor_label(vendor)
                print(f"[Controller] MPV zinicjalizowany pomyślnie (GPU: {label}, "
                      f"hwdec={opts.get('hwdec','auto')})")
            except Exception as e:
                print(f"[Controller] Nie udało się zainicjalizować MPV: {e}. Używam QMediaPlayer.")
                self.mpv_player = None

        if not self.is_using_mpv():
            if self._preview_mode == "gpu_video" and _QT_MULTIMEDIA_AVAILABLE and hasattr(self, "media_player"):
                self.media_player.setVideoOutput(self.video_widget)

    def reinit_mpv(self, vendor: str) -> None:
        """Re-create the mpv player with a new GPU vendor selection.

        Preserves the current playback position and file so the preview
        continues seamlessly after the switch.
        """
        if not _MPV_AVAILABLE or not self.mpv_widget:
            return

        # Preserve the ACTIVE clip (multi-file) rather than always clip 0.
        current_file = self.video_path
        active = getattr(self, "_active_preview_clip_index", None)
        timeline = getattr(self, "video_timeline", None)
        if (
            timeline is not None and timeline.clip_count and active is not None
            and 0 <= active < timeline.clip_count
        ):
            current_file = timeline.clips[active].path
        current_pos = 0.0

        if self.mpv_player and current_file:
            try:
                current_pos = self.mpv_player.time_pos or 0.0
            except Exception:
                current_pos = 0.0
            try:
                self.mpv_player.terminate()
            except Exception:
                pass
            self.mpv_player = None
        self._mpv_timer = None

        self.mpv_preview_vendor = vendor
        self.set_video_widget(self.video_widget, self.mpv_widget)

        if self.mpv_player and current_file:
            self.mpv_player.play(str(current_file))
            self.mpv_player.pause = True
            try:
                self.mpv_player.time_pos = current_pos
            except Exception:
                pass
            # Emit a preview refresh to repaint HUD overlay (GLOBAL position).
            self._render_preview(self._local_to_global(current_pos))

    def _on_preview_accel_changed(self, vendor: str) -> None:
        """Handle the preview accelerator combo change from the UI."""
        if vendor == self.mpv_preview_vendor:
            return
        print(f"[Controller] Podgląd GPU zmieniony na: {_vendor_label(vendor)}")
        self.reinit_mpv(vendor)

    def _on_preview_mode_changed(self, mode: str) -> None:
        """Przełącza tryb podglądu (HUD Overlay vs Czyste Wideo GPU)."""
        self._preview_mode = mode
        if self.is_using_mpv():
            # mpv reports LOCAL position -> map back to GLOBAL for the HUD.
            self._render_preview(
                self._local_to_global(self.mpv_player.time_pos or 0.0)
            )
            return

        if not _QT_MULTIMEDIA_AVAILABLE or not hasattr(self, "media_player"):
            return
        if mode == "gpu_video" and self.video_widget:
            self.media_player.setVideoOutput(self.video_widget)
        else:
            self.media_player.setVideoOutput(self.video_sink)
            self._render_preview(
                self._local_to_global(self.media_player.position() / 1000.0)
            )

    def _setup_media_player(self) -> None:
        """Inicjalizuje QMediaPlayer + QVideoSink do podglądu wideo."""
        if not _QT_MULTIMEDIA_AVAILABLE:
            return
        self.media_player = QMediaPlayer()
        self.audio_output = QAudioOutput()
        self.media_player.setAudioOutput(self.audio_output)
        self.audio_output.setVolume(0)  # wyciszone

        # Jawnie utwórz QVideoSink i ustaw jako output — FFmpeg backend
        # nie tworzy domyślnego sinka (videoSink() zwraca None).
        self.video_sink = QVideoSink()
        self.video_sink.videoFrameChanged.connect(self._on_video_frame)
        self.media_player.setVideoOutput(self.video_sink)
        # ETAP 4A: multi-file source switch — apply the pending seek once the
        # new clip is loaded, and handle end-of-media (next clip / stop).
        self.media_player.mediaStatusChanged.connect(self._on_media_status_changed)

    def _on_seek_changed(self, seconds: float) -> None:
        """Użytkownik przesunął oś czasu (GLOBAL position of the project)."""
        # Exact frame boundary of the cut (no time margin): a position inside a
        # removed region shows the first frame after it.
        seconds = self._skip_cut_regions(seconds)
        self._cancel_cut_jump()
        self._playback_pos = seconds
        self._playback_frame = None
        self.signals.sig_seek_position.emit(seconds)

        # global -> clip -> local (decoder) / absolute (telemetry)
        res = self._resolve_preview_time(seconds)

        if self.is_using_mpv():
            # Switch source only when the active clip changed; seek MPV to the
            # LOCAL time of that clip (never the global project time).
            target_local = float(res["local_time"])
            switched = self._preview_ensure_active_clip(
                res["clip_index"], res["clip"], target_local, seconds
            )
            if not switched:
                if getattr(self, "_source_transition_in_progress", False):
                    # Transition in flight: update target seek for when it finishes loading
                    self._mpv_pending_seek_s = target_local
                else:
                    try:
                        if hasattr(self.mpv_player, "wait_for_property"):
                            try:
                                self.mpv_player.wait_for_property("seekable", lambda v: v is True, timeout=0.1)
                            except Exception:
                                pass
                        self.mpv_player.seek(target_local, reference="absolute+exact")
                        if not self._playing:
                            self.mpv_player.pause = True
                    except Exception as e:
                        self._mpv_pending_seek_s = target_local
                        print(f"[MPV Seek Error] {e}")
            else:
                try:
                    if hasattr(self.mpv_player, "wait_for_property"):
                        try:
                            self.mpv_player.wait_for_property("seekable", lambda v: v is True, timeout=0.2)
                        except Exception:
                            pass
                    self.mpv_player.seek(target_local, reference="absolute+exact")
                    if not self._playing:
                        self.mpv_player.pause = True
                    self._source_transition_in_progress = False
                    self._mpv_pending_seek_s = None
                except Exception as e:
                    self._mpv_pending_seek_s = target_local
                    self._source_transition_in_progress = True
                    print(f"[MPV Switch Seek Error] {e}")
            self._render_preview(seconds)
            return


        # QMediaPlayer seeking (source switch + local seek) is handled inside
        # _render_preview (hardware-accelerated via _on_video_frame callback).
        self._render_preview(seconds)

    def _on_playback_start(self) -> None:
        """Użytkownik kliknął Play — GPU-accelerated playback."""
        if not self.video_path or self.video_duration_s <= 0:
            return
        self._playing = True
        self._playback_frame = None
        self._frame_counter = 0
        self._composite_every_n = 3  # ograniczenie do ~10 FPS, aby zapobiec zamrożeniu CPU przy programowym QMediaPlayer

        if self.is_using_mpv():
            try:
                self.mpv_player.pause = False
                if self._mpv_timer is None:
                    self._mpv_timer = QTimer()
                    self._mpv_timer.timeout.connect(self._on_mpv_playback_tick)
                self._mpv_timer.start(33)  # ~30 FPS HUD update
            except Exception as e:
                print(f"[MPV Play Error] {e}")
            return

        if _QT_MULTIMEDIA_AVAILABLE and hasattr(self, "media_player"):
            self.media_player.play()

    def _on_playback_stop(self) -> None:
        """Użytkownik kliknął Stop."""
        self._playing = False
        self._cancel_cut_jump()
        fps = float(getattr(self, "fps", 30.0) or 30.0)
        curr_s = float(getattr(self, "_playback_pos", 0.0) or 0.0)
        self._playback_frame = int(round(curr_s * fps))

        if self.is_using_mpv():
            try:
                self.mpv_player.pause = True
            except Exception:
                pass
            if self._mpv_timer is not None:
                self._mpv_timer.stop()
            return

        if _QT_MULTIMEDIA_AVAILABLE and hasattr(self, "media_player"):
            self.media_player.pause()
        if self._playback_timer is not None:
            try:
                self._playback_timer.stop()
            except Exception:
                pass
            self._playback_timer = None

    def _on_frame_step(self, delta: int) -> None:
        """Krok klatkowy (+1 lub -1 klatka) z realnym sterowaniem silnikiem odtwarzania i obsługą multi-file."""
        if self._playing:
            self._on_playback_stop()

        if self.is_using_mpv():
            try:
                self.mpv_player.pause = True
            except Exception:
                pass

        fps = float(getattr(self, "fps", 0.0) or 30.0)
        if fps <= 0:
            fps = 30.0

        timeline = getattr(self, "video_timeline", None)
        if timeline and timeline.clip_count > 0:
            total_frames = timeline.output_frame_count(fps)
        else:
            dur = float(getattr(self, "video_duration_s", 0.0) or getattr(self, "total_duration_seconds", 0.0) or 0.0)
            total_frames = max(1, int(round(dur * fps)))

        curr_s = float(getattr(self, "_playback_pos", 0.0) or getattr(self, "last_preview_ts", 0.0) or 0.0)
        if getattr(self, "_playback_frame", None) is not None:
            current_frame = int(self._playback_frame)
        else:
            current_frame = int(round(curr_s * fps))

        ranges = self.export_ranges() if hasattr(self, "export_ranges") else None
        if ranges is not None and not ranges.is_empty:
            # Step on the SHORTENED axis, then map back: a step never lands in
            # (or is swallowed by) a removed region.
            effective_total = max(1, ranges.effective_frame_count(fps, total_frames))
            effective_frame = ranges.effective_frame(current_frame, fps, total_frames)
            effective_frame = max(0, min(effective_frame + int(delta), effective_total - 1))
            target_frame = ranges.original_frame(effective_frame, fps, total_frames)
        else:
            target_frame = max(0, min(current_frame + int(delta), total_frames - 1))
        self._cancel_cut_jump()
        self._playback_frame = target_frame

        if timeline and timeline.clip_count > 0:
            clip_idx, local_frame = timeline.frame_to_clip(target_frame, fps)
            target_clip = timeline.clips[clip_idx]
            local_time = local_frame / fps
            project_time = target_clip.global_start_s + (local_time - target_clip.local_start_s)
            clip_path = str(target_clip.path)
            switched = self._preview_ensure_active_clip(clip_idx, target_clip, local_time, project_time)
            same_clip = not switched
        else:
            clip_idx = 0
            target_clip = None
            local_time = target_frame / fps
            project_time = local_time
            clip_path = str(getattr(self, "video_path", "") or "")
            switched = False
            same_clip = True

        mpv_time_before = None
        is_paused = True
        if self.is_using_mpv():
            try:
                mpv_time_before = self.mpv_player.time_pos
                is_paused = bool(self.mpv_player.pause)
            except Exception:
                pass

        command_used = "seek(absolute+exact)"
        if self.is_using_mpv():
            try:
                self.mpv_player.seek(local_time, reference="absolute+exact")
                self.mpv_player.pause = True
            except Exception as e:
                print(f"[MPV Frame Step Error] {e}", flush=True)
        elif _QT_MULTIMEDIA_AVAILABLE and hasattr(self, "media_player"):
            try:
                self.media_player.setPosition(int(local_time * 1000))
                self.media_player.pause()
                command_used = "media_player.setPosition"
            except Exception:
                pass

        mpv_time_after = None
        if self.is_using_mpv():
            try:
                mpv_time_after = self.mpv_player.time_pos
            except Exception:
                pass

        direction_label = "NEXT" if delta > 0 else "PREV"
        print(
            f"[FRAME STEP {direction_label}]\n"
            f"paused={is_paused}\n"
            f"mpv_time_before={mpv_time_before}\n"
            f"project_time_before={curr_s:.4f}\n"
            f"current_frame={current_frame}\n"
            f"target_frame={target_frame}\n"
            f"same_clip={same_clip}\n"
            f"clip_index={clip_idx}\n"
            f"local_target={local_time:.4f}\n"
            f"command={command_used}\n"
            f"mpv_time_after={mpv_time_after}\n"
            f"project_time_after={project_time:.4f}\n"
            f"actual_frame_after={target_frame}",
            flush=True,
        )

        print(
            f"[FRAME STEP] before_frame={current_frame} target_frame={target_frame} "
            f"after_frame={target_frame} project_time={project_time:.4f} "
            f"clip={clip_path} local_time={local_time:.4f}",
            flush=True,
        )

        self._playback_pos = project_time
        self.last_preview_ts = project_time
        self.signals.sig_seek_position.emit(project_time)
        self._render_preview(project_time)

    def _on_mpv_playback_tick(self) -> None:
        if not self._playing or not self.is_using_mpv():
            return
        try:
            from src.sc_h_env import sc_h_env
            _dbg = sc_h_env("MULTIFILE_DEBUG", "0") == "1"

            # ── 1. Handle in-flight source transitions ──
            if getattr(self, "_source_transition_in_progress", False):
                exp_path = getattr(self, "_expected_source_path", None)
                act_path = getattr(self.mpv_player, "path", None) or getattr(self.mpv_player, "filename", None)
                if (
                    act_path and exp_path
                    and _os.path.normcase(_os.path.abspath(act_path)) == _os.path.normcase(_os.path.abspath(exp_path))
                ):
                    pos = self.mpv_player.time_pos
                    if pos is not None and not getattr(self.mpv_player, "idle_active", False):
                        pending_s = getattr(self, "_mpv_pending_seek_s", None)
                        if pending_s is not None and abs(pos - pending_s) > 0.05:
                            try:
                                # Exact: a keyframe seek could land inside a removed region.
                                self.mpv_player.seek(pending_s, reference="absolute+exact")
                            except Exception:
                                pass
                        self._mpv_pending_seek_s = None
                        if self._playing:
                            self.mpv_player.pause = False
                        else:
                            self.mpv_player.pause = True
                        self._source_transition_in_progress = False
                        if _dbg:
                            print(f"[MPV-MULTI] Transition complete, active={act_path} pos={pos:.3f}s", flush=True)
                return

            # ── 2. Source identity verification ──
            clip_idx = getattr(self, "_active_preview_clip_index", 0)
            timeline = getattr(self, "video_timeline", None)
            if timeline is not None and 0 <= clip_idx < timeline.clip_count:
                clip = timeline.clips[clip_idx]
                act_path = getattr(self.mpv_player, "path", None) or getattr(self.mpv_player, "filename", None)
                if act_path:
                    try:
                        if _os.path.normcase(_os.path.abspath(act_path)) != _os.path.normcase(_os.path.abspath(str(clip.path))):
                            # Stale tick from old source — discard
                            return
                    except Exception:
                        pass

            # ── 3. Read current local position & validate ──
            local_pos = self.mpv_player.time_pos
            if local_pos is None:
                return

            if timeline is not None and 0 <= clip_idx < timeline.clip_count:
                clip = timeline.clips[clip_idx]
                if local_pos > clip.duration_s + 1.0:
                    # Stale decoder position exceeding clip bounds
                    return

                # ── 4. End-of-clip / EOF detection ──
                is_eof = False
                if getattr(self.mpv_player, "eof_reached", False):
                    is_eof = True
                elif getattr(self.mpv_player, "idle_active", False):
                    is_eof = True
                elif local_pos >= clip.duration_s - 0.08:
                    is_eof = True

                if is_eof:
                    if clip_idx + 1 < timeline.clip_count:
                        # Auto advance to next clip
                        next_idx = clip_idx + 1
                        next_clip = timeline.clips[next_idx]
                        if _dbg:
                            print(f"[MPV-MULTI] End of clip {clip_idx} ({clip.path.name}), advancing to clip {next_idx} ({next_clip.path.name})", flush=True)
                        cut_here = self.export_ranges().removed_at(next_clip.global_start_s)
                        if cut_here is not None:
                            # The next clip starts inside a removed region
                            # (a cut across the MP4 boundary): continue after it.
                            self._jump_over_cut(cut_here)
                            return
                        self._preview_ensure_active_clip(
                            next_idx, next_clip, 0.0, next_clip.global_start_s
                        )
                        self._playback_pos = next_clip.global_start_s
                        self.signals.sig_seek_position.emit(next_clip.global_start_s)
                        self._render_preview(next_clip.global_start_s)
                    else:
                        # End of last clip = end of whole project
                        if _dbg:
                            print(f"[MPV-MULTI] End of project at clip {clip_idx}", flush=True)
                        self._on_playback_stop()
                        self.signals.sig_seek_position.emit(0.0)
                        try:
                            self.mpv_player.seek(0.0, reference="absolute")
                        except Exception:
                            pass
                    return

            global_pos = self._local_to_global(local_pos)

            # ── 5. Removed regions: play exactly what will be exported ──
            settle = getattr(self, "_cut_jump_settle", None)
            if settle is not None:
                # The decoder still reports the position from BEFORE the jump:
                # never show or report it (it lies in/just before the cut).
                if global_pos < settle[0] - 1e-3 and _time.monotonic() < settle[1]:
                    return
                self._cut_jump_settle = None
            ranges = self.export_ranges()
            if not ranges.is_empty:
                frame_s = self._cut_frame_s()
                inside = ranges.removed_at(global_pos + 1e-3)
                if inside is not None:
                    self._jump_over_cut(inside)
                    return
                upcoming = ranges.next_removed_after(global_pos)
                if upcoming is not None and upcoming[0] - global_pos <= 0.070:
                    # Leave on the LAST kept frame, before a removed frame is shown.
                    self._schedule_cut_jump(upcoming, (upcoming[0] - frame_s) - global_pos)
            # ── 6. Critical UI & HUD updates (must never be blocked by diagnostics) ──
            self._playback_pos = global_pos
            self.signals.sig_seek_position.emit(global_pos)
            self._render_preview(global_pos)

            # ── 7. Isolated rate-limited diagnostic log: PREVIEW_TIME max once per second ──
            try:
                now_mono = _time.monotonic()
                if getattr(self, "_last_preview_time_diag", 0.0) == 0.0 or (now_mono - getattr(self, "_last_preview_time_diag", 0.0) >= 1.0):
                    self._last_preview_time_diag = now_mono
                    res_diag = self._resolve_preview_time(global_pos)
                    abs_dt = res_diag.get("absolute_dt")
                    abs_txt = abs_dt.isoformat(timespec="milliseconds") if abs_dt else "N/A"
                    total_clips = timeline.clip_count if timeline else 1
                    fps = getattr(self, "fps", 30.0) or 30.0
                    print(
                        f"[PREVIEW_TIME] clip={clip_idx + 1}/{total_clips} "
                        f"local={local_pos:.3f} global={global_pos:.3f} "
                        f"absolute={abs_txt} slider={global_pos:.3f} "
                        f"telemetry_index={int(global_pos * fps)}",
                        flush=True,
                    )
            except Exception:
                pass
        except Exception as e:
            print(f"[MPV Tick Error] {e}", flush=True)


    # ── Removed regions during playback ──────────────────────────────────
    def _cancel_cut_jump(self) -> None:
        self._cut_jump_token = getattr(self, "_cut_jump_token", 0) + 1
        self._cut_jump_region = None
        self._cut_jump_settle = None

    def _schedule_cut_jump(self, region: tuple, delay_s: float) -> None:
        """Jump over ``region`` when its last kept frame is on screen."""
        if getattr(self, "_cut_jump_region", None) == tuple(region):
            return  # already scheduled for this region
        self._cut_jump_token = getattr(self, "_cut_jump_token", 0) + 1
        self._cut_jump_region = tuple(region)
        token = self._cut_jump_token
        delay_ms = max(0, int(round(delay_s * 1000.0)))
        if delay_ms <= 0:
            self._jump_over_cut(region, token)
            return
        timer = getattr(self, "_cut_jump_timer", None)
        if timer is None:
            timer = self._cut_jump_timer = QTimer()
            timer.setSingleShot(True)
            timer.setTimerType(Qt.TimerType.PreciseTimer)
            timer.timeout.connect(self._on_cut_jump_timer)
        self._cut_jump_pending = (tuple(region), token)
        timer.start(delay_ms)

    def _on_cut_jump_timer(self) -> None:
        pending = getattr(self, "_cut_jump_pending", None)
        self._cut_jump_pending = None
        if pending is not None:
            self._jump_over_cut(*pending)

    def _jump_over_cut(self, region: tuple, token: int | None = None) -> None:
        """Continue playback at the first kept frame after ``region``."""
        if token is not None and token != getattr(self, "_cut_jump_token", 0):
            return  # superseded by a seek / step / stop / newer cut
        if not self._playing or not self.is_using_mpv():
            return
        self._cut_jump_region = None
        duration = float(getattr(self, "video_duration_s", 0.0) or 0.0)
        ranges = self.export_ranges()
        current = ranges.removed_at(region[0]) or tuple(region)  # cuts may have changed meanwhile
        if current[1] >= duration - 1e-6:
            # The removed region reaches the end: the shortened film ends here.
            self._on_playback_stop()
            self._on_seek_changed(ranges.snap_to_kept(0.0, frame_s=self._cut_frame_s()))
            return
        target = float(current[1])
        self._playback_pos = target
        self._cut_jump_settle = (target, _time.monotonic() + 1.0)
        res = self._resolve_preview_time(target)
        switched = self._preview_ensure_active_clip(
            res["clip_index"], res["clip"], res["local_time"], target
        )
        if not switched:
            try:
                self.mpv_player.seek(float(res["local_time"]), reference="absolute+exact")
            except Exception as exc:
                print(f"[MPV Cut Jump Error] {exc}", flush=True)
        self.signals.sig_seek_position.emit(target)
        self._render_preview(target)

    def _check_mpv_hwdec(self) -> None:
        """Verify that mpv is actually using hardware decoding.

        Called ~1.5s after file load to give mpv time to initialise the
        decoder.  Logs the active hwdec, interop, GPU context, and VO.
        If software-only decoding is detected, prints a warning.
        """
        if not self.is_using_mpv():
            return
            
        import threading
        def _bg_check():
            try:
                from src.gui.qt.mpv_hwdec import get_hwdec_diagnostics
                from src.project_load_log import get_active_load_log
                diag = get_hwdec_diagnostics(self.mpv_player)
                # Store for potential UI use
                self.mpv_hwdec_active = diag.get("hwdec_current")
                sess = get_active_load_log()
                if sess is not None:
                    sess.set_preview_info(
                        engine="mpv",
                        hwdec=diag.get("hwdec_current"),
                        vo=diag.get("current_vo"),
                        gpu_ctx=diag.get("current_gpu_context"),
                    )
                hw = diag.get("hwdec_current")
                if hw and hw != "no":
                    print(f"[MPV HW] Dekodowanie sprzętowe aktywne: {hw}")
                    print(f"          interop={diag.get('hwdec_interop')}, "
                          f"vo={diag.get('current_vo')}, "
                          f"gpu_ctx={diag.get('current_gpu_context')}, "
                          f"fmt={diag.get('pixelformat')}")
                else:
                    print("[MPV HW] OSTRZEŻENIE: Dekodowanie PROGRAMOWE "
                          "(brak akceleracji sprzętowej). Sprawdź GPU/sterowniki.")
                    print(f"          hwdec-current={hw}, "
                          f"codec={diag.get('video_codec')}")
            except Exception as e:
                print(f"[MPV HW] Błąd odczytu diagnostyki: {e}")
                
        threading.Thread(target=_bg_check, daemon=True).start()

    def _playback_step(self) -> None:
        """Przesuń pozycję i zaplanuj następny krok.

        QMediaPlayer gra w tle — klatki płyną z _on_video_frame.
        Ten timer służy tylko do wyznaczania końca playbacku (GLOBAL axis).
        Przełączenie na następny clip realizuje _on_media_end.
        """
        if not self._playing:
            return
        step = 1.0 / max(self.fps, 1.0)
        if not hasattr(self, "_playback_pos"):
            self._playback_pos = 0.0
        raw_next = self._playback_pos + step
        nxt = self._skip_cut_regions(raw_next)
        if nxt != raw_next and _QT_MULTIMEDIA_AVAILABLE and hasattr(self, "media_player"):
            self._seek_pending = True
            timeline = getattr(self, "video_timeline", None)
            if timeline is not None:
                # Multi-file: seek within/into the active clip uses LOCAL time.
                res = self._resolve_preview_time(nxt)
                switched = self._preview_ensure_active_clip(
                    res["clip_index"], res["clip"], res["local_time"], nxt
                )
                if not switched:
                    self.media_player.setPosition(
                        max(0, int(res["local_time"] * 1000))
                    )
            else:
                # Legacy single-file: global == local.
                self.media_player.setPosition(max(0, int(nxt * 1000)))
        if nxt >= self.video_duration_s or nxt < raw_next - 1e-9:
            # End of the material (or a removed tail): stop at the first kept frame.
            self._on_playback_stop()
            self._playback_pos = self._skip_cut_regions(0.0)
            self.signals.sig_seek_position.emit(self._playback_pos)
            return
        self._playback_pos = nxt
        self.signals.sig_seek_position.emit(nxt)
        interval = max(16, int(step * 1000))
        self._playback_timer = QTimer.singleShot(interval, self._playback_step)

    def _on_media_end(self) -> None:
        """QMediaPlayer reached the end of the active clip's media.

        If there is a next clip, switch to it (local=0) and continue; only the
        end of the LAST clip stops the whole project.  The GLOBAL axis remains
        continuous (no gap inserted).

        FIX E: If a source transition is still in flight when this deferred
        callback fires (transition_in_progress=True), re-defer by 50 ms.
        This can happen when the QTimer.singleShot(0) from _on_media_status_changed
        fires before the LoadedMedia event clears the transition flag.
        """
        # Safety guard: transition still in flight — re-defer
        if getattr(self, "_source_transition_in_progress", False):
            QTimer.singleShot(50, self._on_media_end)
            return
        if not self._playing:
            return
        idx = getattr(self, "_active_preview_clip_index", 0)
        timeline = getattr(self, "video_timeline", None)
        if (
            timeline is not None and idx is not None
            and idx + 1 < timeline.clip_count
        ):
            next_idx = idx + 1
            next_clip = timeline.clips[next_idx]
            self._preview_ensure_active_clip(
                next_idx, next_clip, 0.0, next_clip.global_start_s
            )
            self._pending_seek_ms = 0
            self._seek_pending = True
            if not self._playing:
                self.media_player.play()
            self._playback_pos = next_clip.global_start_s
            self.signals.sig_seek_position.emit(next_clip.global_start_s)
            self._render_preview(next_clip.global_start_s)
        else:
            self._on_playback_stop()
            self._playback_pos = 0.0
            self.signals.sig_seek_position.emit(0.0)
