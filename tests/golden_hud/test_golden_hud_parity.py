import sys
import pytest
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from tests.golden_hud.run_golden_test import run_test

def test_nvidia_native_golden_hud_parity():
    """Verify that NVIDIA Native Direct2D telemetry renderer meets the Visual Parity
    contract against canonical Golden Frame:
      - Overall active canvas IoU >= 70.0%
      - Render time <= 50.0 ms (4K UHD on Quadro P400)
      - Complex indicators (map, charts, time display, lean) >= 65% IoU
    """
    passed = run_test()
    assert passed, "NVIDIA Native Golden Frame Parity test failed"

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
