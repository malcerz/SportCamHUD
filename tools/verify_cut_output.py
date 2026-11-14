"""Check an exported cut MP4 against its sources: exported regions, A/V continuity.

usage: verify_cut_output.py <result.json>   (result.json written by cut_export_probe.py)
Compares per-frame mean luma and 8 kHz mono audio of the export against the
expected concatenation of the kept source ranges; reports the best lag and Pearson r.
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

FF = str(Path(__file__).resolve().parents[1] / "runtime" / "common" / "ffmpeg" / "ffmpeg.exe")
res = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out = Path(sys.argv[1]).with_suffix(".mp4")
clips = res.get("clips") or []
if not clips:
    clips = [[None, 0.0, res["duration"]]]
SRC_FIRST = res.get("_single_src")
fps = 30000 / 1001


def segments():
    for ks, ke in res["expected_kept"]:
        for path, g0, g1 in clips:
            a, b = max(ks, g0), min(ke, g1)
            if b - a > 1e-6:
                yield path, a - g0, b - a


def luma(path, ss, dur, w=16, h=9):
    cmd = [FF, "-v", "error", "-hwaccel", "d3d11va", "-ss", f"{ss:.6f}", "-t", f"{dur:.6f}", "-i", str(path), "-an",
           "-vf", f"scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, w * h).astype(np.float32).mean(axis=1)


def pcm(path, ss=None, dur=None):
    cmd = [FF, "-v", "error"] + (["-ss", f"{ss:.6f}", "-t", f"{dur:.6f}"] if ss is not None else []) + \
          ["-i", str(path), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True).stdout, np.int16).astype(np.float32)


def best_lag(a, b, maxlag):
    a = (a - a.mean()) / (a.std() + 1e-9)
    b = (b - b.mean()) / (b.std() + 1e-9)
    n = min(len(a), len(b))
    best = (0, -2)
    for lag in range(-maxlag, maxlag + 1):
        x = a[max(0, lag):n + min(0, lag)] if lag >= 0 else a[:n + lag]
        y = b[:len(x)] if lag >= 0 else b[-lag:-lag + len(x)]
        m = min(len(x), len(y))
        if m < 10:
            continue
        r = float(np.corrcoef(x[:m], y[:m])[0, 1])
        if r > best[1]:
            best = (lag, r)
    return best


report = {"output": str(out)}
segs = list(segments())
if not segs:
    raise SystemExit("no segments")
src_path = lambda p: p if p else res["_single_src"]
exp_v = np.concatenate([luma(src_path(p), s, d) for p, s, d in segs])
got_v = luma(out, 0, 1e9)
report["video_frames_expected"] = int(len(exp_v))
report["video_frames_got"] = int(len(got_v))
lag, r = best_lag(got_v, exp_v, 6)
report["video_best_lag_frames"], report["video_pearson_r"] = lag, round(r, 4)
report["video_pearson_r_at_lag0"] = round(best_lag(got_v, exp_v, 0)[1], 4)

exp_a = np.concatenate([pcm(src_path(p), s, d) for p, s, d in segs])
got_a = pcm(out)
report["audio_samples_expected"], report["audio_samples_got"] = int(len(exp_a)), int(len(got_a))
step = 8  # compare on a 1 kHz envelope
env = lambda x: np.abs(x[: len(x) // step * step]).reshape(-1, step).mean(axis=1)
lag_a, r_a = best_lag(env(got_a), env(exp_a), 60)
report["audio_best_lag_ms"], report["audio_envelope_pearson_r"] = lag_a, round(r_a, 4)
report["audio_envelope_pearson_r_at_lag0"] = round(best_lag(env(got_a), env(exp_a), 0)[1], 4)
print(json.dumps(report, indent=1))
Path(sys.argv[1]).with_suffix(".verify.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
