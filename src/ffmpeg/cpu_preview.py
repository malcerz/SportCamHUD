"""Display-only HUD preview tap for the CPU (x265) export; never changes encoder input.

The CPU pipeline already produces the exact RGBA HUD frame that is piped to FFmpeg.
The pipe-writer thread offers that frame here; at most ``target_fps`` times per second
the tap downscales it, undoes the container-rotation pre-rotation so the viewer sees the
HUD upright, flattens it on a neutral background and hands a BGRA frame to the GUI.
When disabled (or absent) the writer pays one attribute read per frame.
"""
from __future__ import annotations

import threading
import time

import cv2
import numpy as np

_BACKGROUND = 24  # neutral dark grey behind the HUD (the video is decoded inside FFmpeg)


class CpuPreviewTap:
    def __init__(self, on_frame, *, width: int = 960, target_fps: float = 2.0, enabled: bool = True):
        self._on_frame = on_frame
        self._width = max(2, int(width))
        self._interval = 1.0 / max(0.1, float(target_fps))
        self.enabled = bool(enabled)
        self._closed = False
        self._lock = threading.Lock()
        self._src_w = 0
        self._src_h = 0
        self._rot180 = False
        self._next_at = 0.0
        self._errors = 0
        self.stats = {"offered": 0, "captured": 0, "delivered": 0, "errors": 0, "capture_s": 0.0}

    def configure(self, width: int, height: int, *, rot180: bool) -> None:
        """Geometry of the RGBA frames offered later; ``rot180`` = HUD was pre-rotated for a 180 container flag."""
        with self._lock:
            self._src_w, self._src_h, self._rot180 = int(width), int(height), bool(rot180)
            self._next_at = 0.0

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self.enabled = bool(enabled) and not self._closed
            self._next_at = 0.0

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self.enabled = False

    def offer(self, frame) -> None:
        """Writer-thread hook: ``frame`` is the RGBA buffer about to be written to FFmpeg."""
        if not self.enabled:
            return
        now = time.perf_counter()
        if now < self._next_at:
            return
        self._next_at = now + self._interval
        self.stats["offered"] += 1
        try:
            w, h = self._src_w, self._src_h
            if w <= 0 or h <= 0 or len(frame) != w * h * 4:
                return
            rgba = np.frombuffer(frame, dtype=np.uint8).reshape(h, w, 4)
            pw = min(self._width, w)
            ph = max(2, int(round(h * pw / w)))
            small = cv2.resize(rgba, (pw, ph), interpolation=cv2.INTER_AREA)
            if self._rot180:
                small = cv2.rotate(small, cv2.ROTATE_180)
            bgr = cv2.cvtColor(small, cv2.COLOR_RGBA2BGR)
            alpha = cv2.cvtColor(small[:, :, 3], cv2.COLOR_GRAY2BGR)
            flat = cv2.add(
                cv2.multiply(bgr, alpha, scale=1 / 255.0),
                cv2.multiply(np.full_like(bgr, _BACKGROUND), cv2.bitwise_not(alpha), scale=1 / 255.0),
            )
            out = cv2.cvtColor(flat, cv2.COLOR_BGR2BGRA)
            self.stats["captured"] += 1
            self.stats["capture_s"] += time.perf_counter() - now
            if self.enabled:
                self._on_frame(out.tobytes(), pw, ph)
                self.stats["delivered"] += 1
        except Exception as exc:  # Preview must never break the export.
            self._errors += 1
            self.stats["errors"] = self._errors
            if self._errors == 1:
                print(f"[CPU PREVIEW] frame capture failed: {exc!r}", flush=True)
            if self._errors >= 5:
                self.enabled = False
