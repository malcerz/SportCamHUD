"""Display-only P010 conversion; never changes the encoder input."""
import numpy as np
import cv2
import threading
import time


class IntelPreviewChannel:
    """One reservation from GPU submission through GUI acknowledgement.

    No Qt access on render/conversion threads. Disabling invalidates in-flight
    samples, including a signal already waiting in the GUI event loop.
    """

    def __init__(self, on_frame, enabled=True, *, clock=None):
        self._on_frame = on_frame
        self._lock = threading.Lock()
        self._enabled = bool(enabled)
        self._closed = False
        self._epoch = 0
        self._serial = 0
        self._pending = None
        self._clock = clock or time.perf_counter
        self._ready_at = 0.0

    def is_enabled(self):
        with self._lock:
            return self._enabled and not self._closed

    def set_enabled(self, enabled):
        with self._lock:
            self._enabled = bool(enabled) and not self._closed
            self._epoch += 1
            self._pending = None
            self._ready_at = 0.0

    def close(self):
        self.set_enabled(False)
        with self._lock:
            self._closed = True

    def try_acquire(self):
        with self._lock:
            if not self._enabled or self._closed or self._pending is not None or self._clock() < self._ready_at:
                return None
            self._serial += 1
            self._pending = (self._epoch, self._serial)
            return self._pending

    def next_capture_at(self):
        with self._lock:
            return float('inf') if self._pending is not None else self._ready_at

    def valid(self, ticket):
        with self._lock:
            return self._enabled and not self._closed and ticket == self._pending

    def release(self, ticket):
        with self._lock:
            if ticket == self._pending:
                self._pending = None
                # No catch-up burst after slow GPU conversion or GUI delivery.
                # Start the next sample at least 500 ms after acknowledgement.
                self._ready_at = self._clock() + 0.5

    def deliver(self, ticket, raw, width, height):
        if self.valid(ticket):
            self._on_frame(raw, width, height, ticket)


def p010_preview_bgra(data, width, height, tap_w=960, tap_h=540, *, hlg=True, full_range=False):
    # View the original allocation: no 16 MB + 8 MB plane slices/copies.
    y = np.frombuffer(data, dtype=np.uint16, count=width*height).reshape(height, width)
    uv = np.frombuffer(data, dtype=np.uint16, offset=width*height*2).reshape(height//2, width//2, 2)
    y = cv2.resize(y, (tap_w, tap_h), interpolation=cv2.INTER_AREA).astype(np.float32) / 64
    # Resize two-channel UV together, retaining each U/V pair.
    uv = cv2.resize(uv, (tap_w, tap_h), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 64
    if not hlg and full_range:
        yy = y / 1023.0
        cb, cr = (uv[..., 0] - 512.0) / 1023.0, (uv[..., 1] - 512.0) / 1023.0
    else:
        yy = (y - 64) / 876
        cb, cr = (uv[..., 0]-512)/896, (uv[..., 1]-512)/896
    kr, kb = (0.2627, 0.0593) if hlg else (0.2126, 0.0722)
    r = yy + (2-2*kr)*cr
    b = yy + (2-2*kb)*cb
    g = (yy-kr*r-kb*b)/(1-kr-kb)
    rgb = np.clip(np.stack((r,g,b),axis=-1), 0, 1)
    if hlg:
        # BT.2100 inverse HLG OETF, 1000-nit reference display OOTF.
        a, bb, cc = .17883277, .28466892, .55991073
        linear = np.where(rgb <= .5, rgb*rgb/3, (np.exp((rgb-cc)/a)+bb)/12)
        luminance = np.maximum(.2627*linear[...,0]+.678*linear[...,1]+.0593*linear[...,2], 1e-8)
        linear *= luminance[...,None] ** .2
        # BT.2020 -> BT.709, SDR reference white = HLG 75% (203 nit).
        rr,gg,bb=linear[...,0],linear[...,1],linear[...,2]
        linear=np.stack((1.660491*rr-.587641*gg-.072850*bb,
                         -.124550*rr+1.132900*gg-.008349*bb,
                         -.018151*rr-.100579*gg+1.118730*bb),axis=-1)
        linear = np.clip(linear / .203, 0, 1)
        rgb = np.where(linear <= .0031308, 12.92*linear, 1.055*linear**(1/2.4)-.055)
    result = np.empty((tap_h,tap_w,4),np.uint8)
    result[...,:3] = np.rint(np.clip(rgb[...,::-1],0,1)*255).astype(np.uint8)
    result[...,3] = 255
    return result
