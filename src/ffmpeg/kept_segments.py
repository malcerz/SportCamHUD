"""CPU cut plan: independently seek original inputs, concatenate decoded frames.

No packet/GOP concat and no intermediate media. Frame counts and local starts
use the same timeline subset as the prepared HUD index view.
"""
from dataclasses import dataclass
from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess

from src.export_ranges import ExportRanges
from src.mp4_edit_list import exact_audio_seek_args
from src.render_logging import render_print as print


@dataclass(frozen=True)
class KeptSegment:
    path: str
    first: int
    frames: int
    output_first: int
    fps: float
    has_audio: bool

    @property
    def start(self):
        return float(Fraction(self.first) / Fraction(self.fps).limit_denominator(1001))

    @property
    def duration(self):
        return float(Fraction(self.frames) / Fraction(self.fps).limit_denominator(1001))


def plan_kept_segments(timeline, cuts, fps, ffmpeg_exe):
    ranges = ExportRanges.from_removed(cuts, timeline.project_duration_s)
    ranges.validate()
    # subset_excluding splits kept() at file boundaries; shared with HUD.
    subset = timeline.subset_excluding(list(ranges.removed))
    print(f"[CUT SEEK] removed={ranges.removed} kept={ranges.kept()}", flush=True)
    audio = {}
    result = []
    offset = 0
    for clip, count in zip(subset.clips, subset.output_frame_counts(fps)):
        if not count:
            continue
        path = str(clip.path)
        if path not in audio:
            probe = subprocess.run(
                [str(Path(ffmpeg_exe).with_name('ffprobe.exe')), '-v', 'error',
                 '-select_streams', 'a:0', '-show_entries', 'stream=index', '-of', 'json', path],
                capture_output=True, text=True, check=True, timeout=30)
            audio[path] = bool(json.loads(probe.stdout).get('streams'))
        segment = KeptSegment(path, round(clip.local_start_s * fps), count, offset, fps, audio[path])
        result.append(segment)
        print(f"[CUT SEEK] segment={len(result)} file={path} seek={segment.start:.9f}s "
              f"source_frames=[{segment.first},{segment.first + count}) "
              f"output_frames=[{offset},{offset + count})", flush=True)
        offset += count
    if not result:
        raise ValueError('No retained video frames')
    return result


def segment_inputs(segments, noautorotate=False):
    args = []
    # Dynamic decoder thread budget: on high core-count CPUs (e.g. 8C/16T),
    # decoding 4K HEVC with -threads 2 throttles decoding to ~29 fps and starves
    # x265, causing CPU utilization to drop to ~47%. Allocate threads dynamically
    # based on logical CPU count and segment count (capped at 8 per input).
    from src.sc_h_env import sc_h_env

    cpu_n = os.cpu_count() or 4
    env_th = (sc_h_env("CPU_DECODER_THREADS", "") or "").strip()
    if env_th.isdigit() and int(env_th) >= 0:
        dec_threads = int(env_th)
    else:
        dec_threads = max(2, min(8, cpu_n // max(1, len(segments))))

    for segment in segments:
        # Accurate input seek discards only the GOP preroll. A half-frame guard
        # avoids rounding a rational frame timestamp above its actual PTS.
        seek = max(0.0, segment.start - 0.25 / segment.fps)
        # Seeking to 0 would skip an AAC priming packet: the sound then starts 21 ms early.
        args += ['-threads', str(dec_threads), *([*exact_audio_seek_args(segment.path), '-ss', f'{seek:.9f}'] if seek > 0 else []),
                 '-t', f'{segment.duration + 0.5 / segment.fps:.9f}']
        if noautorotate:
            args += ['-noautorotate']
        args += ['-i', segment.path]
    return args


def segment_graph(segments, base_filter, fps_arg):
    """Apply the existing base transform per segment before concat (bounded RAM)."""
    graphs = []
    audio_enabled = any(s.has_audio for s in segments)
    for i, segment in enumerate(segments):
        # -ss accurate seek leaves the first frame on the target frame grid.
        transform = base_filter.replace('[0:v]',
            f'[{i}:v]trim=end_frame={segment.frames},settb=expr=1/({fps_arg}),setpts=N,', 1)
        # A side branch selecting only the boundary frames can deadlock
        # framesync with a bounded live HUD pipe. Observe inline instead.
        transform = transform.replace('[base]', f',showinfo@cutseg{i}=checksum=0[sv{i}]')
        graphs.append(transform)
        if audio_enabled:
            # Audio starts at the actual frame boundary, not the seek guard.
            guard = segment.start - max(0.0, segment.start - 0.25 / segment.fps)
            # Round cumulative output positions, not each duration separately:
            # rounding 20 short chunks upward would otherwise accumulate samples.
            rate = Fraction(segment.fps).limit_denominator(1001)
            samples = (round(Fraction(segment.output_first + segment.frames) * 48000 / rate)
                       - round(Fraction(segment.output_first) * 48000 / rate))
            if segment.has_audio:
                graphs.append(f'[{i}:a]atrim=start={guard:.9f},asetpts=PTS-STARTPTS,'
                              f'aresample=48000,aformat=channel_layouts=stereo,'
                              f'apad,atrim=end_sample={samples},asetpts=N/SR/TB[sa{i}]')
            else:
                graphs.append(f'anullsrc=r=48000:cl=stereo,atrim=end_sample={samples}[sa{i}]')
    labels = ''.join(f'[sv{i}]' for i in range(len(segments)))
    # concat uses AV_TIME_BASE (microseconds), which cannot represent 1001/30000.
    # Restore the integer frame grid before framesync or HUD can lag one frame.
    graphs.append(f'{labels}concat=n={len(segments)}:v=1:a=0,settb=expr=1/({fps_arg}),setpts=N[base]')
    if audio_enabled:
        labels = ''.join(f'[sa{i}]' for i in range(len(segments)))
        graphs.append(f'{labels}concat=n={len(segments)}:v=0:a=1,asettb=1/48000,asetpts=N[aout]')
    return ';'.join(graphs), audio_enabled
