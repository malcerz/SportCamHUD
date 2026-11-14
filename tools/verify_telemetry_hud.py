import sys
from pathlib import Path
import argparse
from datetime import datetime, timezone, timedelta
import json
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.telemetry_extract import (
    extract_track_samples, extract_track_3d_samples,
    extract_speed_samples, extract_speed_3d_samples,
    extract_altitude_samples, ensure_records_list,
    interpolate_distance, interpolate_altitude, interpolate_speed
)
from src.indicators.frame_data import compute_indicator_auto_ranges

parser = argparse.ArgumentParser(description="Inspect telemetry from a user-supplied video and GPMF cache")
parser.add_argument("video", type=Path)
parser.add_argument("cache_dir", type=Path)
args = parser.parse_args()
video_path = args.video
cache_dir = args.cache_dir
gpmf = json.load(open(cache_dir / "gpmf.json", "r", encoding="utf-8"))
records = ensure_records_list([gpmf])

# 1. Extract fresh samples
t2d = extract_track_samples(records)
t3d = extract_track_3d_samples(records)
s2d = extract_speed_samples(records, prefer_3d=False)
s3d = extract_speed_3d_samples(records)
alts = extract_altitude_samples(records)

print(f"=== SAMPLE_VIDEO Telemetry Extraction Summary ===")
print(f"2D Track count: {len(t2d)}, Start: {t2d[0][0]}, End: {t2d[-1][0]}, Total: {t2d[-1][1]:.2f} m ({t2d[-1][1]/1000:.3f} km)")
print(f"3D Track count: {len(t3d)}, Start: {t3d[0][0]}, End: {t3d[-1][0]}, Total: {t3d[-1][1]:.2f} m ({t3d[-1][1]/1000:.3f} km)")
print(f"Delta 3D - 2D: {t3d[-1][1] - t2d[-1][1]:.2f} m")
print(f"2D Speed count: {len(s2d)}, Min: {min(p[1] for p in s2d):.3f}, Max: {max(p[1] for p in s2d):.3f} km/h")
print(f"3D Speed count: {len(s3d)}, Min: {min(p[1] for p in s3d):.3f}, Max: {max(p[1] for p in s3d):.3f} km/h")
print(f"Altitude count: {len(alts)}, Min: {min(p[1] for p in alts):.3f}, Max: {max(p[1] for p in alts):.3f} m")

# 2. Test auto_ranges
layout = {
    "indicators": {
        "alt_visual": {"enabled": True, "auto_scale": True, "source": "auto"},
        "alt_text": {"enabled": True, "auto_scale": True, "source": "auto"},
        "speed_visual": {"enabled": True, "auto_scale": True, "source": "auto", "speed_mode": "2d"},
        "speed_visual_3d": {"enabled": True, "auto_scale": True, "source": "auto", "speed_mode": "3d"},
        "dist_visual_2d": {"enabled": True, "auto_scale": True, "source": "auto", "distance_mode": "2d"},
        "dist_visual_3d": {"enabled": True, "auto_scale": True, "source": "auto", "distance_mode": "3d"},
    }
}

auto_ranges = compute_indicator_auto_ranges(
    layout,
    speed_samples=s2d,
    speed_3d_samples=s3d,
    track_samples=t2d,
    track_3d_samples=t3d,
    alt_samples=alts,
)

print(f"\n=== Auto Ranges ===")
for k, r in auto_ranges.items():
    print(f"  {k}: min={r[0]:.3f}, max={r[1]:.3f}")


print("Telemetry summary completed.")
