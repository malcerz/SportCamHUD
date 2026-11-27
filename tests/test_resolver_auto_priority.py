"""P10.52B: resolve_samples_from_sources("auto") follows FIT -> GPX -> GPMF per metric.

Same order as indicators.availability.resolve_indicator_source; camera temperature
(GPMF) and ambient temperature (FIT/GPX atemp) stay separate streams.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.telemetry_resolver import resolve_samples_from_sources

FIT = [(1, "fit")]
GPX = [(1, "gpx")]
GPMF = [(1, "gpmf")]


def _src(fit=None, gpx=None, gpmf=None):
    ns = SimpleNamespace(
        speed_samples=gpmf or [], alt_samples=gpmf or [], track_samples=gpmf or [],
        heading_samples=gpmf or [], temperature_samples=gpmf or [],
        gpx_speed_samples=gpx or [], gpx_alt_samples=gpx or [], gpx_track_samples=gpx or [],
        gpx_heading_samples=gpx or [], gpx_atemp_samples=gpx or [],
    )
    fit_data = {k: fit for k in ("speed", "alt", "heading", "temperature", "atemp")} if fit else {}
    return ns, fit_data


@pytest.mark.parametrize("field", ["speed", "alt", "heading"])
def test_auto_prefers_fit_then_gpx_then_gpmf(field):
    ns, fd = _src(FIT, GPX, GPMF)
    assert resolve_samples_from_sources(field, "auto", gpmf=ns, fit_data=fd, gpx=ns) == FIT
    ns, fd = _src(None, GPX, GPMF)
    assert resolve_samples_from_sources(field, "auto", gpmf=ns, fit_data=fd, gpx=ns) == GPX
    ns, fd = _src(None, None, GPMF)
    assert resolve_samples_from_sources(field, "auto", gpmf=ns, fit_data=fd, gpx=ns) == GPMF


def test_auto_distance_falls_back_per_metric():
    ns, _ = _src(None, [(1, 5.0)], [(1, 7.0)])
    assert resolve_samples_from_sources("distance", "auto", gpmf=ns, fit_data={}, gpx=ns) == [(1, 5.0)]
    ns, _ = _src(None, None, [(1, 7.0)])
    assert resolve_samples_from_sources("distance", "auto", gpmf=ns, fit_data={}, gpx=ns) == [(1, 7.0)]


def test_camera_temperature_never_taken_from_gpx_ambient():
    ns, _ = _src(None, GPX, GPMF)
    assert resolve_samples_from_sources("temperature", "auto", gpmf=ns, fit_data={}, gpx=ns) == GPMF
    assert resolve_samples_from_sources("atemp", "auto", gpmf=ns, fit_data={}, gpx=ns) == GPX
