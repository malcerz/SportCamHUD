"""GenericNativePreviewTap: lifecycle against a fake DLL (no GPU needed)."""
import ctypes
import time

from src.ffmpeg import generic_d3d11 as tg
from src.ffmpeg.generic_preview import GenericNativePreviewTap


class _Fn:
    def __init__(self, fn):
        self._fn = fn
        self.argtypes = None
        self.restype = None

    def __call__(self, *a):
        return self._fn(*a)


class FakeLib:
    """Hands out ``frames`` preview frames, then reports nothing new."""

    def __init__(self, frames=3, configure_rc=0):
        self.frames = frames
        self.sent = 0
        self.configure_rc = configure_rc
        self.config = None
        self.enabled_calls = []
        self.sc_h_generic_preview_configure = _Fn(self._configure)
        self.sc_h_generic_preview_set_enabled = _Fn(lambda v: self.enabled_calls.append(v))
        self.sc_h_generic_preview_poll = _Fn(self._poll)
        self.sc_h_generic_preview_get_stats = _Fn(self._stats)
        self.sc_h_generic_get_last_error = _Fn(lambda: b"boom")

    def _configure(self, ref):
        cfg = ref._obj
        self.config = (cfg.width, cfg.height, cfg.every_n_frames, cfg.rot180, cfg.enabled)
        return self.configure_rc

    def _poll(self, addr, size, info_ref):
        if self.sent >= self.frames:
            return 0
        ctypes.memset(addr, 7 + self.sent, size)
        info = info_ref._obj
        info.width, info.height, info.frame_index, info.sequence = 960, 540, 15 * self.sent, self.sent + 1
        self.sent += 1
        return 1

    def _stats(self, ref):
        ref._obj.captured = self.sent
        return 0


def _wait(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end and not cond():
        time.sleep(0.01)
    return cond()


def test_cadence_rotation_and_delivery():
    got = []
    tap = GenericNativePreviewTap(lambda raw, w, h: got.append((len(raw), w, h, raw[0])), 960, 540, 2.0)
    lib = FakeLib(frames=3)
    assert tap.attach(lib, 30000, 1001, True) is True
    assert lib.config == (960, 540, 15, 1, 1)  # 29.97 fps / 2 fps -> every 15th frame, rot180, enabled
    assert _wait(lambda: len(got) == 3)
    assert got[0] == (960 * 540 * 4, 960, 540, 7)
    tap.detach()
    st = tap.stats()
    assert st["delivered"] == 3 and st["dll"]["captured"] == 3 and st["frame_indices"] == [0, 15, 30]
    tap.close()


def test_disabled_tap_does_not_call_gui_and_toggle_reaches_dll():
    got = []
    tap = GenericNativePreviewTap(lambda *a: got.append(a), enabled=False)
    lib = FakeLib(frames=2)
    assert tap.attach(lib, 25, 1, False)
    assert lib.config[-1] == 0
    time.sleep(0.15)
    assert got == []
    tap.set_enabled(True)
    assert lib.enabled_calls[-1] == 1
    tap.close()


def test_configure_failure_is_not_fatal():
    tap = GenericNativePreviewTap(lambda *a: None)
    assert tap.attach(FakeLib(configure_rc=-60), 25, 1, False) is False
    assert "boom" in tap.stats()["error"]
    tap.detach()  # no-op, must not raise
    tap.close()


def test_old_dll_without_exports_is_a_clean_no_preview():
    class Old:
        pass

    tap = GenericNativePreviewTap(lambda *a: None)
    assert tap.attach(Old(), 25, 1, False) is False
    assert "no preview tap exports" in tap.stats()["error"]
    tap.close()


def test_callback_exception_does_not_stop_pump():
    calls = []

    def bad(raw, w, h):
        calls.append(1)
        raise RuntimeError("gui gone")

    tap = GenericNativePreviewTap(bad)
    lib = FakeLib(frames=3)
    tap.attach(lib, 30, 1, False)
    assert _wait(lambda: len(calls) == 3)
    tap.close()
    assert tap.stats()["callback_errors"] == 3


def test_struct_sizes_match_header_layout():
    assert ctypes.sizeof(tg.ScHGenericPreviewConfig) == 4 * 6 + 4 * 10
    assert ctypes.sizeof(tg.ScHGenericPreviewFrame) == 24 + 16
