"""NVIDIA CUDA Export Preview Tap Server.

Provides a lightweight, non-blocking GPU-downscaled frame tap (1-2 FPS)
from the FFmpeg CUDA compositor output to the SportCamHUD GUI preview widget.
Zero extra HUD rendering, zero full-frame GPU->CPU transfer, and zero encoder backpressure.
"""

from __future__ import annotations

import socket
import threading
import time
from typing import Callable, Optional
import numpy as np


class NvidiaCUDAPreviewServer:
    """Ephemeral TCP server receiving downscaled BGRA preview frames from FFmpeg CUDA compositor.

    FFmpeg outputs raw BGRA frames over localhost TCP via:
    [vprev_in]fps={fps},scale_cuda={w}:{h}:format=nv12,hwdownload,format=nv12,format=bgra[vprev]
    -map [vprev] -f rawvideo -pix_fmt bgra tcp://127.0.0.1:{port}
    """

    def __init__(
        self,
        on_frame: Optional[Callable[[bytes, int, int], None]] = None,
        width: int = 960,
        height: int = 540,
        target_fps: float = 2.0,
        rotation: int = 0,
        enabled: bool = True,
    ) -> None:
        self.width = max(2, int(width) & ~1)
        self.height = max(2, int(height) & ~1)
        self.target_fps = max(0.25, float(target_fps))
        self.rotation = int(rotation)
        self.on_frame = on_frame

        self._lock = threading.Lock()
        self._enabled = bool(enabled)
        self._closed = False
        self._stop_event = threading.Event()

        self._updates = 0
        self._dropped = 0
        self._last_error = ""

        # Bind to localhost on ephemeral OS-assigned port
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", 0))
        self.port: int = self.server.getsockname()[1]
        self.server.listen(1)

        self._thread = threading.Thread(target=self._run_server, name="NvidiaCUDAPreviewReader", daemon=True)
        self._thread.start()

    def is_enabled(self) -> bool:
        with self._lock:
            return self._enabled and not self._closed

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled) and not self._closed

    def _run_server(self) -> None:
        self.server.settimeout(0.5)
        conn: Optional[socket.socket] = None

        # Wait for FFmpeg to connect
        while not self._stop_event.is_set():
            try:
                conn, _ = self.server.accept()
                break
            except socket.timeout:
                continue
            except Exception as exc:
                if not self._stop_event.is_set():
                    self._last_error = str(exc)
                return

        if conn is None:
            return

        conn.settimeout(0.5)
        frame_bytes = self.width * self.height * 4

        try:
            while not self._stop_event.is_set():
                buf = bytearray()
                while len(buf) < frame_bytes and not self._stop_event.is_set():
                    try:
                        chunk = conn.recv(min(frame_bytes - len(buf), 65536))
                        if not chunk:
                            return  # FFmpeg EOF
                        buf.extend(chunk)
                    except socket.timeout:
                        continue
                    except Exception:
                        return

                if len(buf) == frame_bytes:
                    if self.is_enabled() and self.on_frame is not None:
                        raw = bytes(buf)
                        if self.rotation == 180:
                            img = np.frombuffer(raw, dtype=np.uint8).reshape((self.height, self.width, 4))
                            img = np.ascontiguousarray(np.flipud(np.fliplr(img)))
                            raw = img.tobytes()
                        try:
                            self.on_frame(raw, self.width, self.height)
                            with self._lock:
                                self._updates += 1
                        except Exception as exc:
                            with self._lock:
                                self._last_error = str(exc)
                    else:
                        with self._lock:
                            self._dropped += 1
        finally:
            try:
                conn.close()
            except Exception:
                pass
            try:
                self.server.close()
            except Exception:
                pass

    def stats(self) -> dict[str, object]:
        with self._lock:
            return {
                "backend": "nvidia_cuda_preview",
                "width": self.width,
                "height": self.height,
                "target_fps": self.target_fps,
                "updates": self._updates,
                "dropped": self._dropped,
                "enabled": self._enabled,
                "error": self._last_error,
                "port": self.port,
            }

    def close(self) -> None:
        with self._lock:
            self._enabled = False
            self._closed = True
        self._stop_event.set()
        try:
            self.server.close()
        except Exception:
            pass
        self._thread.join(timeout=1.0)

    def __del__(self) -> None:
        self.close()
