"""MP4 display-matrix (tkhd) writer for the NVIDIA rotation=180 CUDA fast-path.

High-performance in-place metadata finalization with O(1) memory complexity.
Never reads the whole MP4 into memory, never creates multi-gigabyte bytearrays,
and never creates a multi-gigabyte temporary copy of the video on disk.

Traverses MP4 atom headers using seek/read on file streams, identifies the
video track via hdlr='vide', safely modifies exclusively the 36-byte display
matrix field in the video track's tkhd atom, and verifies in-place.
Includes transaction safety with a lightweight metadata journal and atomic rollback.
"""

from __future__ import annotations

import io
import json
import os
import struct
from pathlib import Path
import subprocess
from typing import BinaryIO, Optional, Union

_MATRIX_LEN = 36


def _u32(b: bytes, off: int = 0) -> int:
    return int.from_bytes(b[off:off + 4], "big")


def _rot180_matrix_bytes(width: int, height: int) -> bytes:
    """36-byte rotation-180 display matrix with (W, H) 16.16 translation."""
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid display dimensions: {width}x{height}")
    neg1 = struct.pack(">i", -1 << 16)
    z = b"\x00\x00\x00\x00"
    wval = struct.pack(">I", width << 16)
    hval = struct.pack(">I", height << 16)
    w_persp = struct.pack(">I", 0x40000000)
    # 3x3 transformation matrix in ISO/IEC 14496-12: [a, b, u, c, d, v, x, y, w]
    # a=-1.0, b=0, u=0, c=0, d=-1.0, v=0, x=width<<16, y=height<<16, w=1.0 (2.30)
    matrix = neg1 + z + z + z + neg1 + z + wval + hval + w_persp
    assert len(matrix) == _MATRIX_LEN
    return matrix


def _iter_file_boxes(f: BinaryIO, start: int, end: int):
    """Yield (box_start, type, payload_start, payload_end) by seeking through box headers.

    Reads only 8-16 bytes per box header, never loading payload data into memory.
    Handles 32-bit and 64-bit box sizes (size == 1) and boxes extending to EOF (size == 0).
    Safely stops without raising on truncated or corrupted structures.
    """
    off = start
    while off < end:
        if off + 8 > end:
            return
        f.seek(off)
        hdr = f.read(8)
        if len(hdr) < 8:
            return
        size = int.from_bytes(hdr[:4], "big")
        typ = hdr[4:8].decode("latin1", errors="replace")
        hdr_len = 8

        if size == 1:
            # 64-bit large box size
            if off + 16 > end:
                return
            hdr_ext = f.read(8)
            if len(hdr_ext) < 8:
                return
            size = int.from_bytes(hdr_ext, "big")
            hdr_len = 16
        elif size == 0:
            # Box extends to end of container / file
            size = end - off

        if size < hdr_len or off + size > end:
            return

        yield off, typ, off + hdr_len, off + size
        next_off = off + size
        if next_off <= off:  # guard against non-advancing / zero-size loop
            return
        off = next_off


def _iter_boxes(b: bytes, start: int, end: int):
    """Yield (box_start, type, payload_start, payload_end) from in-memory bytes.

    Maintained for backward-compatibility with any legacy internal callers.
    """
    return _iter_file_boxes(io.BytesIO(b), start, end)


def find_video_tkhd_matrix_in_file(
    f: BinaryIO, file_size: Optional[int] = None
) -> Optional[tuple[int, int]]:
    """Return (matrix_offset, matrix_end) of the video track's tkhd by seeking through file headers.

    Walks moov -> trak -> [tkhd, mdia -> hdlr] and only selects tracks whose
    hdlr handler is 'vide'. Bounds-checked: any truncated/invalid structure or a
    tkhd whose matrix field would overrun its box yields None.
    Memory consumption is O(1).
    """
    if file_size is None:
        f.seek(0, os.SEEK_END)
        file_size = f.tell()

    for moov_start, moov_typ, moov_p, moov_end in _iter_file_boxes(f, 0, file_size):
        if moov_typ != "moov":
            continue
        for trak_start, trak_typ, trak_p, trak_end in _iter_file_boxes(f, moov_p, moov_end):
            if trak_typ != "trak":
                continue
            tkhd_range = None
            is_video = False
            for c_start, c_typ, c_p, c_end in _iter_file_boxes(f, trak_p, trak_end):
                if c_typ == "tkhd":
                    tkhd_range = (c_start, c_p, c_end)
                elif c_typ == "mdia":
                    for d_start, d_typ, d_p, d_end in _iter_file_boxes(f, c_p, c_end):
                        if d_typ == "hdlr" and d_p + 12 <= d_end:
                            f.seek(d_p + 8)
                            handler = f.read(4).decode("latin1", errors="replace")
                            if handler == "vide":
                                is_video = True
            if tkhd_range and is_video:
                _, tkhd_p, tkhd_end = tkhd_range
                if tkhd_p >= tkhd_end:
                    continue
                f.seek(tkhd_p)
                ver_b = f.read(1)
                if not ver_b:
                    continue
                version = ver_b[0]
                if version == 1:
                    matrix_off = tkhd_p + 52
                elif version == 0:
                    matrix_off = tkhd_p + 40
                else:
                    continue  # unsupported tkhd version -> controlled failure
                if matrix_off < 0 or matrix_off + _MATRIX_LEN > tkhd_end:
                    continue  # matrix would overrun the tkhd box -> ignore track
                return matrix_off, matrix_off + _MATRIX_LEN
    return None


def find_video_tkhd_matrix(
    source: Union[str, Path, bytes, bytearray, memoryview, io.IOBase]
) -> Optional[tuple[int, int]]:
    """Return (matrix_offset, matrix_end) of the video track's tkhd, or None.

    Accepts a file path, an open binary stream, or bytes. Memory consumption is O(1)
    when given a file path or stream.
    """
    if isinstance(source, (str, Path)):
        p = Path(source)
        if not p.is_file():
            return None
        try:
            with open(p, "rb") as f:
                return find_video_tkhd_matrix_in_file(f)
        except OSError:
            return None
    elif isinstance(source, (bytes, bytearray, memoryview)):
        return find_video_tkhd_matrix_in_file(io.BytesIO(source), len(source))
    elif hasattr(source, "seek") and hasattr(source, "read"):
        return find_video_tkhd_matrix_in_file(source)  # type: ignore
    return None


def _recover_journal_if_present(mp4_path: Path) -> None:
    """Recover from an interrupted previous write if a metadata journal exists."""
    journal_path = mp4_path.with_name(mp4_path.name + ".nvrot.journal")
    if not journal_path.is_file():
        return
    try:
        with open(journal_path, "r", encoding="utf-8") as jf:
            jdata = json.load(jf)
        mo = jdata.get("offset")
        orig_hex = jdata.get("orig_hex", "")
        new_hex = jdata.get("new_hex", "")
        orig_bytes = bytes.fromhex(orig_hex) if orig_hex else None
        new_bytes = bytes.fromhex(new_hex) if new_hex else None

        if mo is not None and orig_bytes and len(orig_bytes) == _MATRIX_LEN:
            with open(mp4_path, "r+b") as f:
                f.seek(mo)
                cur = f.read(_MATRIX_LEN)
                # If current bytes are neither new nor orig, restore orig
                if cur != new_bytes and cur != orig_bytes:
                    f.seek(mo)
                    f.write(orig_bytes)
                    f.flush()
                    os.fsync(f.fileno())
        journal_path.unlink(missing_ok=True)
    except Exception:
        pass


def verify_rotation_180_displaymatrix(
    mp4_path: str | Path, width: int, height: int
) -> bool:
    """Re-parse an MP4 and confirm the video track carries the rotation-180 matrix.

    Reads ONLY the 36-byte matrix field after locating it with seeking.
    Memory consumption is O(1).
    """
    path = Path(mp4_path)
    if not path.is_file():
        return False
    try:
        expected = _rot180_matrix_bytes(width, height)
    except ValueError:
        return False
    try:
        with open(path, "rb") as f:
            rng = find_video_tkhd_matrix_in_file(f)
            if not rng:
                return False
            mo, me = rng
            f.seek(mo)
            data = f.read(_MATRIX_LEN)
            if data != expected:
                return False
            # Independent mathematical verification of matrix components:
            # [a, b, u, c, d, v, x, y, w]
            vals = struct.unpack(">9i", data)
            a, b, u, c, d, v, x, y, w = vals
            return (
                a == -65536 and b == 0 and u == 0 and
                c == 0 and d == -65536 and v == 0 and
                x == (width << 16) and y == (height << 16) and
                w == 0x40000000
            )
    except OSError:
        return False


def verify_rotation_180_with_ffprobe(
    mp4_path: str | Path,
    width: Optional[int] = None,
    height: Optional[int] = None,
    ffprobe_exe: str = "ffprobe",
) -> tuple[bool, Optional[int], str]:
    """Independent verification of display matrix using ffprobe.

    Returns (ok, detected_rotation, detail_message).
    """
    path = Path(mp4_path)
    if not path.is_file():
        return False, None, f"File does not exist: {path}"

    cmd = [
        str(ffprobe_exe), "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height:stream_side_data_list",
        "-of", "json", str(path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if res.returncode != 0:
            return False, None, f"ffprobe error (rc={res.returncode}): {res.stderr.strip()}"
        data = json.loads(res.stdout or "{}")
        streams = data.get("streams", [])
        if not streams:
            return False, None, "No video stream found"
        vst = streams[0]
        side_data = vst.get("side_data_list", [])
        found_rot = None
        has_display_matrix = False
        for item in side_data:
            if item.get("side_data_type") == "Display Matrix":
                has_display_matrix = True
                found_rot = item.get("rotation")
                break
        if not has_display_matrix:
            return False, None, "No Display Matrix side data found in video stream"
        if found_rot not in (-180, 180):
            return False, found_rot, f"Unexpected rotation: {found_rot}"
        return True, found_rot, f"Valid 180 display matrix (rotation={found_rot})"
    except Exception as exc:
        return False, None, f"ffprobe exception: {exc}"


def write_rotation_180_displaymatrix(
    mp4_path: str | Path, width: int, height: int
) -> bool:
    """Write in-place and verify the rotation=180 display matrix with O(1) memory.

    Modifies strictly the 36-byte display matrix field in the video track's tkhd atom.
    Never copies or duplicates the MP4 file.

    Transaction safety:
    1. Writes a tiny metadata journal (.nvrot.journal, ~100 bytes) containing the
       original 36 bytes and their offset.
    2. Writes the 36 bytes in-place to the MP4 file.
    3. Flushes and fsyncs file buffers.
    4. Re-reads and verifies the 36 bytes in-place.
    5. On any mismatch or error, rolls back the original 36 bytes, flushes, fsyncs.
    6. On success, removes the journal.

    Returns True only after the written matrix has been re-read and verified.
    On any structural problem (invalid/truncated MP4, missing video track,
    matrix overrun) returns False WITHOUT modifying the file.
    """
    path = Path(mp4_path)
    if not path.is_file():
        return False

    try:
        new_matrix = _rot180_matrix_bytes(width, height)
    except ValueError:
        return False

    _recover_journal_if_present(path)
    journal_path = path.with_name(path.name + ".nvrot.journal")

    try:
        with open(path, "r+b") as f:
            rng = find_video_tkhd_matrix_in_file(f)
            if not rng:
                return False
            mo, me = rng

            f.seek(mo)
            original_bytes = f.read(_MATRIX_LEN)
            if len(original_bytes) != _MATRIX_LEN:
                return False

            if original_bytes == new_matrix:
                # Already up-to-date and verified
                return True

            # Write tiny metadata journal (<200 bytes)
            try:
                journal_data = {
                    "offset": mo,
                    "len": _MATRIX_LEN,
                    "orig_hex": original_bytes.hex(),
                    "new_hex": new_matrix.hex(),
                }
                with open(journal_path, "w", encoding="utf-8") as jf:
                    json.dump(journal_data, jf)
                    jf.flush()
                    os.fsync(jf.fileno())
            except OSError:
                return False

            # In-place write of exactly 36 bytes
            try:
                f.seek(mo)
                f.write(new_matrix)
                f.flush()
                os.fsync(f.fileno())
            except OSError:
                # Rollback attempt
                try:
                    f.seek(mo)
                    f.write(original_bytes)
                    f.flush()
                    os.fsync(f.fileno())
                except OSError:
                    pass
                journal_path.unlink(missing_ok=True)
                return False

            # In-place verification
            f.seek(mo)
            verified = f.read(_MATRIX_LEN)
            if verified != new_matrix:
                # Rollback!
                try:
                    f.seek(mo)
                    f.write(original_bytes)
                    f.flush()
                    os.fsync(f.fileno())
                except OSError:
                    pass
                journal_path.unlink(missing_ok=True)
                return False

            # Success - remove metadata journal
            journal_path.unlink(missing_ok=True)
            return True

    except OSError:
        return False
