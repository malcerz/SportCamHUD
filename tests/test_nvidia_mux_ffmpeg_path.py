"""P10.48: the NVIDIA Native LIVE MUX starts the shipped FFmpeg, never whatever "ffmpeg" PATH resolves to.

Found by the isolated portable-package smoke test (PATH = Windows directories only): the bare "ffmpeg" in the
mux command raised FileNotFoundError, so NVIDIA Native could not export on a clean Windows 11.
"""
import inspect
from pathlib import Path

import src.ffmpeg.nvidia_native_exporter as nexp
from src.runtime_paths import get_common_ffmpeg_exe, get_nvidia_ffmpeg_exe


def test_live_mux_command_uses_the_resolved_runtime_ffmpeg():
    source = inspect.getsource(nexp.export_nvidia_native_d3d11)
    assert '"ffmpeg", "-hide_banner"' not in source
    assert source.count('mux_ffmpeg, "-hide_banner"') == 2              # with and without audio
    assert "raw_video_timestamp_args(mux_ffmpeg," in source
    assert "mux_ffmpeg = str(get_nvidia_ffmpeg_exe())" in source


def test_nvidia_ffmpeg_resolves_to_a_shipped_binary(monkeypatch):
    monkeypatch.delenv("TELEM_NVIDIA_FFMPEG_EXE", raising=False)
    exe = Path(get_nvidia_ffmpeg_exe())
    assert exe.is_absolute()
    assert exe.name.lower() == "ffmpeg.exe"
    # no vendor-specific FFmpeg is shipped: the validated common runtime binary is used
    assert exe == Path(get_common_ffmpeg_exe()) or exe.parent.name == "ffmpeg"
