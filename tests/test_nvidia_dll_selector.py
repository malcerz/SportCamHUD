"""NVIDIA native DLL selection by real GPU architecture (P1.3): Pascal -> telem_nvenc_p400.dll,
Volta and newer -> sc_h_nvenc_native.dll, unknown/mixed/missing -> explicit error (no silent cross-use)."""
import hashlib
from pathlib import Path

import pytest

from src import runtime_paths as rp

PASCAL_P400_SHA256 = "82a5f0a4fbb8294d8cc90dc278ca58939fd5e60b464d43670ba7f8580bd352f8"


def gpu(name, cc):
    return rp.NvidiaGpuInfo(name, cc, "test")


@pytest.fixture()
def runtime(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setattr(rp, "get_nvidia_runtime_dir", lambda: tmp_path)
    monkeypatch.setattr(rp, "NVIDIA_P400_ENABLE_CULL_DEFAULT", False)
    for var in (
        "SC_H_NVENC_DLL_OVERRIDE",
        "SC_H_NVENC_VARIANT",
        "SC_H_NVENC_P400_CULL",
        "TELEM_NVENC_DLL_OVERRIDE",
        "TELEM_NVENC_VARIANT",
        "TELEM_NVENC_P400_CULL",
    ):
        monkeypatch.delenv(var, raising=False)
    return bin_dir


def with_gpus(monkeypatch, *gpus):
    monkeypatch.setattr(rp, "detect_nvidia_gpus", lambda refresh=False: list(gpus))


@pytest.mark.parametrize("cc,expected", [
    ((5, 2), "pascal"), ((6, 0), "pascal"), ((6, 1), "pascal"), ((6, 2), "pascal"),
    ((7, 0), "modern"), ((7, 5), "modern"),
    ((8, 6), "modern"), ((8, 9), "modern"), ((12, 0), "modern"),
])
def test_compute_capability_is_authoritative(cc, expected):
    assert rp.classify_nvidia_architecture(gpu("anything", cc)) == expected


@pytest.mark.parametrize("name,expected", [
    ("Quadro P400", "pascal"), ("NVIDIA GeForce GTX 1080 Ti", "pascal"), ("TITAN Xp", "pascal"),
    ("NVIDIA TITAN V", "modern"), ("Tesla V100-SXM2-16GB", "modern"), ("Quadro GV100", "modern"),
    ("NVIDIA GeForce RTX 5070 Ti", "modern"), ("NVIDIA GeForce GTX 1650", "modern"), ("NVIDIA TITAN RTX", "modern"),
    ("NVIDIA Unheard Of 9000", "unknown"), ("", "unknown"),
])
def test_name_fallback_never_calls_an_unknown_card_modern(name, expected):
    assert rp.classify_nvidia_architecture(gpu(name, None)) == expected


def test_pascal_selects_p400_dll(runtime, monkeypatch):
    (runtime / "telem_nvenc_p400.dll").write_bytes(b"p")
    (runtime / "sc_h_nvenc_native.dll").write_bytes(b"n")
    with_gpus(monkeypatch, gpu("Quadro P400", (6, 1)))
    assert rp.get_nvidia_native_dll() == runtime / "telem_nvenc_p400.dll"


def test_modern_selects_native_dll(runtime, monkeypatch):
    (runtime / "telem_nvenc_p400.dll").write_bytes(b"p")
    (runtime / "sc_h_nvenc_native.dll").write_bytes(b"n")
    with_gpus(monkeypatch, gpu("NVIDIA GeForce RTX 5070 Ti", (12, 0)))
    sel = rp.resolve_nvidia_native_dll_selection()
    assert sel.path == runtime / "sc_h_nvenc_native.dll" and sel.variant == "modern" and not sel.error


def test_modern_gpu_never_falls_back_to_pascal_dll(runtime, monkeypatch):
    (runtime / "telem_nvenc_p400.dll").write_bytes(b"p")          # only the Pascal build is present
    with_gpus(monkeypatch, gpu("NVIDIA GeForce RTX 4090", (8, 9)))
    with pytest.raises(rp.NvidiaDllSelectionError, match="sc_h_nvenc_native.dll"):
        rp.get_nvidia_native_dll()
    assert rp.get_nvidia_native_dll_if_any() is None


def test_pascal_never_falls_back_to_modern_dll(runtime, monkeypatch):
    (runtime / "sc_h_nvenc_native.dll").write_bytes(b"n")
    with_gpus(monkeypatch, gpu("Quadro P400", (6, 1)))
    with pytest.raises(rp.NvidiaDllSelectionError, match="telem_nvenc_p400.dll"):
        rp.get_nvidia_native_dll()


def test_unknown_and_mixed_are_reported(runtime, monkeypatch):
    (runtime / "telem_nvenc_p400.dll").write_bytes(b"p")
    (runtime / "sc_h_nvenc_native.dll").write_bytes(b"n")
    with_gpus(monkeypatch, gpu("NVIDIA Unheard Of 9000", None))
    with pytest.raises(rp.NvidiaDllSelectionError, match="Nie rozpoznano"):
        rp.get_nvidia_native_dll()
    with_gpus(monkeypatch, gpu("Quadro P400", (6, 1)), gpu("NVIDIA GeForce RTX 5070 Ti", (12, 0)))
    with pytest.raises(rp.NvidiaDllSelectionError, match="różnych generacji"):
        rp.get_nvidia_native_dll()


def test_no_gpu_is_reported(runtime, monkeypatch):
    with_gpus(monkeypatch)
    with pytest.raises(rp.NvidiaDllSelectionError, match="Nie wykryto karty"):
        rp.get_nvidia_native_dll()


def test_explicit_user_overrides_win(runtime, monkeypatch, tmp_path):
    with_gpus(monkeypatch, gpu("NVIDIA GeForce RTX 5070 Ti", (12, 0)))
    monkeypatch.setenv("SC_H_NVENC_VARIANT", "p400")
    assert rp.get_nvidia_native_dll() == runtime / "telem_nvenc_p400.dll"
    monkeypatch.delenv("SC_H_NVENC_VARIANT")
    custom = tmp_path / "custom.dll"
    monkeypatch.setenv("SC_H_NVENC_DLL_OVERRIDE", str(custom))
    assert rp.get_nvidia_native_dll() == custom.resolve()


def test_pascal_dll_binary_is_unchanged():
    dll = Path(rp.get_nvidia_runtime_dir()) / "bin" / "telem_nvenc_p400.dll"
    if not dll.exists():
        pytest.skip("Pascal DLL not present in this checkout")
    assert hashlib.sha256(dll.read_bytes()).hexdigest() == PASCAL_P400_SHA256


def test_p400_cull_switch_and_safe_fallback(runtime, monkeypatch):
    p400_dll = runtime / "telem_nvenc_p400.dll"
    cull_dll = runtime / "telem_nvenc_p400_cull.dll"
    p400_dll.write_bytes(b"p")
    cull_dll.write_bytes(b"c")
    with_gpus(monkeypatch, gpu("Quadro P400", (6, 1)))

    # 1. Default before user acceptance: NVIDIA_P400_ENABLE_CULL_DEFAULT is False -> selects telem_nvenc_p400.dll
    assert rp.get_nvidia_native_dll() == p400_dll

    # 2. Enabling NVIDIA_P400_ENABLE_CULL_DEFAULT selects telem_nvenc_p400_cull.dll on Quadro P400
    monkeypatch.setattr(rp, "NVIDIA_P400_ENABLE_CULL_DEFAULT", True)
    sel = rp.resolve_nvidia_native_dll_selection()
    assert sel.path == cull_dll and sel.variant == "pascal-cull"

    # 3. Non-P400 Pascal cards (e.g. GTX 1080 Ti) remain on telem_nvenc_p400.dll unless explicitly overridden
    with_gpus(monkeypatch, gpu("NVIDIA GeForce GTX 1080 Ti", (6, 1)))
    assert rp.get_nvidia_native_dll() == p400_dll

    # 4. Safe fallback: if telem_nvenc_p400_cull.dll is missing, Quadro P400 falls back to telem_nvenc_p400.dll
    with_gpus(monkeypatch, gpu("Quadro P400", (6, 1)))
    cull_dll.unlink()
    assert rp.get_nvidia_native_dll() == p400_dll

    # 5. Explicit TELEM_NVENC_VARIANT=p400_cull also falls back cleanly if cull_dll is absent, and selects cull_dll when present
    monkeypatch.setenv("TELEM_NVENC_VARIANT", "p400_cull")
    assert rp.get_nvidia_native_dll() == p400_dll
    cull_dll.write_bytes(b"c")
    assert rp.get_nvidia_native_dll() == cull_dll

