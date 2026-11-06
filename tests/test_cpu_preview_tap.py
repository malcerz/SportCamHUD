import time

import numpy as np

from src.ffmpeg.cpu_preview import CpuPreviewTap


def _frame(w=64, h=32):
    f = np.zeros((h, w, 4), dtype=np.uint8)
    f[2:6, 2:10] = (255, 0, 0, 255)  # opaque red patch near the top-left corner
    return f


def _tap(**kw):
    got = []
    tap = CpuPreviewTap(lambda raw, w, h: got.append((raw, w, h)), width=kw.pop("width", 32), target_fps=1000, **kw)
    return tap, got


def _bgra(raw, w, h):
    return np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 4)


def test_disabled_tap_is_free_and_silent():
    tap, got = _tap(enabled=False)
    tap.configure(64, 32, rot180=False)
    tap.offer(_frame().tobytes())
    assert got == [] and tap.stats["offered"] == 0


def test_downscale_flatten_and_bgra_order():
    tap, got = _tap()
    tap.configure(64, 32, rot180=False)
    tap.offer(_frame().tobytes())
    raw, w, h = got[0]
    assert (w, h) == (32, 16)
    img = _bgra(raw, w, h)
    assert (img[:, :, 3] == 255).all()
    assert tuple(img[2, 2, :3]) == (0, 0, 255)  # red patch is B=0,G=0,R=255 in BGRA
    assert tuple(img[10, 20, :3]) == (24, 24, 24)  # transparent HUD pixel -> neutral background


def test_rot180_makes_hud_upright_again():
    tap, got = _tap(enabled=True)
    tap.configure(64, 32, rot180=True)
    tap.offer(_frame().tobytes())
    raw, w, h = got[0]
    img = _bgra(raw, w, h)
    assert tuple(img[h - 3, w - 3, :3]) == (0, 0, 255)  # patch moved to the bottom-right corner
    assert tuple(img[2, 2, :3]) == (24, 24, 24)


def test_rate_limit_and_runtime_toggle():
    got = []
    tap = CpuPreviewTap(lambda raw, w, h: got.append(1), width=32, target_fps=1.0)
    tap.configure(64, 32, rot180=False)
    buf = _frame().tobytes()
    for _ in range(50):
        tap.offer(buf)
    assert len(got) == 1
    tap.set_enabled(False)
    tap.set_enabled(True)  # re-enabling resets the rate limiter
    tap.offer(buf)
    assert len(got) == 2


def test_wrong_size_ignored_and_errors_never_raise():
    tap, got = _tap()
    tap.configure(64, 32, rot180=False)
    tap.offer(b"\x00" * 10)
    assert got == []

    def boom(*_):
        raise RuntimeError("gui gone")

    bad = CpuPreviewTap(boom, width=32, target_fps=1000)
    bad.configure(64, 32, rot180=False)
    for _ in range(6):
        bad.offer(_frame().tobytes())
        time.sleep(0.002)
    assert bad.stats["errors"] >= 5 and bad.enabled is False
