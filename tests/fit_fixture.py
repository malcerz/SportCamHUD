"""Minimal FIT encoder: a real, decodable activity file with developer fields from several apps.

The developer-field tests were written against a private ride that is not in the repository. On a machine without
it they use this generated file, which goes through the same parser and has the same structure: 4299 records,
``battery_pct`` declared by two developer apps (2:1 and 3:2), the first of them (with ``solar_pct``) present only
in 2340 records.
"""
from __future__ import annotations

import struct
import tempfile
from pathlib import Path

RECORDS, RECORDS_APP2 = 4299, 2340
_T0 = 1_155_000_000                       # FIT epoch seconds (2026-08)
_FLOAT32, _UINT8, _UINT16 = 0x88, 0x02, 0x84
# (app index, field number, base type, name, unit); app 2 is missing from the last records
_DEV = [
    (1, 0, _FLOAT32, "curVpower", "W"), (1, 1, _FLOAT32, "solar", "%"), (1, 2, _FLOAT32, "battery", "%"),
    (1, 3, _FLOAT32, "discharge", "%/h"), (1, 4, _FLOAT32, "K1", ""), (1, 5, _FLOAT32, "K2", ""),
    (3, 2, _UINT8, "battery_pct", "%"),
    (2, 0, _UINT8, "solar_pct", "%"), (2, 1, _UINT8, "battery_pct", "%"),
]
_SIZE = {_FLOAT32: 4, _UINT8: 1, _UINT16: 2}
_FMT = {_FLOAT32: "f", _UINT8: "B", _UINT16: "H"}
_STD = [(253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85), (2, 2, 0x84), (3, 1, 0x02), (5, 4, 0x86), (6, 2, 0x84), (13, 1, 0x01)]


def _crc(data: bytes) -> int:
    table = (0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
             0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400)
    crc = 0
    for b in data:
        for n in (b & 0xF, b >> 4):
            crc = ((crc >> 4) & 0x0FFF) ^ table[crc & 0xF] ^ table[n]
    return crc


def _definition(local: int, message: int, fields, dev=()) -> bytes:
    out = struct.pack("<BBBHB", 0x40 | (0x20 if dev else 0) | local, 0, 0, message, len(fields))
    out += b"".join(struct.pack("<BBB", *f) for f in fields)
    if dev:
        out += struct.pack("<B", len(dev)) + b"".join(struct.pack("<BBB", num, _SIZE[t], app) for app, num, t, _n, _u in dev)
    return out


def developer_fit(private: Path) -> Path:
    """The private ride when this machine has it, otherwise the generated file (removed with the session TEMP)."""
    if private.is_file():
        return private
    path = Path(tempfile.gettempdir()) / "sc_h_developer_fields.fit"
    return path if path.is_file() else write_developer_fit(path)


def write_developer_fit(path: Path) -> Path:
    body = bytearray(_definition(0, 0, [(0, 1, 0x00), (1, 2, 0x84), (4, 4, 0x86)]))
    body += struct.pack("<BBHI", 0, 4, 1, _T0)                                           # file_id: activity
    body += _definition(1, 207, [(1, 16, 0x0D), (3, 1, 0x02)])                           # developer_data_id
    for app in (1, 2, 3):
        body += struct.pack("<B16sB", 1, bytes([app]) * 16, app)
    body += _definition(2, 206, [(0, 1, 0x02), (1, 1, 0x02), (2, 1, 0x02), (3, 16, 0x07), (8, 8, 0x07)])
    for app, num, base, name, unit in _DEV:                                              # field_description
        body += struct.pack("<BBBB16s8s", 2, app, num, base, name.encode(), unit.encode())
    common = [d for d in _DEV if d[0] != 2]
    body += _definition(3, 20, _STD, _DEV) + _definition(4, 20, _STD, common)
    fmt = {3: "<B" + "IiiHBIHb" + "".join(_FMT[d[2]] for d in _DEV), 4: "<B" + "IiiHBIHb" + "".join(_FMT[d[2]] for d in common)}
    semi = 2 ** 31 / 180.0
    for i in range(RECORDS):
        std = (_T0 + i, int((52.0 + i * 5e-5) * semi), int(21.0 * semi), int((120 + 500) * 5), 120 + i % 40,
               i * 556, 5560, 24 + i % 10)
        dev = (150.0 + i % 50, 40.0 + i % 20, 90.0 - i / 100.0, 6.5, 1.0, 2.0, 90 - i // 100)
        app2 = (i % 50, 80 - i // 100)
        body += struct.pack(fmt[3], 3, *std, *dev, *app2) if i < RECORDS_APP2 else struct.pack(fmt[4], 4, *std, *dev)
    header = struct.pack("<BBHI4s", 14, 0x20, 2195, len(body), b".FIT")
    header += struct.pack("<H", _crc(header))
    data = header + bytes(body)
    path.write_bytes(data + struct.pack("<H", _crc(data)))
    return path
