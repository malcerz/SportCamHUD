"""Immutable, vendor-neutral export power snapshot and presentation."""
from dataclasses import dataclass, replace
import math


@dataclass(frozen=True)
class PowerSnapshot:
    source: str = ''
    current_w: float | None = None
    avg_w: float | None = None
    max_w: float | None = None
    energy_wh: float | None = None
    samples: int = 0
    partial: bool = False
    reason: str = ''


def freeze_power_stats(monitor, partial=False):
    if monitor is None:
        return PowerSnapshot(partial=partial)
    # Take the cutoff snapshot before releasing resources.  A read already in
    # flight when stop is requested must not extend the export with idle power.
    stats = None
    try:
        if hasattr(monitor, 'get_stats'):
            stats = dict(monitor.get_stats() or {})
    except Exception as exc:
        print(f'[POWER MONITOR] snapshot failed: {exc}', flush=True)
    try:
        stopped = monitor.stop()
        if stats is None:
            stats = dict(stopped or {})
    except Exception as exc:
        print(f'[POWER MONITOR] stop failed: {exc}', flush=True)
        partial = True
    if stats is None:
        return PowerSnapshot(partial=partial)
    samples = int(stats.get('samples') or 0)
    partial = partial or bool(stats.get('error'))
    reason = str(stats.get('reason') or '')
    source = stats.get('measurement') or ('NVIDIA NVML' if monitor.__class__.__name__ == 'NvmlPowerMonitor' else 'GPU power')
    def valid(key):
        try:
            value = float(stats[key])
            return value if math.isfinite(value) and value >= 0 else None
        except (KeyError, TypeError, ValueError):
            return None
    if samples < 1:
        return PowerSnapshot(source=source, partial=partial, reason=reason)
    return PowerSnapshot(source=source, current_w=valid('current_w'), max_w=valid('max_w'),
                         avg_w=valid('avg_w') if samples >= 2 else None,
                         energy_wh=valid('energy_wh') if samples >= 2 else None,
                         samples=samples, partial=partial, reason=reason)


def mark_partial(snapshot, partial):
    return replace(snapshot, partial=snapshot.partial or partial)


def _value(number, unit, decimals=1):
    return f'{number:.{decimals}f} {unit}' if number is not None else 'niedostępne'


def _format_cpu_power(snapshot, prefix, compact):
    """CPU package power: an unavailable measurement hides the field entirely
    (diagnostics stay in the technical log); results measured before a sensor
    disconnect are still shown."""
    names = (('', 'śr ', 'max ', '') if compact else
             ('ostatnia ', 'średnia ', 'maksymalna ', 'energia '))
    values = ((snapshot.current_w, 'W', 1), (snapshot.avg_w, 'W', 1),
              (snapshot.max_w, 'W', 1), (snapshot.energy_wh, 'Wh', 3))
    parts = [f'{name}{value:.{dec}f} {unit}' for name, (value, unit, dec) in zip(names, values)
             if value is not None]
    if not parts:
        return ''
    head = prefix if compact else f'{prefix} ({snapshot.source})'
    return f'{head}: ' + ', '.join(parts)


def format_power(snapshot, compact=False):
    if snapshot is None:
        return ''
    prefix = 'Moc częściowa' if snapshot.partial else 'Moc'
    if 'CPU Package Power' in (snapshot.source or ''):
        return _format_cpu_power(snapshot, prefix, compact)
    if snapshot.current_w is None:
        return f'{prefix}: niedostępne'
    cur = _value(snapshot.current_w, 'W')
    avg = _value(snapshot.avg_w, 'W')
    peak = _value(snapshot.max_w, 'W')
    energy = _value(snapshot.energy_wh, 'Wh', 3)
    if compact:
        if snapshot.source == 'ADLX GPUPower':
            prefix = 'ADLX GPUPower częściowa' if snapshot.partial else 'ADLX GPUPower'
        return f'{prefix}: {cur}, śr {avg}, max {peak}, {energy}'
    return (f'{prefix} ({snapshot.source}): ostatnia {cur}, średnia {avg}, '
            f'maksymalna {peak}, energia {energy}')
