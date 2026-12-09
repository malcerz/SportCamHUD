"""Display-only export preview for the Generic D3D11 backend (post-composite GPU tap).

``sc_h_d3d11_generic.dll`` renders a small BGRA copy of the composited encoder
surface on the GPU every N output frames (box downscale, YUV->RGB, upright for a
180 degree container flag) and reads it back asynchronously.  This object is the
GUI-side handle: it configures the tap once the pipeline is open, polls the DLL
for the newest frame and hands it to the GUI callback.  Nothing here decodes
HEVC, touches full-resolution frames on the CPU, or can block the export:
a slow consumer only makes older preview frames get replaced, and any failure
of the tap leaves the export running without a preview.
"""
from __future__ import annotations

import ctypes
import threading
import time
from typing import Callable, Optional

from src.ffmpeg import generic_d3d11 as tg


class GenericNativePreviewTap:
    """Same GUI-facing surface as NvidiaCUDAPreviewServer (on_frame/is_enabled/set_enabled/close/stats)."""

    port = None  # no TCP side channel: nothing for an FFmpeg preview branch to connect to
    native_tap = True

    def __init__(self, on_frame: Optional[Callable[[bytes, int, int], None]] = None, width: int = 960,
                 height: int = 540, target_fps: float = 2.0, rotation: int = 0, enabled: bool = True) -> None:
        self.width = max(16, int(width) & ~1)
        self.height = max(16, int(height) & ~1)
        self.target_fps = max(0.25, float(target_fps))
        self.rotation = int(rotation)
        self.on_frame = on_frame
        self._lock = threading.Lock()
        self._enabled = bool(enabled)
        self._closed = False
        self._lib = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._t_attach = 0.0
        self._delivery_times: list[float] = []
        self._frame_indices: list[int] = []
        self._last_error = ""
        self._dll_stats: dict = {}
        self._attached = False
        self._cb_errors = 0

    # -- GUI surface ----------------------------------------------------------
    def is_enabled(self) -> bool:
        with self._lock:
            return self._enabled and not self._closed

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled) and not self._closed
            lib, on = self._lib, self._enabled
        if lib is not None:
            try:
                lib.sc_h_generic_preview_set_enabled(1 if on else 0)
            except Exception:
                pass

    # -- export side ------------------------------------------------------------
    def attach(self, lib, fps_num: int, fps_den: int, rot180: bool) -> bool:
        """Called by the export right after ``sc_h_generic_pipeline_open``; returns False (no preview) on any problem."""
        if not hasattr(lib, "sc_h_generic_preview_poll"):
            self._last_error = "sc_h_d3d11_generic.dll has no preview tap exports (older build)"
            print(f"[GENERIC PREVIEW] unavailable: {self._last_error}", flush=True)
            return False
        with self._lock:
            if self._closed:
                return False
            enabled = self._enabled
        fps = float(fps_num) / float(fps_den) if fps_den else 30.0
        every = max(1, int(round(fps / self.target_fps)))
        cfg = tg.ScHGenericPreviewConfig()
        cfg.struct_size = ctypes.sizeof(tg.ScHGenericPreviewConfig)
        cfg.width, cfg.height = self.width, self.height
        cfg.every_n_frames = every
        cfg.rot180 = 1 if rot180 else 0
        cfg.enabled = 1 if enabled else 0
        rc = lib.sc_h_generic_preview_configure(ctypes.byref(cfg))
        if rc != 0:
            self._last_error = f"sc_h_generic_preview_configure failed ({rc}): {tg.last_error(lib)}"
            print(f"[GENERIC PREVIEW] unavailable: {self._last_error} (export continues without preview)", flush=True)
            return False
        self._lib = lib
        self._t_attach = time.perf_counter()
        self._stop.clear()
        self._attached = True
        self._thread = threading.Thread(target=self._pump, name="GenericPreviewPump", daemon=True)
        self._thread.start()
        print(f"[GENERIC PREVIEW] post-composite GPU tap {self.width}x{self.height} every {every} frames "
              f"(~{fps / every:.2f} fps), rot180={int(bool(rot180))}, no extra decode", flush=True)
        return True

    def _pump(self) -> None:
        lib = self._lib
        size = self.width * self.height * 4
        buf = (ctypes.c_char * size)()
        info = tg.ScHGenericPreviewFrame()
        info.struct_size = ctypes.sizeof(tg.ScHGenericPreviewFrame)
        while not self._stop.is_set():
            try:
                got = self._poll_once(lib, buf, size, info)
            except Exception as exc:  # never let the preview disturb the export
                self._last_error = repr(exc)
                return
            if not got:
                self._stop.wait(0.02)

    def _poll_once(self, lib, buf, size: int, info) -> bool:
        rc = lib.sc_h_generic_preview_poll(ctypes.addressof(buf), size, ctypes.byref(info))
        if rc != 1:
            return False
        if self.is_enabled() and self.on_frame is not None:
            try:
                self.on_frame(bytes(buf), int(info.width), int(info.height))
            except Exception as exc:
                self._cb_errors += 1
                self._last_error = repr(exc)
            now = time.perf_counter()
            with self._lock:
                self._delivery_times.append(now)
                self._frame_indices.append(int(info.frame_index))
        return True

    def detach(self) -> None:
        """Stop polling and keep the DLL-side counters; call before ``sc_h_generic_pipeline_finish``."""
        if not self._attached:
            return
        self._stop.set()
        th = self._thread
        if th is not None:
            th.join(timeout=2.0)
        lib = self._lib
        if lib is not None:
            try:
                st = tg.ScHGenericPreviewStats()
                st.struct_size = ctypes.sizeof(tg.ScHGenericPreviewStats)
                if lib.sc_h_generic_preview_get_stats(ctypes.byref(st)) == 0:
                    self._dll_stats = tg.struct_to_dict(st)
            except Exception:
                pass
        self._attached = False

    def close(self) -> None:
        with self._lock:
            self._enabled = False
            self._closed = True
        self.detach()

    def stats(self) -> dict:
        with self._lock:
            times = list(self._delivery_times)
            frames = list(self._frame_indices)
        out: dict = {
            "backend": "generic_d3d11_post_composite_tap",
            "width": self.width, "height": self.height, "target_fps": self.target_fps,
            "delivered": len(times), "callback_errors": self._cb_errors, "error": self._last_error,
            "first_frame_s_after_attach": (times[0] - self._t_attach) if times and self._t_attach else None,
            "frame_indices": frames[:8] + (["..."] if len(frames) > 8 else []),
        }
        if len(times) >= 2:
            gaps = sorted(b - a for a, b in zip(times, times[1:]))
            span = times[-1] - times[0]
            out["updates_per_s"] = round((len(times) - 1) / span, 3) if span > 0 else None
            out["interval_median_s"] = round(gaps[len(gaps) // 2], 4)
            out["interval_max_s"] = round(gaps[-1], 4)
        out["dll"] = dict(self._dll_stats)
        return out
