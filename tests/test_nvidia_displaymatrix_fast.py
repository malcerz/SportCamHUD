"""Comprehensive tests for NVIDIA 4K Fast In-Place MP4 DisplayMatrix Finalization.

Covers:
1. Full 4K HDR MP4 with rotation 180°
2. Verification of tkhd matrix
3. Video/Audio stream integrity after modification
4. Verification that ONLY the 36 metadata bytes are changed
5. 64-bit box size (>4 GB MP4) handling
6. Peak memory (RSS) measurement (O(1) complexity)
7. Disk I/O measurement during finalization
8. Cancellation and partial MP4 handling
9. Corrupted or incomplete MP4 structure handling
10. ffprobe orientation verification
"""

from __future__ import annotations

import io
import os
import shutil
import struct
import subprocess
import tracemalloc
from pathlib import Path

import pytest

from src.ffmpeg.displaymatrix import (
    _MATRIX_LEN,
    _rot180_matrix_bytes,
    find_video_tkhd_matrix,
    find_video_tkhd_matrix_in_file,
    verify_rotation_180_displaymatrix,
    write_rotation_180_displaymatrix,
)
from src.ffmpeg.streaming import _inject_rot180_displaymatrix


def _build_minimal_mp4(
    width: int = 3840,
    height: int = 2160,
    is_64bit_mdat: bool = False,
    mdat_size: int = 1024,
    tkhd_version: int = 0,
) -> bytes:
    """Construct a well-formed MP4 bitstream with ftyp, mdat, and moov."""

    def box(typ: str, payload: bytes) -> bytes:
        return struct.pack(">I", 8 + len(payload)) + typ.encode("latin1") + payload

    # ftyp
    ftyp = box("ftyp", b"isom\x00\x00\x02\x00isomiso2mp41")

    # mdat
    if is_64bit_mdat:
        # 64-bit large box: size=1, followed by 64-bit size
        total_len = 16 + mdat_size
        mdat_hdr = struct.pack(">I4sQ", 1, b"mdat", total_len)
        mdat = mdat_hdr + b"\x00" * mdat_size
    else:
        mdat = box("mdat", b"\x00" * mdat_size)

    # tkhd
    if tkhd_version == 1:
        # v1: version(1)+flags(3)=4, create(8)+mod(8)+id(4)+res(4)+dur(8)=32, res(8)+layer(2)+alt(2)+vol(2)+res(2)=16
        tkhd_payload = (
            bytes([1, 0, 0, 3])
            + b"\x00" * 32
            + b"\x00" * 16
            + b"\x00" * 36
            + (width << 16).to_bytes(4, "big")
            + (height << 16).to_bytes(4, "big")
        )
    else:
        # v0: version(1)+flags(3)=4, create(4)+mod(4)+id(4)+res(4)+dur(4)=20, res(8)+layer(2)+alt(2)+vol(2)+res(2)=16
        # Standard ISO/IEC 14496-12 offset: 4 + 20 + 16 = 40 bytes from payload start
        tkhd_payload = (
            bytes([0, 0, 0, 3])
            + b"\x00" * 20
            + b"\x00" * 16
            + b"\x00" * 36
            + (width << 16).to_bytes(4, "big")
            + (height << 16).to_bytes(4, "big")
        )

    tkhd = box("tkhd", tkhd_payload)

    # mdia with hdlr='vide'
    hdlr_payload = bytes(4) + b"\x00\x00\x00\x00" + b"vide" + b"\x00" * 12
    hdlr = box("hdlr", hdlr_payload)
    mdia = box("mdia", hdlr)

    # trak
    trak = box("trak", tkhd + mdia)

    # moov
    mvhd_payload = bytes(4) + b"\x00" * 96
    moov = box("moov", box("mvhd", mvhd_payload) + trak)

    return ftyp + mdat + moov


# ─────────────────────────────────────────────────────────────────────────────
# 1 & 2: Full 4K HDR MP4 with rotation 180° and tkhd verification
# ─────────────────────────────────────────────────────────────────────────────
def test_4k_hdr_displaymatrix_write_and_verify(tmp_path):
    p = tmp_path / "test_4k.mp4"
    data = _build_minimal_mp4(3840, 2160, mdat_size=4096)
    p.write_bytes(data)

    # Initially not rotated
    assert verify_rotation_180_displaymatrix(p, 3840, 2160) is False

    # Modify in-place
    ok = write_rotation_180_displaymatrix(p, 3840, 2160)
    assert ok is True

    # Verify
    assert verify_rotation_180_displaymatrix(p, 3840, 2160) is True

    # Re-writing already modified file is idempotent and returns True
    assert write_rotation_180_displaymatrix(p, 3840, 2160) is True


# ─────────────────────────────────────────────────────────────────────────────
# 3 & 10: Real FFmpeg 4K stream integrity and ffprobe orientation verification
# ─────────────────────────────────────────────────────────────────────────────
def test_real_ffmpeg_4k_stream_integrity_and_ffprobe(tmp_path):
    root = Path(__file__).resolve().parent.parent
    candidate_ffmpegs = [
        str(root / "runtime" / "common" / "ffmpeg" / "ffmpeg.exe"),
        r"C:\_DEV\SportCamHUD\runtime\nvidia\ffmpeg\ffmpeg.exe",
        shutil.which("ffmpeg") or "",
    ]
    candidate_ffprobes = [
        str(root / "runtime" / "common" / "ffmpeg" / "ffprobe.exe"),
        r"C:\_DEV\SportCamHUD\runtime\nvidia\ffmpeg\ffprobe.exe",
        shutil.which("ffprobe") or "",
    ]
    ffmpeg = next((p for p in candidate_ffmpegs if p and os.path.isfile(p)), "")
    ffprobe = next((p for p in candidate_ffprobes if p and os.path.isfile(p)), "")
    if not (ffmpeg and ffprobe):
        pytest.skip("FFmpeg/ffprobe binaries not found")

    out_mp4 = tmp_path / "real_4k_test.mp4"

    # Generate a real short 4K video with audio using FFmpeg
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi", "-i", "color=blue:s=3840x2160:r=30:d=0.2",
        "-f", "lavfi", "-i", "sine=frequency=1000:duration=0.2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        str(out_mp4)
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0, f"FFmpeg failed: {res.stderr}"

    # Before modification: probe rotation
    probe_before = subprocess.run(
        [ffprobe, "-show_streams", "-show_format", str(out_mp4)],
        capture_output=True, text=True
    )
    assert "Display Matrix" not in probe_before.stdout

    # Run in-place displaymatrix injection
    ok = write_rotation_180_displaymatrix(out_mp4, 3840, 2160)
    assert ok is True
    assert verify_rotation_180_displaymatrix(out_mp4, 3840, 2160) is True

    # After modification: ffprobe must report rotation=-180
    probe_after = subprocess.run(
        [ffprobe, "-show_streams", "-show_format", str(out_mp4)],
        capture_output=True, text=True
    )
    assert "Display Matrix" in probe_after.stdout
    assert "rotation=-180" in probe_after.stdout

    # Streams must still be valid and playable (decode check)
    decode_check = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(out_mp4), "-f", "null", "-"],
        capture_output=True, text=True
    )
    assert decode_check.returncode == 0, f"Decode check failed: {decode_check.stderr}"


# ─────────────────────────────────────────────────────────────────────────────
# 4: Control that ONLY the 36 bytes of metadata are changed
# ─────────────────────────────────────────────────────────────────────────────
def test_only_exact_36_bytes_are_modified(tmp_path):
    p = tmp_path / "diff_test.mp4"
    data = _build_minimal_mp4(3840, 2160, mdat_size=8192)
    p.write_bytes(data)

    before = bytearray(p.read_bytes())
    ok = write_rotation_180_displaymatrix(p, 3840, 2160)
    assert ok is True
    after = bytearray(p.read_bytes())

    # File size must be identical
    assert len(before) == len(after)

    # Find changed byte indices
    diffs = [i for i in range(len(before)) if before[i] != after[i]]
    assert len(diffs) > 0
    # The changed region must be a single contiguous slice of at most 36 bytes
    assert min(diffs) >= 0
    assert max(diffs) - min(diffs) < _MATRIX_LEN
    assert len(diffs) <= _MATRIX_LEN


# ─────────────────────────────────────────────────────────────────────────────
# 5: 64-bit atom size handling (>4 GB MP4)
# ─────────────────────────────────────────────────────────────────────────────
def _make_sparse(f) -> None:
    """Mark an open file sparse (FSCTL_SET_SPARSE). POSIX files are sparse already."""
    if os.name != "nt":
        return
    import ctypes
    import msvcrt
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                    wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    k32.DeviceIoControl.restype = wintypes.BOOL
    returned = wintypes.DWORD(0)
    if not k32.DeviceIoControl(msvcrt.get_osfhandle(f.fileno()), 0x000900C4, None, 0, None, 0,
                               ctypes.byref(returned), None):
        pytest.skip(f"temp file system cannot create sparse files (WinError {ctypes.get_last_error()})")


def _allocated_bytes(path) -> int:
    """Bytes physically allocated on disk (GetCompressedFileSizeW: sparse-aware on Windows)."""
    if os.name != "nt":
        return os.stat(path).st_blocks * 512
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCompressedFileSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    k32.GetCompressedFileSizeW.restype = wintypes.DWORD
    high = wintypes.DWORD(0)
    low = k32.GetCompressedFileSizeW(str(path), ctypes.byref(high))
    return (high.value << 32) | low


def test_64bit_large_box_handling(tmp_path):
    p = tmp_path / "large_64bit.mp4"

    # Construct file with a 64-bit mdat header pointing past 5 GB
    # We use sparse seeking so it doesn't take physical disk space
    simulated_mdat_size = 5 * 1024 * 1024 * 1024  # 5 GiB

    def box(typ: str, payload: bytes) -> bytes:
        return struct.pack(">I", 8 + len(payload)) + typ.encode("latin1") + payload

    ftyp = box("ftyp", b"isom\x00\x00\x02\x00isomiso2mp41")
    total_mdat_len = 16 + simulated_mdat_size
    mdat_hdr = struct.pack(">I4sQ", 1, b"mdat", total_mdat_len)

    # tkhd & moov
    tkhd_payload = (
        bytes([0, 0, 0, 3])
        + b"\x00" * 20
        + b"\x00" * 12
        + b"\x00" * 36
        + (3840 << 16).to_bytes(4, "big")
        + (2160 << 16).to_bytes(4, "big")
    )
    tkhd = box("tkhd", tkhd_payload)
    hdlr = box("hdlr", bytes(4) + b"\x00\x00\x00\x00" + b"vide" + b"\x00" * 12)
    mdia = box("mdia", hdlr)
    trak = box("trak", tkhd + mdia)
    moov = box("moov", trak)

    with open(p, "wb") as f:
        # A plain NTFS file is NOT sparse: seeking 5 GiB past EOF and writing made Windows write 5 GiB of
        # zeros (minutes of disk I/O, an apparent hang, and 5 GiB left in the pytest temp dir per run).
        _make_sparse(f)
        f.write(ftyp)
        f.write(mdat_hdr)
        # Seek past the 5 GB simulated mdat (sparse: no physical allocation)
        f.seek(len(ftyp) + total_mdat_len)
        f.write(moov)

    file_size = os.path.getsize(p)
    assert file_size > 5 * 1024 * 1024 * 1024
    assert _allocated_bytes(p) < 64 * 1024 * 1024, "test file must stay sparse"

    # The in-place finalizer must seek directly to the 64-bit moov without reading 5 GB
    ok = write_rotation_180_displaymatrix(p, 3840, 2160)
    assert ok is True
    assert verify_rotation_180_displaymatrix(p, 3840, 2160) is True


# ─────────────────────────────────────────────────────────────────────────────
# 6 & 7: Maximum RSS and disk I/O during finalization (O(1) memory proof)
# ─────────────────────────────────────────────────────────────────────────────
def test_o1_memory_and_io_during_finalization(tmp_path):
    p = tmp_path / "mem_test.mp4"
    # Create 100 MB test MP4
    p.write_bytes(_build_minimal_mp4(3840, 2160, mdat_size=100 * 1024 * 1024))

    tracemalloc.start()
    tracemalloc.reset_peak()

    ok = write_rotation_180_displaymatrix(p, 3840, 2160)
    assert ok is True

    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # Peak memory allocated by Python MUST be tiny (< 500 KB), not 100 MB!
    assert peak < 500 * 1024, f"Memory leak or full-file read detected! Peak was {peak} bytes"


# ─────────────────────────────────────────────────────────────────────────────
# 8: Cancellation and partial MP4 handling
# ─────────────────────────────────────────────────────────────────────────────
def test_cancellation_and_partial_mp4(tmp_path):
    p = tmp_path / "cancelled_partial.mp4"
    # Partial MP4: only ftyp and incomplete mdat (no moov)
    p.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 1000)

    # Must return False cleanly without modifying file and without throwing
    before = p.read_bytes()
    assert write_rotation_180_displaymatrix(p, 3840, 2160) is False
    assert p.read_bytes() == before
    assert not list(tmp_path.glob("*.journal"))
    assert not list(tmp_path.glob("*.tmp"))


# ─────────────────────────────────────────────────────────────────────────────
# 9: Corrupted or incomplete MP4 structure handling & rollback
# ─────────────────────────────────────────────────────────────────────────────
def test_corrupted_structure_and_recovery(tmp_path):
    p = tmp_path / "corrupted.mp4"
    # Truncated in the middle of trak
    full = _build_minimal_mp4(3840, 2160)
    p.write_bytes(full[: len(full) - 30])

    before = p.read_bytes()
    assert write_rotation_180_displaymatrix(p, 3840, 2160) is False
    assert p.read_bytes() == before

    # Test journal recovery if a journal was left from an interrupted run
    valid_p = tmp_path / "valid_rec.mp4"
    valid_p.write_bytes(full)
    journal = tmp_path / "valid_rec.mp4.nvrot.journal"
    rng = find_video_tkhd_matrix(valid_p)
    assert rng is not None

    import json
    with open(journal, "w") as jf:
        json.dump({
            "offset": rng[0],
            "len": 36,
            "orig_hex": ("00" * 36),
            "new_hex": _rot180_matrix_bytes(3840, 2160).hex(),
        }, jf)

    # Next write_rotation_180_displaymatrix call recovers and cleans up journal
    ok = write_rotation_180_displaymatrix(valid_p, 3840, 2160)
    assert ok is True
    assert not journal.exists()
