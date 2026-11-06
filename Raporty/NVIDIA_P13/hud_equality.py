"""HUD pixel-equality A/B for the route-culling change.

Runs the real GUI export (bench.py) twice per segment with the same DLL, TELEM_NV_MAP_ROUTE_CULL=0/1, dumps the HUD
texture (just before the VideoProcessor) of selected frames and compares them pixel by pixel.

Usage: python hud_equality.py DLL OUT_DIR   (segments are fixed below)
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
dll, out = sys.argv[1], Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
SEGMENTS = [(3000, 300), (20000, 300), (40000, 300), (52000, 300)]
report = []
for start, frames in SEGMENTS:
    dumps = {}
    for cull in (0, 1):
        d = out / f"s{start}_cull{cull}"
        d.mkdir(exist_ok=True)
        fr = ",".join(str(start + k) for k in (0, 1, 7, 100, 150, frames - 1))
        env = dict(os.environ, TELEM_NVENC_DLL_OVERRIDE=dll, TELEM_NV_MAP_ROUTE_CULL=str(cull), TELEM_NV_HUD_HASH="1",
                   TELEM_NV_HUD_DUMP_DIR=str(d), TELEM_NV_HUD_DUMP_FRAMES=fr, TELEM_NV_PROFILE="1")
        r = subprocess.run([sys.executable, str(ROOT / "Raporty/NVIDIA_P13/bench.py"), str(d), "--backend", "native_d3d11",
                            "--frames", str(frames), "--start", str(start), "--bitrate", "40M", "--name", "run"],
                           env=env, capture_output=True, text=True, timeout=900)
        txt = r.stdout
        steady = None
        for line in txt.splitlines():
            if "[BENCH RESULT]" in line:
                steady = json.loads(line.split("[BENCH RESULT] ")[1]).get("steady_fps")
        dumps[cull] = (d, steady)
    row = {"start": start, "frames": frames, "steady_fps_cull0": dumps[0][1], "steady_fps_cull1": dumps[1][1], "frames_cmp": []}
    for k in (0, 1, 7, 100, 150, frames - 1):
        f = start + k
        a = np.fromfile(dumps[0][0] / f"hud_{f}.bgra", np.uint8).reshape(2160, 3840, 4)
        b = np.fromfile(dumps[1][0] / f"hud_{f}.bgra", np.uint8).reshape(2160, 3840, 4)
        diff = (a != b).any(axis=2)
        ys, xs = np.nonzero(diff)
        row["frames_cmp"].append({"frame": f, "differing_px": int(diff.sum()),
                                  "bbox": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if len(xs) else None,
                                  "max_delta": int(np.abs(a.astype(int) - b.astype(int)).max())})
    report.append(row)
    print(json.dumps(row), flush=True)
(out / "hud_equality.json").write_text(json.dumps(report, indent=2))
