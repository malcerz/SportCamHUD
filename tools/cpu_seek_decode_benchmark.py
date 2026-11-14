"""Measure retained-frame decoding only, independent of HUD and final encoder.

python tools/cpu_seek_decode_benchmark.py <source.mp4> <result-directory>
"""
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.ffmpeg.kept_segments import KeptSegment, segment_inputs, segment_graph


def main():
    source, output = sys.argv[1:3]
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    ff = str(ROOT / 'runtime/common/ffmpeg/ffmpeg.exe')
    fps = 30000 / 1001
    cases = [('short_5s', 1491, 60, 1341), ('long_20m39s', 38489, 60, 1341),
             ('full_4864', 38489, 3523, 1341)]
    if '--boundaries-only' in sys.argv:
        cases = cases[:2]
    results = []
    for name, first, count, prefix in cases:
        segments = [KeptSegment(source, 0, prefix, 0, fps, False),
                    KeptSegment(source, first, count, prefix, fps, False)]
        args = segment_inputs(segments, True)
        # Same four decoder threads as the sequential select baseline.
        args = ['4' if v == '2' and i and args[i-1] == '-threads' else v for i, v in enumerate(args)]
        graph, _ = segment_graph(segments, '[0:v]scale=854:480:flags=lanczos[base]', '30000/1001')
        cmd = [ff, '-nostdin', '-hide_banner', '-loglevel', 'verbose', '-benchmark',
               *args, '-filter_complex', graph, '-map', '[base]', '-an',
               '-fps_mode', 'passthrough', '-f', 'null', '-']
        start = time.monotonic()
        with (output / (name + '.log')).open('wb') as log:
            p = subprocess.run(cmd, stdout=log, stderr=log, timeout=600)
        results.append(dict(case=name, wall_s=round(time.monotonic()-start, 3),
                            expected_frames=prefix+count, returncode=p.returncode, command=cmd))
        (output / 'results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
        print(name, results[-1]['wall_s'], p.returncode, flush=True)
        if p.returncode:
            raise SystemExit(p.returncode)


if __name__ == '__main__':
    main()
