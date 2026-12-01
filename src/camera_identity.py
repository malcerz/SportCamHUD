"""Camera model identification from MP4 metadata (read-only, no decode).

The model is taken only from identifiers the camera wrote itself, in this order:

1. ``moov/udta/GPMF`` "Global Settings" device: ``MINF`` (documented as *Camera model*)
   -- e.g. ``MISSION 1``, ``MISSION 1 PRO``, ``HERO13 Black``.
2. ``DVNM`` of the first timed GPMF payload (the ``gpmd`` track), the GPMF device name
   -- e.g. ``MISSION 1``, ``HERO8 Black``.  Generic names (``Camera``...) are ignored.
3. A firmware *family+variant* prefix (``HD9.01``, ``H24.01``...) only for families whose
   prefix belongs to exactly one model; the result is labelled as a firmware inference.

A firmware family alone never names a model: ``H26`` is shared by more than one camera
(MISSION 1 and MISSION 1 PRO), so an unidentified file is reported as plain "GoPro" with
its firmware.  The firmware string comes from ``FMWR`` (GPMF), the ``FIRM`` box or the
container ``firmware`` tag, in that order.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any, BinaryIO, Iterator, Optional

# Firmware "family.variant" prefixes that identify exactly one GoPro model.  Used only when
# the file carries neither MINF nor a specific DVNM.  No entry for families shared by more
# than one model (H26: MISSION 1 / MISSION 1 PRO).
GOPRO_FIRMWARE_VARIANT_MODELS: dict[str, str] = {
    "HD6.01": "HERO6 Black",
    "HD7.01": "HERO7 Black",
    "HD8.01": "HERO8 Black",
    "HD9.01": "HERO9 Black",
    "H21.01": "HERO10 Black",
    "H22.01": "HERO11 Black",
    "H22.03": "HERO11 Black Mini",
    "H23.01": "HERO12 Black",
    "H24.01": "HERO13 Black",
}

_GENERIC_DEVICE_NAMES = {"", "gopro", "camera", "global settings"}
_MAX_UDTA_GPMF = 4 << 20
_MAX_TIMED_PAYLOAD = 8 << 20


def _boxes(f: BinaryIO, start: int, end: int) -> Iterator[tuple[bytes, int, int]]:
    """(type, body_start, box_end) of the boxes in [start, end)."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        head = f.read(8)
        if len(head) < 8:
            return
        size, typ = struct.unpack(">I4s", head)
        hdr = 8
        if size == 1:
            ext = f.read(8)
            if len(ext) < 8:
                return
            size = struct.unpack(">Q", ext)[0]
            hdr = 16
        elif size == 0:
            size = end - pos
        if size < hdr or pos + size > end:
            return
        yield typ, pos + hdr, pos + size
        pos += size


def _child(f: BinaryIO, start: int, end: int, path: list[bytes]) -> Optional[tuple[int, int]]:
    for typ, body, box_end in _boxes(f, start, end):
        if typ == path[0]:
            return (body, box_end) if len(path) == 1 else _child(f, body, box_end, path[1:])
    return None


def _text(value: Any) -> str:
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).split(b"\x00", 1)[0].decode("latin-1", errors="ignore")
    if isinstance(value, (list, tuple)):
        value = "".join(str(v) for v in value)
    return str(value or "").replace("\x00", "").strip()


def _gpmf_devices(data: bytes) -> list[dict[str, Any]]:
    """Top-level DEVC entries as {key: value} of their non-stream KLVs."""
    from src.telemetry_gpmf_new import parse_gpmf_tree

    out = []
    for node in parse_gpmf_tree(data):
        if node.key != "DEVC":
            continue
        out.append({c.key: c.value for c in node.children if c.key != "STRM" and not c.children})
    return out


def _gpmd_samples(f: BinaryIO, moov: tuple[int, int], max_samples: int = 1) -> list[bytes]:
    """Bytes of up to ``max_samples`` leading samples of the first ``gpmd`` track."""
    limit = max(1, int(max_samples))
    for typ, body, end in _boxes(f, *moov):
        if typ != b"trak":
            continue
        stbl = _child(f, body, end, [b"mdia", b"minf", b"stbl"])
        if not stbl:
            continue
        stsd = _child(f, *stbl, [b"stsd"])
        if not stsd:
            continue
        f.seek(stsd[0] + 8)                      # version/flags + entry count
        entry = f.read(8)
        if len(entry) < 8 or entry[4:8] != b"gpmd":
            continue
        co, wide = _child(f, *stbl, [b"stco"]), False
        if co is None:
            co, wide = _child(f, *stbl, [b"co64"]), True
        stsz = _child(f, *stbl, [b"stsz"])
        if not co or not stsz:
            return []
        f.seek(co[0])
        co_hdr = f.read(8)
        if len(co_hdr) < 8:
            return []
        chunk_count = struct.unpack(">I", co_hdr[4:8])[0]
        if chunk_count <= 0:
            return []
        f.seek(stsz[0] + 4)
        stsz_hdr = f.read(8)
        if len(stsz_hdr) < 8:
            return []
        fixed, sample_count = struct.unpack(">II", stsz_hdr)
        take = min(limit, sample_count, chunk_count)
        if take <= 0:
            return []
        if fixed:
            sizes = [fixed] * take
        else:
            raw_sizes = f.read(4 * take)
            if len(raw_sizes) < 4 * take:
                return []
            sizes = list(struct.unpack(f">{take}I", raw_sizes))
        elem_sz = 8 if wide else 4
        fmt_ch = "Q" if wide else "I"
        f.seek(co[0] + 8)
        raw_offs = f.read(elem_sz * take)
        if len(raw_offs) < elem_sz * take:
            return []
        offsets = list(struct.unpack(f">{take}{fmt_ch}", raw_offs))
        out: list[bytes] = []
        for off, sz in zip(offsets, sizes):
            if not sz or sz > _MAX_TIMED_PAYLOAD:
                break
            f.seek(off)
            chunk = f.read(sz)
            if len(chunk) < sz:
                break
            out.append(chunk)
        return out
    return []


def _first_gpmd_sample(f: BinaryIO, moov: tuple[int, int]) -> Optional[bytes]:
    """Bytes of the first sample of the first ``gpmd`` track."""
    samples = _gpmd_samples(f, moov, max_samples=1)
    return samples[0] if samples else None


def read_gpmd_first_samples(path: str | Path, max_samples: int = 2) -> list[bytes]:
    """Read up to ``max_samples`` leading ``gpmd`` samples from an MP4 (no decode)."""
    with open(path, "rb") as f:
        file_end = f.seek(0, 2)
        moov = _child(f, 0, file_end, [b"moov"])
        if not moov:
            return []
        return _gpmd_samples(f, moov, max_samples=max_samples)


def read_mp4_camera_identity(path: str | Path) -> dict[str, str]:
    """Raw camera identifiers from the MP4: ``minf``, ``dvnm``, ``fmwr``, ``firm`` (missing → "")."""
    ids = {"minf": "", "dvnm": "", "fmwr": "", "firm": ""}
    with open(path, "rb") as f:
        file_end = f.seek(0, 2)
        moov = _child(f, 0, file_end, [b"moov"])
        if not moov:
            return ids
        udta = _child(f, *moov, [b"udta"])
        if udta:
            firm = _child(f, *udta, [b"FIRM"])
            if firm and firm[1] - firm[0] <= 256:
                f.seek(firm[0])
                ids["firm"] = _text(f.read(firm[1] - firm[0]))
            gpmf = _child(f, *udta, [b"GPMF"])
            if gpmf and gpmf[1] - gpmf[0] <= _MAX_UDTA_GPMF:
                f.seek(gpmf[0])
                for dev in _gpmf_devices(f.read(gpmf[1] - gpmf[0])):
                    if "MINF" in dev and not ids["minf"]:
                        ids["minf"] = _text(dev["MINF"])
                    if "FMWR" in dev and not ids["fmwr"]:
                        ids["fmwr"] = _text(dev["FMWR"])
        sample = _first_gpmd_sample(f, moov)
        if sample:
            for dev in _gpmf_devices(sample):
                name = _text(dev.get("DVNM"))
                if name:
                    ids["dvnm"] = name
                    break
    return ids


def _display(name: str) -> str:
    return name if name.lower().startswith("gopro") else f"GoPro {name}"


def resolve_camera_model(minf: str = "", dvnm: str = "", firmware: str = "") -> dict[str, str]:
    """Pick the displayed model from the identifiers (see module docstring).

    Returns ``model`` (display name), ``model_source`` and ``firmware``.
    """
    minf, dvnm, firmware = _text(minf), _text(dvnm), _text(firmware)
    if minf and minf.lower() not in _GENERIC_DEVICE_NAMES:
        return {"model": _display(minf), "model_source": "GPMF MINF", "firmware": firmware}
    if dvnm and dvnm.lower() not in _GENERIC_DEVICE_NAMES:
        return {"model": _display(dvnm), "model_source": "GPMF DVNM", "firmware": firmware}
    for prefix, model in GOPRO_FIRMWARE_VARIANT_MODELS.items():
        if firmware.upper().startswith(prefix):
            return {"model": f"GoPro {model}", "model_source": "firmware", "firmware": firmware}
    return {"model": "GoPro", "model_source": "unrecognized", "firmware": firmware}


def identify_camera(path: str | Path, native_device_name: str = "", container_firmware: str = "") -> dict[str, str]:
    """Model and firmware of a GoPro MP4, plus the raw identifiers used.

    ``native_device_name``: the native GPMF parser's device name (used if the MP4 has no DVNM).
    ``container_firmware``: ffprobe's ``firmware`` format tag (last firmware fallback).
    """
    try:
        ids = read_mp4_camera_identity(path)
    except OSError:
        ids = {"minf": "", "dvnm": "", "fmwr": "", "firm": ""}
    firmware = ids["fmwr"] or ids["firm"] or _text(container_firmware)
    res = resolve_camera_model(ids["minf"], ids["dvnm"] or _text(native_device_name), firmware)
    res.update({f"raw_{k}": v for k, v in ids.items()})
    return res
