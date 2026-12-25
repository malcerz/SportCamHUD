"""Joined-clip check material and an independent frame / A-V sync check of exported films.

Covers three defects that a frame count or a duration alone does not show: frames hidden by an MP4 edit list,
a lost last frame, and sound that drifts from clip to clip.  Every picture carries its clip and frame number,
every clip has unique noise bursts at known frames, so the check needs neither the application nor its plan.

usage (any Python with numpy, also python\\python.exe of the portable package):
  multiclip_av_check.py make DIR --ffmpeg FFMPEG.EXE            clips + cases.json (about 1 min, 4K HEVC Main10 HLG)
  multiclip_av_check.py list DIR                                cases: clips and cuts, ready for tools/cut_export_probe.py
  multiclip_av_check.py verify DIR CASE OUT.MP4 --ffmpeg FFMPEG.EXE [--json FILE] [--max-offset-ms 10]

verify exit code: 0 - every frame in place and all sound within the limit, 1 - otherwise.
Offset = sound minus picture: positive means that the sound is late.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

FPS_NUM, FPS_DEN = 30000, 1001
FPS = FPS_NUM / FPS_DEN
RATE = 48000
GOP = 30
AUDIO_SHORT_S = 0.020                       # GoPro: the sound of a clip ends about 20 ms before its picture
W, H, CELL, COLS, ROWS = 480, 270, 12, 8, 4  # code canvas, scaled 8x to 3840x2160
CODE_X, CODE_Y = 192, (96, 150)             # the code and its negative, clear of the default HUD layout
CLIP_FRAMES = {1: 91, 2: 77, 3: 104, 4: 83, 5: 96, 6: 70, 7: 88, 8: 99}
TRIM_SOURCE, TRIM_FRAMES, TRIM_FIRST = 9, 150, 45   # cut 15 frames behind a key frame: 15 hidden frames


def _code(clip: int, frame: int) -> np.ndarray:
    value = (clip << 18) | frame
    value = (value << 8) | (sum(value.to_bytes(3, "big")) * 37 + 11) % 256
    return np.array([(value >> (31 - i)) & 1 for i in range(32)], dtype=bool).reshape(ROWS, COLS)


def _picture(clip: int, frame: int) -> bytes:
    img = np.broadcast_to(np.linspace(60, 120, W, dtype=np.float32), (H, W)).copy()
    x = (frame * 7 + clip * 40) % W
    img[:, max(0, x - 6):x + 6] = 170       # moving bar: a repeated or missing frame is visible to the eye too
    bits = np.kron(_code(clip, frame), np.ones((CELL, CELL), dtype=bool))
    for y, block in zip(CODE_Y, (bits, ~bits)):
        img[y:y + ROWS * CELL, CODE_X:CODE_X + COLS * CELL] = np.where(block, 215, 35)
    return img.astype(np.uint8).tobytes()


def _burst(clip: int, frame: int) -> np.ndarray:
    raw = b"".join(hashlib.sha256(f"{clip}/{frame}/{i}".encode()).digest() for i in range(120))
    noise = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768
    noise = np.convolve(noise, np.ones(6) / 6, mode="same")
    fade = np.minimum(1, np.minimum(np.arange(noise.size), np.arange(noise.size)[::-1]) / 96)
    return noise * fade / np.max(np.abs(noise)) * 0.6


def _burst_frames(frames: int) -> list[int]:
    return sorted({*range(2, frames - 8, 15), frames - 5})


def _run(command: list, **kwargs) -> subprocess.CompletedProcess:
    done = subprocess.run([str(c) for c in command], capture_output=True, **kwargs)
    if done.returncode:
        raise RuntimeError(f"{Path(str(command[0])).name}: {done.stderr.decode(errors='replace')[-600:]}")
    return done


def _make_clip(ffmpeg: str, folder: Path, clip: int, frames: int) -> Path:
    out = folder / f"clip{clip:02d}.mp4"
    sound = np.zeros(round((frames / FPS - AUDIO_SHORT_S) * RATE))
    for k in _burst_frames(frames):
        at, burst = round(k / FPS * RATE), _burst(clip, k)
        part = sound[at:at + burst.size]
        part += burst[:part.size]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        wav = Path(tmp) / "sound.wav"
        with wave.open(str(wav), "wb") as handle:
            handle.setnchannels(2), handle.setsampwidth(2), handle.setframerate(RATE)
            handle.writeframes(np.repeat((sound * 32767).astype("<i2"), 2).tobytes())
        _run([ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}",
              "-r", f"{FPS_NUM}/{FPS_DEN}", "-i", "pipe:0", "-i", wav, "-map", "0:v", "-map", "1:a",
              "-vf", "scale=3840:2160:flags=neighbor,format=yuv420p10le",
              "-c:v", "libx265", "-preset", "ultrafast", "-crf", "22", "-profile:v", "main10", "-tag:v", "hvc1",
              "-x265-params", f"log-level=error:keyint={GOP}:min-keyint={GOP}:scenecut=0:bframes=0:open-gop=0:"
              "pools=6:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc:range=limited",
              "-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc",
              "-c:a", "aac", "-b:a", "256k", "-video_track_timescale", "30000",
              "-metadata", f"creation_time=2026-01-01T10:{clip:02d}:00Z", out],
             input=b"".join(_picture(clip, f) for f in range(frames)))
    return out


def make(folder: Path, ffmpeg: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda item: _make_clip(ffmpeg, folder, *item), [*CLIP_FRAMES.items(), (TRIM_SOURCE, TRIM_FRAMES)]))
    source, trimmed = folder / f"clip{TRIM_SOURCE:02d}.mp4", folder / "trimmed.mp4"
    _run([ffmpeg, "-y", "-v", "error", "-ss", f"{(TRIM_FIRST - 0.5) / FPS:.6f}", "-i", source, "-map", "0", "-c", "copy", trimmed])
    clips = {f"clip{c:02d}.mp4": dict(clip=c, first=0, frames=n) for c, n in CLIP_FRAMES.items()}
    # Cut half a frame in front of the first picture on screen: a lossless trim starts both at zero, so the file
    # itself has its sound half a frame late.  That may stay in this clip, but must not move the clips behind it.
    clips["trimmed.mp4"] = dict(clip=TRIM_SOURCE, first=TRIM_FIRST, frames=TRIM_FRAMES - TRIM_FIRST, late_ms=round(500 / FPS, 2))
    three, eight = [f"clip{c:02d}.mp4" for c in (1, 2, 3)], [f"clip{c:02d}.mp4" for c in CLIP_FRAMES]
    a, b = CLIP_FRAMES[1], CLIP_FRAMES[1] + CLIP_FRAMES[2]
    cases = {
        "single": dict(clips=three[2:], cuts=[]),
        "three": dict(clips=three, cuts=[]),
        "single_cuts": dict(clips=three[2:], cuts=[[20, 31], [47, 58], [70, 77]]),
        "trimmed": dict(clips=["trimmed.mp4"], cuts=[]),
        "trimmed_first": dict(clips=["trimmed.mp4", *three[:2]], cuts=[]),
        "trimmed_middle": dict(clips=[three[0], "trimmed.mp4", three[1]], cuts=[]),
        "eight": dict(clips=eight, cuts=[]),
        # over the first border, then up to the second one exactly
        "cuts_on_borders": dict(clips=three, cuts=[[a - 20, a + 15], [b - 25, b]]),
        # the borders stay: a cut that starts at the first one, cuts inside the clips
        "cuts_keep_borders": dict(clips=[*three, "trimmed.mp4", "clip04.mp4"], cuts=[[30, 50], [a, a + 10], [b + 40, b + 60]]),
        # single clips whose joined lengths differ by one frame or a few: a lost last frame depends on the length
        **{f"pair_{x}{y}": dict(clips=[f"clip{x:02d}.mp4", f"clip{y:02d}.mp4"], cuts=[]) for x, y in ((1, 2), (4, 5), (6, 7), (2, 8))},
    }
    (folder / "cases.json").write_text(json.dumps(dict(fps=[FPS_NUM, FPS_DEN], clips=clips, cases=cases), indent=1), encoding="utf-8")


def expected_frames(folder: Path, case: str) -> list[tuple[int, int]]:
    """(clip, frame) of every picture of the finished film."""
    data = json.loads((folder / "cases.json").read_text(encoding="utf-8"))
    film = [(c["clip"], c["first"] + i) for c in (data["clips"][n] for n in data["cases"][case]["clips"]) for i in range(c["frames"])]
    removed = {i for start, end in data["cases"][case]["cuts"] for i in range(start, end)}
    return [f for i, f in enumerate(film) if i not in removed]


def _read_codes(ffmpeg: str, movie: Path) -> list[tuple[int, int] | None]:
    raw = _run([ffmpeg, "-v", "error", "-i", movie, "-map", "0:v:0", "-fps_mode", "passthrough", "-vf",
                f"scale={W}:{H}:flags=area,format=gray", "-f", "rawvideo", "-"]).stdout
    out: list[tuple[int, int] | None] = []
    for img in np.frombuffer(raw, np.uint8).reshape(-1, H, W).astype(np.int16):
        a, b = (img[y:y + ROWS * CELL, CODE_X:CODE_X + COLS * CELL].reshape(ROWS, CELL, COLS, CELL)[:, 3:9, :, 3:9].mean(axis=(1, 3))
                for y in CODE_Y)
        value = int("".join("1" if bit else "0" for bit in (a > b).ravel()), 2)
        clip, frame = value >> 26, (value >> 8) & 0x3FFFF
        out.append((clip, frame) if np.abs(a - b).min() > 25 and np.array_equal(_code(clip, frame), a > b) else None)
    return out


def _packets(ffprobe: str, movie: Path, stream: str) -> list[tuple[float, float, float]]:
    """(pts, dts, duration) of the packets that are played; an edit list marks the hidden ones with D."""
    text = _run([ffprobe, "-v", "error", "-select_streams", stream, "-show_entries",
                 "packet=pts_time,dts_time,duration_time,flags", "-of", "csv=p=0", movie]).stdout.decode()
    rows = [line.split(",") for line in text.split() if line and "N/A" not in line]
    return [tuple(float(x) for x in row[:3]) for row in rows if "D" not in row[3]]


def _sound(ffmpeg: str, movie: Path, audio_filter: str) -> np.ndarray:
    raw = _run([ffmpeg, "-v", "error", "-i", movie, "-map", "0:a:0", "-af", audio_filter, "-ac", "1", "-ar", RATE,
                "-f", "f32le", "-"]).stdout
    return np.frombuffer(raw, np.float32).astype(np.float64)


def _offsets(sound: np.ndarray, shown: list, times: list[float]) -> list[dict]:
    """Position of every burst whose pictures are all in the film, against the picture it belongs to."""
    at = {f: i for i, f in enumerate(shown) if f is not None}
    found, reach = [], RATE * 35 // 100
    for (clip, frame), index in at.items():
        if frame not in _BURSTS[clip] or any((clip, frame + i) not in at for i in (1, 2)):
            continue
        ref, centre = _burst(clip, frame), round(times[index] * RATE)
        lo = max(0, centre - reach)
        window = sound[lo:centre + reach + ref.size]
        if window.size < ref.size:
            found.append(dict(clip=clip, frame=frame, output_s=times[index], offset_ms=None, match=0.0))
            continue
        size = 1 << int(np.ceil(np.log2(window.size + ref.size)))
        corr = np.fft.irfft(np.fft.rfft(window, size) * np.conj(np.fft.rfft(ref, size)), size)[:window.size - ref.size + 1]
        peak = int(np.argmax(corr))
        energy = np.sqrt(np.sum(window[peak:peak + ref.size] ** 2) * np.sum(ref ** 2)) or 1.0
        match = float(corr[peak] / energy)
        found.append(dict(clip=clip, frame=frame, output_s=round(times[index], 4), match=round(match, 3),
                          offset_ms=round((lo + peak - times[index] * RATE) / RATE * 1000, 2) if match > 0.5 else None))
    return sorted(found, key=lambda f: f["output_s"])


_BURSTS = {**{c: set(_burst_frames(n)) for c, n in CLIP_FRAMES.items()}, TRIM_SOURCE: set(_burst_frames(TRIM_FRAMES))}


def verify(folder: Path, case: str, movie: Path, ffmpeg: str, limit_ms: float) -> dict:
    ffprobe = str(Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix))
    want, shown = expected_frames(folder, case), _read_codes(ffmpeg, movie)
    video, audio = _packets(ffprobe, movie, "v:0"), _packets(ffprobe, movie, "a:0")
    times = sorted(p[0] for p in video)
    steps, dts = np.diff(times), [p[1] for p in video]
    # Every sound packet at its own timestamp, as a player does it: gaps are filled, overlaps dropped.
    bursts = _offsets(_sound(ffmpeg, movie, "aresample=async=1:min_hard_comp=0.001:first_pts=0"), shown, times) \
        if audio and len(shown) == len(times) else []
    # The same samples simply put one after another: what a program that ignores the timestamps would hear.
    plain = [b["offset_ms"] for b in _offsets(_sound(ffmpeg, movie, "aresample=async=1:first_pts=0"), shown, times)
             if b["offset_ms"] is not None] if bursts else []
    per_clip: dict[int, list[float]] = {}
    for b in bursts:
        if b["offset_ms"] is not None:
            per_clip.setdefault(b["clip"], []).append(b["offset_ms"])
    medians = [round(float(np.median(v)), 2) for v in per_clip.values()]          # in film order
    offsets = [o for v in per_clip.values() for o in v]
    late = {c["clip"]: c.get("late_ms", 0.0) for c in json.loads((folder / "cases.json").read_text(encoding="utf-8"))["clips"].values()}
    outside = [o for c, v in per_clip.items() for o in v if not -limit_ms <= o <= limit_ms + late.get(c, 0.0)]
    result = dict(
        case=case, movie=str(movie), expected=len(want), frames=len(shown),
        wrong=sum(a != b for a, b in zip(shown, want)) + abs(len(shown) - len(want)),
        unreadable=shown.count(None), first_wrong=next((i for i, (a, b) in enumerate(zip(shown, want)) if a != b), None),
        pts_regular=bool(len(steps) == 0 or np.abs(steps - 1 / FPS).max() < 0.0011),
        dts_increasing=all(b > a for a, b in zip(dts, dts[1:])),
        first_pts_s=times[0] if times else None,
        audio_end_minus_video_end_ms=round((audio[-1][0] + audio[-1][2] - times[-1] - 1 / FPS) * 1000, 1) if audio and times else None,
        bursts=len(bursts), bursts_missing=sum(b["offset_ms"] is None for b in bursts),
        offset_ms_by_clip=medians, drift_ms=round(medians[-1] - medians[0], 2) if medians else None,
        offset_ms_first=offsets[0] if offsets else None, offset_ms_middle=offsets[len(offsets) // 2] if offsets else None,
        offset_ms_last=offsets[-1] if offsets else None,
        offset_ms_worst=max(offsets, key=abs) if offsets else None,
        offset_ms_worst_without_timestamps=max(plain, key=abs) if plain else None, detail=bursts)
    result["ok"] = bool(result["wrong"] == 0 and result["pts_regular"] and result["dts_increasing"] and offsets
                        and not result["bursts_missing"] and not outside)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("make", "list", "verify"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("case", nargs="?")
    parser.add_argument("movie", nargs="?", type=Path)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--max-offset-ms", type=float, default=10.0)
    args = parser.parse_args()
    args.ffmpeg = shutil.which(args.ffmpeg) or str(Path(args.ffmpeg).resolve())
    if args.command == "make":
        make(args.folder, args.ffmpeg)
    if args.command in ("make", "list"):
        for name, case in json.loads((args.folder / "cases.json").read_text(encoding="utf-8"))["cases"].items():
            cuts = [[round(a / FPS, 6), round(b / FPS, 6)] for a, b in case["cuts"]]
            print(f"{name}: {len(expected_frames(args.folder, name))} frames; clips {' '.join(case['clips'])}; cuts {json.dumps(cuts, separators=(',', ':'))}")
        return 0
    if not args.case or not args.movie:
        parser.error("verify needs CASE and OUT.MP4")
    result = verify(args.folder, args.case, args.movie, args.ffmpeg, args.max_offset_ms)
    if args.json:
        args.json.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "detail"}))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
