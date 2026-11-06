import json
import os
import statistics
from pathlib import Path

import numpy as np
from PIL import Image

root = Path(os.environ['TELEM_BENCH_ROOT'])  # directory with the run folders
groups = {'off0': ['off0_1', 'off0_2', 'off0_3'],
          'on0': ['on0_1b', 'on0_2', 'on0_3'],
          'off1': ['off1_1', 'off1_2', 'off1_3'],
          'on1': ['on1_1', 'on1_2', 'on1_3'],
          'six': ['six_off0_1', 'six_off0_2', 'six_off0_3']}
for label, names in groups.items():
    rows = []
    for name in names:
        j = json.loads((root / name / 'export_stats.json').read_text())
        s = j['generic_stats']['stats']
        first = s['encode_window_epoch'][0] - j['render_start_epoch'] if 'render_start_epoch' in j else None
        rows.append(((s['frames_encoded'] - 1) / (s['encode_window_epoch'][1] - s['encode_window_epoch'][0]),
                     j['wall_s'], j['load_s'], s['t_first_encoded_ms'], first))
    summary = []
    for column in zip(*rows):
        values = [x for x in column if x is not None]
        summary.append(tuple(round(x, 2) for x in (min(values), statistics.median(values), max(values))))
    print(label, 'fps, wall_s, load_s, first_pipeline_ms, first_request_s:', summary)

for i in (1, 2, 3):
    path = root / 'gauge_compare'
    a = np.asarray(Image.open(path / f'generic_{i}.png').convert('RGB'), dtype=np.int16)[:-20]
    b = np.asarray(Image.open(path / f'native_{i}.png').convert('RGB'), dtype=np.int16)[20:]
    d = np.abs(a - b)
    print('aligned crop', i, 'max', int(d.max()), 'MAE', round(float(d.mean()), 3),
          'different_pixels', int(np.any(d != 0, axis=2).sum()), 'pixels', a.shape[0] * a.shape[1])
