"""P10.61F2: the adapter is probed once per session, not on every readiness event."""
import time
from types import SimpleNamespace

import pytest

from src.ffmpeg import generic_d3d11, generic_d3d11_exporter as exporter


@pytest.mark.parametrize("vendor, encoder, validated", [(0x10DE, "hevc_nvenc", False), (0x8086, "hevc_qsv", True)])
def test_adapter_is_probed_once(monkeypatch, vendor, encoder, validated):
    probes, built = [], []
    adapter = SimpleNamespace(vendor_id=vendor, compositor_ok=True)
    monkeypatch.setattr(generic_d3d11, "enumerate_adapters", lambda: probes.append(1) or [adapter])
    monkeypatch.setattr(generic_d3d11, "select_adapter", lambda adapters: adapters[0])
    monkeypatch.setattr(generic_d3d11, "candidate_encoders", lambda _adapter: [encoder])
    monkeypatch.setattr(exporter, "_AMD_PREVAL_ELIGIBLE", None)
    monkeypatch.setattr(exporter, "_INTEL_PREVAL_ELIGIBLE", None)
    monkeypatch.setattr(exporter, "build_and_validate_generic_hud_rects",
                        lambda *_a, **_k: built.append(1) or ([], {"validated": True}))
    for _ in range(4):
        assert exporter.prevalidate_generic_hud_rects_async({"indicators": {}}, 1920, 1080, False, require_auto=True) is False
        end = time.monotonic() + 5
        while exporter._PREVAL_INFLIGHT and time.monotonic() < end:
            time.sleep(0.005)
    assert len(probes) == 2                       # one for AMD, one for Intel
    assert bool(built) is validated
