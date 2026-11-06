"""HUD worker count for the Generic D3D11 backend (P2.C).

Only called from the streaming loop when a Generic export plan is active, so the
other backends (AMD / Intel / NVIDIA Native, CPU x265) keep their own counts.
The choice is made once per export, before the worker pool exists.

Measured on Ryzen 7 7730U (8C/16T, 28 GB), 4K HUD canvas, native AMF, 1800 frames
(Raporty/RAPORT_GENERIC_D3D11_P2C_WORKERS.md): 2 workers 29.2 fps, 3 workers 34.4,
4 workers 36.5; every extra worker costs ~0.88 GB private memory.  At 1080p the
HUD is not the limit (74 fps for 2/3/4 workers), so the existing default stays.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

BASE_WORKERS = 2                   # the count the shared loop already used for Generic
MAX_WORKERS = 4                    # no measurement above 4
MIN_PIXELS = 3840 * 2160 * 3 // 4  # HUD canvases below ~0.75 x 4K gain nothing (1080p measured)
WORKER_COST_BYTES = 900 * 2**20    # measured private bytes per worker at 4K (873-900 MB)
RESERVE_BYTES = 6 * 2**30          # GUI, decoder, encoder, muxer, page cache and the OS (root process alone ~2.1 GB)


@dataclass(frozen=True)
class WorkerChoice:
    workers: int
    reason: str


def choose_generic_hud_workers(hud_w: int, hud_h: int, *, cpu_logical: int, cpu_physical: int | None,
                               available_ram_bytes: int | None, base: int = BASE_WORKERS) -> WorkerChoice:
    """Pick the HUD worker count; never below ``base``."""
    if hud_w * hud_h < MIN_PIXELS:
        return WorkerChoice(base, f"HUD {hud_w}x{hud_h} below the 4K scaling threshold")
    physical = cpu_physical or max(1, cpu_logical // 2)
    # cores: one worker per two physical cores and per four logical CPUs (8C/16T -> 4)
    by_cpu = min(physical // 2, cpu_logical // 4)
    n = max(base, min(MAX_WORKERS, by_cpu))
    reason = f"cpu {physical}C/{cpu_logical}T -> {by_cpu}"
    if available_ram_bytes is None:
        return WorkerChoice(base, reason + ", available RAM unknown -> base")
    while n > base and available_ram_bytes - (n - base) * WORKER_COST_BYTES < RESERVE_BYTES:
        n -= 1
    reason += f", RAM {available_ram_bytes / 2**30:.1f} GB free -> {n}"
    return WorkerChoice(n, reason)


def generic_hud_workers_for_this_machine(hud_w: int, hud_h: int, base: int = BASE_WORKERS) -> WorkerChoice:
    import psutil
    return choose_generic_hud_workers(
        hud_w, hud_h, cpu_logical=os.cpu_count() or 1, cpu_physical=psutil.cpu_count(logical=False),
        available_ram_bytes=int(psutil.virtual_memory().available), base=base)
