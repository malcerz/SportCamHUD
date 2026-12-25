"""Check material (single and joined clips) and an independent frame, sound and HUD check of exported films.

Covers defects that a frame count or a duration alone does not show: frames hidden by an MP4 edit list, a lost
last frame, sound that drifts from clip to clip, sound shorter than the picture, cuts inside trimmed clips, and
a HUD that belongs to another picture.  Every picture carries its clip and frame number, every clip has unique
noise bursts at known frames, and the "hud" clips have a GPS clock and an ISO value of its own for
every picture: the time and the ISO value drawn by the HUD are read back from the pixels.  The check needs neither the application nor its plan.

tools/run_av_check.py exports every case with one encoder and runs this check.

usage (any Python with numpy, also python\\python.exe of the portable package):
  multiclip_av_check.py make DIR --ffmpeg FFMPEG.EXE            clips + cases.json (about 1 min, 4K HEVC Main10 HLG, 3 MB)
  multiclip_av_check.py list DIR                                cases: clips and cuts, ready for tools/cut_export_probe.py
  multiclip_av_check.py verify DIR CASE OUT.MP4 --ffmpeg FFMPEG.EXE [--json FILE] [--max-offset-ms 10]

verify exit code: 0 - every frame in place, all sound within the limit and every HUD time right, 1 - otherwise.
Offset = sound minus picture: positive means that the sound is late.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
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
TRIM_SOURCE, TRIM_FRAMES = 9, 150
# Lossless trims of clip 9: first picture on screen; the key frame in front of it stays hidden in the file.
TRIMS = {"trimmed": 45, "hidden1": 31, "hidden29": 59}
# Copies of a clip whose sound ends earlier: name -> (clip, seconds)
SHORT_AUDIO = {"short053": (7, 0.053), "shortaudio": (3, 0.099), "short053b": (5, 0.053), "shortaudiob": (6, 0.099)}
SKY = 60                                    # code canvas rows without the moving bar: the HUD clock goes there
HUD_START_S = 0.017                         # GPS time of the first picture: half a frame clear of a full second
CAMERA_CLOCK_S = 0.1                        # telemetry clock of the camera at the first picture: never exactly zero
ISO_FIRST = 100                             # ISO value of the first picture of a clip; every further one adds 1


def _code(clip: int, frame: int) -> np.ndarray:
    value = (clip << 18) | frame
    value = (value << 8) | (sum(value.to_bytes(3, "big")) * 37 + 11) % 256
    return np.array([(value >> (31 - i)) & 1 for i in range(32)], dtype=bool).reshape(ROWS, COLS)


def _picture(clip: int, frame: int) -> bytes:
    img = np.broadcast_to(np.linspace(60, 120, W, dtype=np.float32), (H, W)).copy()
    x = (frame * 7 + clip * 40) % W
    img[SKY:, max(0, x - 6):x + 6] = 170    # moving bar: a repeated or missing frame is visible to the eye too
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
    # Every fifth picture: silence or foreign sound at either end of a short kept range has to hit one of them.
    return sorted({*range(2, frames - 8, 5), frames - 5})


def _run(command: list, **kwargs) -> subprocess.CompletedProcess:
    done = subprocess.run([str(c) for c in command], capture_output=True, **kwargs)
    if done.returncode:
        raise RuntimeError(f"{Path(str(command[0])).name}: {done.stderr.decode(errors='replace')[-600:]}")
    return done


def _wav(path: Path, clip: int, frames: int, short_s: float) -> Path:
    sound = np.zeros(round((frames / FPS - short_s) * RATE))
    for k in _burst_frames(frames):
        at, burst = round(k / FPS * RATE), _burst(clip, k)
        part = sound[at:at + burst.size]
        part += burst[:part.size]
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2), handle.setsampwidth(2), handle.setframerate(RATE)
        handle.writeframes(np.repeat((sound * 32767).astype("<i2"), 2).tobytes())
    return path


def _make_clip(ffmpeg: str, folder: Path, clip: int, frames: int) -> Path:
    out = folder / f"clip{clip:02d}.mp4"
    creation = f"creation_time=2026-01-01T10:{clip:02d}:00Z"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        wav = _wav(Path(tmp) / "sound.wav", clip, frames, AUDIO_SHORT_S)
        _run([ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}",
              "-r", f"{FPS_NUM}/{FPS_DEN}", "-i", "pipe:0", "-i", wav, "-map", "0:v", "-map", "1:a",
              "-vf", "scale=3840:2160:flags=neighbor,format=yuv420p10le",
              "-c:v", "libx265", "-preset", "ultrafast", "-crf", "22", "-profile:v", "main10", "-tag:v", "hvc1",
              "-x265-params", f"log-level=error:keyint={GOP}:min-keyint={GOP}:scenecut=0:bframes=0:open-gop=0:"
              "pools=6:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc:range=limited",
              "-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc",
              "-c:a", "aac", "-b:a", "256k", "-video_track_timescale", "30000", "-metadata", creation, out],
             input=b"".join(_picture(clip, f) for f in range(frames)))
        for name, (source, short_s) in SHORT_AUDIO.items():
            if source == clip:
                _run([ffmpeg, "-y", "-v", "error", "-i", out, "-i", _wav(Path(tmp) / f"{name}.wav", clip, frames, short_s),
                      "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k",
                      "-video_track_timescale", "30000", "-metadata", creation, folder / f"{name}.mp4"])
    return out


def _box(kind: bytes, *parts: bytes) -> bytes:
    data = b"".join(parts)
    return struct.pack(">I4s", 8 + len(data), kind) + data


def _table(kind: bytes, *values: int) -> bytes:
    return _box(kind, struct.pack(f">{len(values) + 1}I", 0, *values))


def _boxes(data: bytes, start: int, end: int) -> list[tuple[bytes, int, int]]:
    """(kind, start of the box, end) of the boxes in data[start:end]."""
    found = []
    while start + 8 <= end:
        size, kind = struct.unpack_from(">I4s", data, start)
        size = struct.unpack_from(">Q", data, start + 8)[0] if size == 1 else size or end - start
        found.append((kind, start, start + size))
        start += size
    return found


def _gps_payload(clip: int, index: int) -> bytes:
    """One GoPro telemetry sample (1.001 s, ten GPS9 fixes and an ISO value per picture) of a clip that starts at 10:<clip>:00.017 UTC."""
    def klv(key: bytes, kind: bytes, size: int, data: bytes) -> bytes:
        return key + kind + struct.pack(">BH", size, len(data) // size) + data + b"\0" * (-len(data) % 4)

    start = index * 1.001
    day = 9497                              # 2026-01-01, days since 2000-01-01
    rows = [struct.pack(">7i2H", 5_000_000 + round((start + i * 0.1001) * 900), 5_000_000, 10_000, 10_000, 1000, day,
                        round((10 * 3600 + clip * 60 + HUD_START_S + start + i * 0.1001) * 1000), 150, 3) for i in range(10)]
    stream = b"".join([klv(b"STMP", b"J", 8, struct.pack(">Q", round((CAMERA_CLOCK_S + start) * 1e6))), klv(b"TSMP", b"L", 4, struct.pack(">I", 10 * (index + 1))),
                       klv(b"STNM", b"c", 1, b"GPS (Lat., Long., Alt., 2D, 3D, days, secs, DOP, fix)"), klv(b"TYPE", b"c", 1, b"lllllllSS"),
                       klv(b"SCAL", b"l", 4, struct.pack(">9i", 10_000_000, 10_000_000, 1000, 1000, 100, 1, 1000, 100, 1)),
                       klv(b"GPS9", b"?", 32, b"".join(rows))])
    values = struct.pack(">30H", *(ISO_FIRST + index * 30 + i for i in range(30)))      # 30 pictures are exactly 1.001 s
    sensor = b"".join([klv(b"STMP", b"J", 8, struct.pack(">Q", round((CAMERA_CLOCK_S + start) * 1e6))), klv(b"TSMP", b"L", 4, struct.pack(">I", 30 * (index + 1))),
                       klv(b"STNM", b"c", 1, b"Sensor ISO"), klv(b"ISOE", b"S", 2, values)])
    device = klv(b"DVID", b"L", 4, struct.pack(">I", 1)) + klv(b"DVNM", b"c", 1, b"Check") \
        + klv(b"STRM", b"\0", 1, stream) + klv(b"STRM", b"\0", 1, sensor)
    return klv(b"DEVC", b"\0", 1, device)


def _add_gps(source: Path, out: Path, clip: int, frames: int) -> None:
    """The same film with a GoPro telemetry track (gpmd)."""
    data = source.read_bytes()
    top = {kind: (a, b) for kind, a, b in _boxes(data, 0, len(data))}
    a, b = top[b"moov"]
    if b != len(data):
        raise RuntimeError(f"{source}: moov is not the last box")
    total = round(frames * FPS_DEN / FPS_NUM * 1000)
    lengths = [1001] * (total // 1001) + ([total % 1001] if total % 1001 else [])
    samples = [_gps_payload(clip, i) for i in range(len(lengths))]
    where, offsets = a + 8, []
    for sample in samples:
        offsets.append(where)
        where += len(sample)
    movie = [data[x:y] for _, x, y in _boxes(data, a + 8, b)]
    header = bytearray(movie[0])
    scale, track = struct.unpack_from(">I", header, 20)[0], struct.unpack_from(">I", header, len(header) - 4)[0]
    struct.pack_into(">I", header, len(header) - 4, track + 1)
    matrix = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
    trak = _box(b"trak",
                _box(b"tkhd", struct.pack(">6I", 3, 0, 0, track, 0, total * scale // 1000), b"\0" * 16, matrix, b"\0" * 8),
                _box(b"mdia", _table(b"mdhd", 0, 0, 1000, total, 0x55C40000), _box(b"hdlr", b"\0" * 8, b"meta", b"\0" * 12, b"GoPro MET\0"),
                     _box(b"minf", _box(b"nmhd", b"\0" * 4), _box(b"dinf", _box(b"dref", struct.pack(">2I", 0, 1), _table(b"url ")[:8] + b"\0\0\0\1")),
                          _box(b"stbl", _box(b"stsd", struct.pack(">2I", 0, 1), _box(b"gpmd", b"\0" * 6, b"\0\1")),
                               _table(b"stts", len(lengths), *(v for n in lengths for v in (1, n))), _table(b"stsc", 1, 1, 1, 1),
                               _table(b"stsz", 0, len(samples), *map(len, samples)), _table(b"stco", len(samples), *offsets)))))
    out.write_bytes(data[:a] + _box(b"mdat", *samples) + _box(b"moov", bytes(header), *movie[1:], trak))


def _hide_tail(source: Path, out: Path, frames: int) -> None:
    """The same file with an edit list that ends after `frames` pictures: the rest stays in the file, hidden."""
    data = bytearray(source.read_bytes())
    (_, a, b), = (x for x in _boxes(data, 0, len(data)) if x[0] == b"moov")
    movie = _boxes(data, a + 8, b)
    scale = struct.unpack_from(">I", data, movie[0][1] + 20)[0]
    limit = frames * FPS_DEN * scale // FPS_NUM
    for kind, x, y in movie:
        for _, x2, y2 in (e for e in _boxes(data, x + 8, y) if kind == b"trak" and e[0] == b"edts"):
            at = x2 + 8 + 16                # elst: header 8, version and flags 4, count 4, then the duration
            count = struct.unpack_from(">I", data, at - 4)[0]
            if count != 1 or struct.unpack_from(">I", data, at)[0] < limit:
                raise RuntimeError(f"{source}: unexpected edit list")
            struct.pack_into(">I", data, at, limit)
    out.write_bytes(data)


def make(folder: Path, ffmpeg: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda item: _make_clip(ffmpeg, folder, *item), [*CLIP_FRAMES.items(), (TRIM_SOURCE, TRIM_FRAMES)]))
    clips = {f"clip{c:02d}.mp4": dict(clip=c, first=0, frames=n) for c, n in CLIP_FRAMES.items()}

    def copy(source: str, name: str, *cut: object) -> Path:
        # -ss half a frame in front of the first picture on screen, -t half a frame behind the last one
        _run([ffmpeg, "-y", "-v", "error", *cut, "-i", folder / source, "-map", "0", "-copy_unknown", "-c", "copy", folder / name])
        return folder / name

    def seconds(frame: int) -> str:
        return f"{(frame - 0.5) / FPS:.6f}"

    # Such a trim starts picture and sound at zero, so the file itself has its sound half a frame late.  That may
    # stay in this clip, but must not move the clips behind it.
    late = round(500 / FPS, 2)
    trimmed = lambda first, frames: dict(clip=TRIM_SOURCE, first=first, frames=frames, late_ms=late)
    for name, first in TRIMS.items():
        copy("clip09.mp4", f"{name}.mp4", "-ss", seconds(first))
        clips[f"{name}.mp4"] = trimmed(first, TRIM_FRAMES - first)
    for name, (clip, _) in SHORT_AUDIO.items():
        clips[f"{name}.mp4"] = dict(clip=clip, first=0, frames=CLIP_FRAMES[clip])
    # Trimmed endings: packets left out, pictures hidden by the edit list, both ends at once
    copy("clip08.mp4", "tail.mp4", "-t", seconds(80))
    clips["tail.mp4"] = dict(clip=8, first=0, frames=80)
    _hide_tail(folder / "clip04.mp4", folder / "hiddentail.mp4", 71)
    clips["hiddentail.mp4"] = dict(clip=4, first=0, frames=71)
    _hide_tail(copy("clip09.mp4", "bothends.tmp.mp4", "-ss", seconds(50)), folder / "bothends.mp4", 80)
    (folder / "bothends.tmp.mp4").unlink()
    clips["bothends.mp4"] = trimmed(50, 80)
    # The same films with a GPS clock
    for clip in (1, 2, TRIM_SOURCE):
        frames = CLIP_FRAMES.get(clip, TRIM_FRAMES)
        _add_gps(folder / f"clip{clip:02d}.mp4", folder / f"hud{clip:02d}.mp4", clip, frames)
        clips[f"hud{clip:02d}.mp4"] = dict(clip=clip, first=0, frames=frames)
    copy("hud09.mp4", "hudtrimmed.mp4", "-ss", seconds(TRIMS["trimmed"]))
    clips["hudtrimmed.mp4"] = trimmed(TRIMS["trimmed"], TRIM_FRAMES - TRIMS["trimmed"])

    three, eight = [f"clip{c:02d}.mp4" for c in (1, 2, 3)], [f"clip{c:02d}.mp4" for c in CLIP_FRAMES]
    a, b = CLIP_FRAMES[1], CLIP_FRAMES[1] + CLIP_FRAMES[2]
    around = lambda name: [three[0], f"{name}.mp4", three[1]]
    inside = lambda length: [[a + 10, a + 20], [a + 40, a + 55], [a + length - 12, a + length]]     # the last one ends at the border
    cases = {
        "single": dict(clips=three[2:], cuts=[]),
        "three": dict(clips=three, cuts=[]),
        "single_cuts": dict(clips=three[2:], cuts=[[20, 31], [47, 58], [70, 77]]),
        "trimmed": dict(clips=["trimmed.mp4"], cuts=[]),
        "trimmed_first": dict(clips=["trimmed.mp4", *three[:2]], cuts=[]),
        "trimmed_middle": dict(clips=around("trimmed"), cuts=[]),
        "eight": dict(clips=eight, cuts=[]),
        # over the first border, then up to the second one exactly
        "cuts_on_borders": dict(clips=three, cuts=[[a - 20, a + 15], [b - 25, b]]),
        # the borders stay: a cut that starts at the first one, cuts inside the clips
        "cuts_keep_borders": dict(clips=[*three, "trimmed.mp4", "clip04.mp4"], cuts=[[30, 50], [a, a + 10], [b + 40, b + 60]]),
        # single clips whose joined lengths differ by one frame or a few: a lost last frame depends on the length
        **{f"pair_{x}{y}": dict(clips=[f"clip{x:02d}.mp4", f"clip{y:02d}.mp4"], cuts=[]) for x, y in ((1, 2), (4, 5), (6, 7), (2, 8))},
        # one hidden frame, a whole group of pictures but one
        "hidden1": dict(clips=["hidden1.mp4"], cuts=[]),
        "hidden29": dict(clips=["hidden29.mp4"], cuts=[]),
        "hidden1_middle": dict(clips=around("hidden1"), cuts=[]),
        "hidden29_middle": dict(clips=around("hidden29"), cuts=[]),
        "hidden1_cuts": dict(clips=around("hidden1"), cuts=[[76, 98], [205, 210], [225, 240]]),
        "hidden29_cuts": dict(clips=around("hidden29"), cuts=[[81, 91], [120, 131], [175, 190]]),
        "hidden29_cuts_border": dict(clips=around("hidden29"), cuts=inside(91)),
        "trimmed_cuts": dict(clips=around("trimmed"), cuts=[[86, 96], [110, 115], [150, 170]]),
        "trimmed_single_cuts": dict(clips=["trimmed.mp4"], cuts=[[12, 24], [50, 60]]),
        # endings
        "tail": dict(clips=["tail.mp4"], cuts=[]),
        "hiddentail": dict(clips=["hiddentail.mp4"], cuts=[]),
        "hiddentail_middle": dict(clips=around("hiddentail"), cuts=[]),
        "bothends": dict(clips=["bothends.mp4"], cuts=[]),
        "bothends_cuts": dict(clips=around("bothends"), cuts=inside(80)),
        # sound that ends early: whole film, inside the film, at its end, with cuts, and in many clips one after another
        "short053": dict(clips=["short053.mp4"], cuts=[]),
        "short053_middle": dict(clips=around("short053"), cuts=[]),
        "shortaudio": dict(clips=["shortaudio.mp4"], cuts=[]),
        "shortaudio_middle": dict(clips=around("shortaudio"), cuts=[]),
        "shortaudio_last": dict(clips=[three[0], "shortaudio.mp4"], cuts=[]),
        "shortaudio_cuts": dict(clips=around("shortaudio"), cuts=[[60, 70], [a, a + 10], [150, 161]]),
        "short_many": dict(clips=[three[0], "short053.mp4", "shortaudio.mp4", three[1], "short053b.mp4", "shortaudiob.mp4", "clip08.mp4"], cuts=[]),
        # the time drawn by the HUD against the picture under it
        "hud": dict(clips=["hud01.mp4"], cuts=[[20, 31], [47, 58]], hud=True),
        "hud_trimmed": dict(clips=["hudtrimmed.mp4"], cuts=[], hud=True),
        "hud_trimmed_cuts": dict(clips=["hud01.mp4", "hudtrimmed.mp4", "hud02.mp4"], cuts=[[a - 20, a + 13], [a + 40, a + 55]], hud=True),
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


def _digit(mask: np.ndarray) -> np.ndarray:
    """A character cut to its edges, on a fixed grid: independent of the size and position of the text."""
    rows, cols = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    part = mask[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    y, x = ((np.arange(n) + 0.5) * size / n for n, size in ((36, part.shape[0]), (24, part.shape[1])))
    return np.append(part[y.astype(int)][:, x.astype(int)].astype(float).ravel(), np.full(200, part.shape[1] / part.shape[0]))


def _read_hud(ffmpeg: str, movie: Path, half: int) -> list[tuple[str, int]]:
    """(digits, number of characters) drawn by the HUD at the top of every picture, in its left (0) or right (1) half."""
    from PIL import Image, ImageDraw, ImageFont
    font, digits = ImageFont.truetype(str(Path(r"C:\Windows\Fonts\arial.ttf")), 160), []
    for char in "0123456789":
        image = Image.new("L", (240, 240))
        ImageDraw.Draw(image).text((40, 20), char, font=font, fill=255)
        digits.append(_digit(np.asarray(image) > 128))
    raw = _run([ffmpeg, "-v", "error", "-i", movie, "-map", "0:v:0", "-fps_mode", "passthrough", "-vf",
                f"crop=iw/2:ih*{SKY}/{H}:iw/2*{half}:0,scale=960:240:flags=area,format=gray", "-f", "rawvideo", "-"]).stdout
    out = []
    for img in np.frombuffer(raw, np.uint8).reshape(-1, 240, 960):
        level = float(np.median(img))
        mask = img > (level + float(img.max())) / 2
        inked = np.flatnonzero(np.diff(np.concatenate([[0], mask.any(axis=0).astype(int), [0]])))
        parts = [mask[:, x:y] for x, y in zip(inked[::2], inked[1::2])] if img.max() - level > 40 else []
        heights = [np.ptp(np.flatnonzero(p.any(axis=1))) for p in parts]
        text = "".join(str(int(np.argmin([np.abs(_digit(p) - d).mean() for d in digits])))
                       for p, h in zip(parts, heights) if h > 0.85 * max(heights))      # a colon, a point and "m" are lower than a digit
        out.append((text, len(parts)))
    return out


def _read_clock(ffmpeg: str, movie: Path) -> list[str | None]:
    """HH:MM:SS drawn by the HUD in the upper left corner of every picture."""
    return [f"{t[:2]}:{t[2:4]}:{t[4:]}" if len(t) == 6 and n == 8 else None for t, n in _read_hud(ffmpeg, movie, 0)]


def _hud_shift(ffmpeg: str, movie: Path, shown: list) -> list[float | None]:
    """Pictures between the ISO value drawn by the HUD and the picture under it, against the rest of the clip.

    The clock changes once a second only.  The ISO value changes with every picture, so a single picture with the
    HUD of a neighbour is visible.  None: nothing drawn yet, or the last value of the clip, which stays on.
    """
    drawn = [int(t) if len(t) == 3 else None for t, _ in _read_hud(ffmpeg, movie, 1)]
    pairs = [(f[0], d - ISO_FIRST - f[1], d) if d is not None and f is not None else None for d, f in zip(drawn, shown)]
    clips = {p[0] for p in pairs if p}
    middle = {c: float(np.median([p[1] for p in pairs if p and p[0] == c])) for c in clips}
    last = {c: max(p[2] for p in pairs if p and p[0] == c) for c in clips}
    return [p[1] - middle[p[0]] if p and p[2] < last[p[0]] else None for p in pairs]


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
    data = json.loads((folder / "cases.json").read_text(encoding="utf-8"))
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
    late = {data["clips"][n]["clip"]: data["clips"][n].get("late_ms", 0.0) for n in data["cases"][case]["clips"]}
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
    hud_right = True
    if data["cases"][case].get("hud"):
        # Minutes and seconds that belong to the picture itself; the hour depends on the time zone of the project.
        drawn = _read_clock(ffmpeg, movie)
        clock = [None if f is None else f"{f[0]:02d}:{int(HUD_START_S + f[1] / FPS):02d}" for f in shown]
        bad = [i for i, (d, c) in enumerate(zip(drawn, clock)) if d is None or d[3:] != c]
        shift = _hud_shift(ffmpeg, movie, shown)
        other = [i for i, s in enumerate(shift) if s is not None and abs(s) > 0.5]
        enough = sum(s is not None for s in shift) > 0.5 * len(shown)
        hud_right = len(drawn) == len(clock) and not bad and not other and enough
        result.update(hud_frames=len(drawn), hud_wrong=len(bad), hud_unreadable=drawn.count(None),
                      hud_first_wrong=dict(frame=bad[0], drawn=drawn[bad[0]], expected=clock[bad[0]]) if bad else None,
                      hud_of_other_picture=len(other), hud_other_shifts={i: shift[i] for i in other[:20]},
                      hud_pictures_compared=sum(s is not None for s in shift))
    result["ok"] = bool(result["wrong"] == 0 and result["pts_regular"] and result["dts_increasing"] and offsets
                        and not result["bursts_missing"] and not outside and hud_right)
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
