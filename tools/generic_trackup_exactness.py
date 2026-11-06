"""P2.E: sweep of the native Track-Up rotation against Pillow (byte comparison).
Usage: python tools/generic_trackup_exactness.py [OUTPUT_SIZE] [N_RANDOM_ANGLES]   (ROT_FN=tg_trackup_rotate_scalar for the fallback kernel)"""
import ctypes, math, time, sys
import numpy as np
from PIL import Image
sys.path.insert(0, r"C:\_DEV\SportCamHUD-generic")
from src.moving_map import _rotate_track_up_viewport, track_up_working_size
dll = ctypes.CDLL(r"D:\SCH_GENERIC_P2E\proto\trackup_rot.dll")
import os
FN = os.environ.get("ROT_FN", "tg_trackup_rotate_bicubic_rgba")
getattr(dll, FN).argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_double),
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p]

def fast(image, angle, output):
    W = image.width; offset = (W - output) // 2
    angle %= 360.0
    if angle in (0., 90., 180., 270.):
        return image.rotate(angle).crop((offset, offset, offset + output, offset + output))
    radians = -math.radians(angle)
    a = round(math.cos(radians), 15); b = round(math.sin(radians), 15); d, e = -b, a
    cx, cy = image.width / 2., image.height / 2.
    tx = (-a * cx - b * cy) + cx; ty = (-d * cx - e * cy) + cy
    data = (ctypes.c_double * 6)(a, b, tx, d, e, ty)
    premul = image.convert("RGBa")
    buf = premul.tobytes()
    out = ctypes.create_string_buffer(output * output * 4)
    getattr(dll, FN)(buf, W, image.height, data, offset, offset, output, output, bytes((30, 30, 30, 255)), out)
    return Image.frombuffer("RGBa", (output, output), out, "raw", "RGBa", 0, 1).convert("RGBA")

if __name__ == "__main__":
    out = int(sys.argv[1]) if len(sys.argv) > 1 else 692
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 200
    W = track_up_working_size(out)
    rng = np.random.default_rng(3)
    arr = rng.integers(0, 256, (W, W, 4), dtype=np.uint8)
    arr[..., 3] = np.where(rng.random((W, W)) < 0.3, rng.integers(0, 256, (W, W)), 255)
    img = Image.fromarray(arr, "RGBA")
    import random; random.seed(11)
    angles = [random.uniform(0, 360) for _ in range(n)] + [0.0001, 359.9999, 90.0, 180.0, 180.0001, 179.9999, 45.0, 270.5, -33.3, -359.99, 720.25] + [round(random.uniform(0, 360), 2) for _ in range(40)]
    bad = 0; tr = tf = 0.0
    for ang in angles:
        t = time.perf_counter(); r = _rotate_track_up_viewport(img, ang, out); tr += time.perf_counter() - t
        t = time.perf_counter(); f = fast(img, ang, out); tf += time.perf_counter() - t
        if r.tobytes() != f.tobytes():
            bad += 1
            if bad <= 3:
                d = np.abs(np.asarray(r, dtype=int) - np.asarray(f, dtype=int)); print("DIFF", ang, int((d.max(axis=2) > 0).sum()), int(d.max()))
    print(f"out={out} W={W}: {len(angles)} angles, {bad} differ; pillow {tr/len(angles)*1000:.1f} ms, fast {tf/len(angles)*1000:.1f} ms")
