"""Descriptor-level check (NO GPU needed): the speed gauge range the NVIDIA native exporter hands to the DLL must equal the
range the preview/CPU compositor uses.  Run from the tree under test:  python verify_speedometer_range.py [layout.json]
Uses a SYNTHETIC auto_ranges value (logic test only, not a hardware reading)."""
import json, sys
sys.path.insert(0, ".")
from src.ffmpeg.nvidia_native_exporter import build_canonical_indicators
from src.indicators.gauge import _gauge_ticks

layout = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "def_layout.json", encoding="utf-8"))

def gauge(ar):
    g = [i for i in build_canonical_indicators(layout, ar) if i.key == b"speed_text"][0].style.gauge
    return (g.min_val, g.max_val, g.step_val, g.ticks)

for amin, amax in ((0.0, 47.3), (2.3, 47.3), (0.0, 12.0), (0.0, 99.0)):
    prev = _gauge_ticks(float(__import__("math").floor(amin / 10.0) * 10), amax, int(layout["indicators"]["speed_text"].get("ticks", 20)))
    exp = gauge({"speed_text": (amin, amax)})
    print(f"auto_ranges=({amin},{amax}) preview(min,max,step,total_ticks)=({prev[0]},{prev[1]},{prev[2]},{prev[5]}) "
          f"export={exp} {'OK' if exp == (prev[0], prev[1], prev[2], prev[5]) else 'MISMATCH'}")
print("no auto_ranges (legacy static layout value):", gauge(None))
