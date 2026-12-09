"""Real-media locations for the integration tests (P10.59E3).

No test hardcodes a recording path. A station points the tests at its own clips with:

  SC_H_TEST_MEDIA_HLG        GoPro HEVC Main10 / HLG clip with GPMF
  SC_H_TEST_MEDIA_HLG_FIT    FIT activity recorded together with SC_H_TEST_MEDIA_HLG
  SC_H_TEST_MEDIA_HLG_2      a second clip of the same ride (covered by the same FIT)
  SC_H_TEST_MEDIA_SDR        SDR (BT.709) clip
  SC_H_TEST_MEDIA_SDR_FIT    FIT activity recorded together with SC_H_TEST_MEDIA_SDR

A clip and its FIT are never paired by name, folder or date: a FIT is used only when its own
variable names it. When none of the HLG variables is set, the original development pair is used if it
is present (``LEGACY_HLG*``), so the reference station keeps working without configuration.

A variable that is set but names a missing file is a configuration error and fails the test; media that
is simply not configured on a station skips it with the variable names in the reason.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import pytest

ENV_HLG = "SC_H_TEST_MEDIA_HLG"
ENV_HLG_FIT = "SC_H_TEST_MEDIA_HLG_FIT"
ENV_HLG_2 = "SC_H_TEST_MEDIA_HLG_2"
ENV_SDR = "SC_H_TEST_MEDIA_SDR"
ENV_SDR_FIT = "SC_H_TEST_MEDIA_SDR_FIT"

# Development pair of the reference station (fallback only; pairing documented in the test history).
LEGACY_HLG = Path(r"C:\GoPro\2026-11-02\GX010418.MP4")
LEGACY_HLG_FIT = Path(r"C:\GoPro\2026-11-02\2026-11-02_14-55-08.fit")
LEGACY_HLG_2 = Path(r"C:\GoPro\2026-11-02\GX010417.MP4")

_HLG_VARS = (ENV_HLG, ENV_HLG_FIT, ENV_HLG_2)


@dataclass(frozen=True)
class Media:
    video: Path | None
    fit: Path | None
    reason: str          # why something is unavailable ("" when complete)
    configured: bool     # True when the paths come from SC_H_TEST_MEDIA_* variables


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name, "").strip().strip('"')
    return Path(value) if value else None


def _resolve(video_var: str, fit_var: str, legacy: tuple[Path, Path] | None, *, need_fit: bool) -> Media:
    video, fit = _env_path(video_var), _env_path(fit_var)
    configured = video is not None or fit is not None
    if not configured and legacy is not None and not any(_env_path(v) for v in _HLG_VARS):
        video, fit = legacy
        if video.is_file() and (fit.is_file() or not need_fit):
            return Media(video, fit if fit.is_file() else None, "", False)
        return Media(None, None, f"test media not configured: set {video_var}"
                     + (f" and {fit_var}" if need_fit else ""), False)
    if video is None:
        return Media(None, fit, f"{video_var} is not set" + (f" ({fit_var} alone is not a pair)" if fit else ""),
                     configured)
    if need_fit and fit is None:
        return Media(video, None, f"{fit_var} is not set: the FIT for {video_var} is never guessed", configured)
    return Media(video, fit, "", configured)


def hlg(*, need_fit: bool = True) -> Media:
    return _resolve(ENV_HLG, ENV_HLG_FIT, (LEGACY_HLG, LEGACY_HLG_FIT), need_fit=need_fit)


def hlg_second() -> Media:
    """Second clip of the HLG ride; its FIT is SC_H_TEST_MEDIA_HLG_FIT (or the legacy FIT)."""
    first = hlg()
    second = _env_path(ENV_HLG_2)
    if second is None and not first.configured:
        second = LEGACY_HLG_2 if first.video is not None and LEGACY_HLG_2.is_file() else None
    if second is None:
        return Media(None, first.fit, f"{ENV_HLG_2} is not set", first.configured)
    return Media(second, first.fit, first.reason, True)


def sdr(*, need_fit: bool = True) -> Media:
    return _resolve(ENV_SDR, ENV_SDR_FIT, None, need_fit=need_fit)


def require(media: Media) -> tuple[Path, Path | None]:
    """Return (video, fit) or skip/fail: skip when not configured, fail when configured but missing."""
    if media.reason:
        if media.configured:
            pytest.fail(f"test media misconfigured: {media.reason}")
        pytest.skip(media.reason)
    for path in (media.video, media.fit):
        if path is not None and not path.is_file():
            message = f"test media file does not exist: {path}"
            if media.configured:
                pytest.fail(message + " (check SC_H_TEST_MEDIA_* variables)")
            pytest.skip(message)
    return media.video, media.fit


def available(media: Media) -> bool:
    return not media.reason and all(p is None or p.is_file() for p in (media.video, media.fit))
