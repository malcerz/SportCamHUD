"""Rate limits for GUI updates driven by export progress (P10.61E3).

The exporters report every encoded frame. Repainting the Export tab that often costs
the GUI thread most of a CPU core that the render pipeline needs, so each kind of
update has its own frequency. The render loop itself is never delayed: a report that is
not due is only stored, and any change of state is always delivered at once.
"""
from __future__ import annotations

import time
from typing import Any, Hashable

# Progress snapshots delivered to the GUI (progress bar, queue row, state flags).
RENDER_STATE_INTERVAL_S = 0.1
# Statistics text: FPS, ETA, elapsed time, power. A changed text re-lays out the tab.
RENDER_STATS_INTERVAL_S = 0.5


class UpdateThrottle:
    """Allow an update when its key changes, otherwise once per ``interval_s``."""

    def __init__(self, interval_s: float) -> None:
        self.interval_s = float(interval_s)
        self._key: Hashable = None
        self._last: float | None = None

    def reset(self) -> None:
        self._key = None
        self._last = None

    def ready(self, key: Hashable = None, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if self._last is not None and key == self._key and 0.0 <= now - self._last < self.interval_s:
            return False
        self._key = key
        self._last = now
        return True


def render_state_key(state: Any) -> tuple:
    """Everything in a RenderProgressState the user must see without delay."""
    phase = str(getattr(state, "phase", "") or "")
    finalizing = phase == "finalize" or getattr(state, "state", "") == "finalizing"
    prep_total = int(getattr(state, "prep_total", 0) or 0)
    return (
        getattr(state, "generation_id", 0),
        getattr(state, "state", ""),
        phase,
        getattr(state, "progress_mode", ""),
        bool(getattr(state, "completed", False)),
        bool(getattr(state, "cancelled", False)),
        bool(getattr(state, "failed", False)),
        bool(getattr(state, "cancel_requested", False)),
        str(getattr(state, "finalization_stage", "") or "") if finalizing else "",
        bool(getattr(state, "stall_warning", False)),
        str(getattr(state, "prep_phase", "") or "") if phase == "prep" else "",
        phase == "prep" and prep_total > 0 and int(getattr(state, "prep_done", 0) or 0) >= prep_total,
        phase == "render" and int(getattr(state, "frame", 0) or 0) > 0,
        str(getattr(state, "rate_control", "") or ""),
    )
