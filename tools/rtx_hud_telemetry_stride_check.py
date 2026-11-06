"""ABI stride check: a multi-state telemetry upload must render exactly like single-state uploads.

For frame k of an N-state upload (`telem_nvenc_set_telemetry(handle, states, N)`, the layout used by every export) the HUD
must equal the HUD rendered from state k alone. A DLL built against a different TelemFrameState size (648 vs 656 bytes)
desynchronises every state after the first and fails this check.

    python tools/rtx_hud_telemetry_stride_check.py [--dll PATH] [--variants C,O] [--start 26880] [--count 100] [--k 50]
"""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import argparse, json, os, pickle
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dll", default=str(ROOT / "runtime/nvidia/bin/telem_nvenc_native.dll"))
    ap.add_argument("--variants", default="C,F,O")
    ap.add_argument("--start", type=int, default=26880)
    ap.add_argument("--count", type=int, default=100)
    ap.add_argument("--k", type=int, default=50)
    args = ap.parse_args()
    os.environ["TELEM_NVENC_DLL_OVERRIDE"] = str(Path(args.dll).resolve())
    from src.ffmpeg.nvidia_native_preview import NvidiaNativePreviewRenderer
    from src.ffmpeg.nvidia_config import telemetry_array_for_dll
    from src.prepared_native_hud import native_states
    from PySide6.QtGui import QImage
    m = ROOT / "scratch/rtx_hud_p0/matrix"
    provider = pickle.load((m / "provider.pickle").open("rb"))
    layouts = json.loads((m / "variants.json").read_text(encoding="utf-8"))

    def arr(image):
        image = image.convertToFormat(QImage.Format_RGBA8888)
        w, h = image.width(), image.height()
        return np.frombuffer(bytes(image.constBits()), dtype=np.uint8).reshape(h, image.bytesPerLine() // 4, 4)[:, :w].astype(np.int16)

    bad = 0
    for variant in args.variants.split(","):
        renderer = NvidiaNativePreviewRenderer(layouts[variant], prepared_hud_provider=provider)
        try:
            single = arr(renderer.render_state_qimage(native_states(provider, args.start + args.k, 1)[0]))
            states = native_states(provider, args.start, args.count)
            renderer.initialize()
            buf = telemetry_array_for_dll(renderer.dll, states, args.count)
            assert renderer.dll.telem_nvenc_set_telemetry(renderer.handle, buf, args.count)
            multi = arr(renderer.render_hud_qimage(args.k))
        finally:
            renderer.close()
        delta = np.abs(single - multi)
        row = dict(variant=variant, k=args.k, max_diff=int(delta.max()), different_pixels=int(np.any(delta, axis=2).sum()))
        bad += row["max_diff"] != 0
        print("STRIDE", json.dumps(row), flush=True)
    print("STRIDE_" + ("PASS" if not bad else "FAIL"), "dll=" + args.dll, flush=True)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
