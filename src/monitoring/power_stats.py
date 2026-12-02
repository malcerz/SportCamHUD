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


def _value(number, unit, decimals, translate):
    return f'{number:.{decimals}f} {unit}' if number is not None else translate('niedostępne')


def _format_cpu_power(snapshot, prefix, compact, translate):
    """CPU package power: an unavailable measurement hides the field entirely
    (diagnostics stay in the technical log); results measured before a sensor
    disconnect are still shown."""
    names = (('', 'śr ', 'max ', '') if compact else
             ('ostatnia ', 'średnia ', 'maksymalna ', 'energia CPU '))
    values = ((snapshot.current_w, 'W', 1), (snapshot.avg_w, 'W', 1),
              (snapshot.max_w, 'W', 1), (snapshot.energy_wh, 'Wh', 3))
    parts = [f'{translate(name)}{value:.{dec}f} {unit}' for name, (value, unit, dec) in zip(names, values)
             if value is not None]
    if not parts:
        return ''
    if compact:
        head = translate('CPU Package Power (częściowa)') if snapshot.partial else 'CPU Package Power'
    else:
        head = f'{prefix} ({snapshot.source})'
    return f'{head}: ' + ', '.join(parts)


def is_cpu_power_snapshot(snapshot):
    if snapshot is None:
        return False
    return 'CPU Package Power' in str(getattr(snapshot, 'source', '') or '')


def format_power(snapshot, compact=False, *, translate=str.format):
    if snapshot is None:
        return ''
    prefix = translate('Moc częściowa') if snapshot.partial else translate('Moc')
    if is_cpu_power_snapshot(snapshot):
        return _format_cpu_power(snapshot, prefix, compact, translate)
    if snapshot.current_w is None:
        return translate('{0}: niedostępne', prefix)
    cur = _value(snapshot.current_w, 'W', 1, translate)
    avg = _value(snapshot.avg_w, 'W', 1, translate)
    peak = _value(snapshot.max_w, 'W', 1, translate)
    energy = _value(snapshot.energy_wh, 'Wh', 3, translate)
    if compact:
        if snapshot.source == 'ADLX GPUPower':
            head = translate('ADLX GPUPower (GPU) częściowa') if snapshot.partial else 'ADLX GPUPower (GPU)'
        else:
            head = translate('GPU Board Power (częściowa)') if snapshot.partial else 'GPU Board Power'
        return translate('{0}: {1}, śr {2}, max {3}, {4}', head, cur, avg, peak, energy)
    src_label = f'GPU Board Power — {snapshot.source}' if snapshot.source else 'GPU Board Power'
    return translate('{0} ({1}): ostatnia {2}, średnia {3}, maksymalna {4}, energia GPU {5}',
                     prefix, src_label, cur, avg, peak, energy)


def format_power_pair(primary_snapshot, cpu_snapshot=None, *, compact=False, separator='\n', translate=str.format):
    """Format primary (GPU or CPU) and optional separate CPU power without summing."""
    primary_text = format_power(primary_snapshot, compact=compact, translate=translate)
    if cpu_snapshot is None or cpu_snapshot is primary_snapshot or is_cpu_power_snapshot(primary_snapshot):
        return primary_text
    cpu_text = format_power(cpu_snapshot, compact=compact, translate=translate)
    if primary_text and cpu_text:
        return f'{primary_text}{separator}{cpu_text}'
    return primary_text or cpu_text
