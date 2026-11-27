"""Map-only GPS policy and immutable-in-practice validated views.

Raw camera/activity streams remain untouched. All map consumers receive the
same selected view; its timestamps are already aligned by the activity loader.
"""
import math
from datetime import datetime, timezone
from collections import OrderedDict
from threading import RLock

_views = OrderedDict()
_lock = RLock()


def epoch(value):
    return value.replace(tzinfo=timezone.utc).timestamp() if value.tzinfo is None else value.timestamp()


def distance(a, b):
    p, q = math.radians(a[1]), math.radians(b[1])
    d = math.sin((q-p)/2)**2 + math.cos(p)*math.cos(q)*math.sin(math.radians(b[2]-a[2])/2)**2
    return 12742000 * math.asin(math.sqrt(min(1., max(0., d))))


class MapTrack(list):
    pass


def map_track(raw, source='unknown'):
    if isinstance(raw, MapTrack):
        return raw
    key = (id(raw), len(raw or ()), source)
    with _lock:
        cached = _views.get(key)
        if cached is not None and cached[0] is raw:
            _views.move_to_end(key)
            return cached[1]
        view = validated_track(raw, source)
        _views[key] = (raw, view)
        while len(_views) > 8:
            _views.popitem(last=False)
        return view


def validated_track(raw, source='unknown'):
    points = []
    invalid = 0
    for row in raw or ():
        try:
            dt, lat, lon = row
            lat, lon = float(lat), float(lon)
            if not isinstance(dt, datetime) or not math.isfinite(epoch(dt)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError('invalid GPS')
            points.append((dt, lat, lon))
        except (ValueError, TypeError, OverflowError):
            invalid += 1
    points.sort(key=lambda p: epoch(p[0]))
    unique = []
    for p in points:
        if unique and epoch(p[0]) == epoch(unique[-1][0]):
            invalid += 1
        else:
            unique.append(p)
    # Break only on physically absurd jumps: >5 km in less time than even
    # 500 km/h travel permits. A normal fast ride (or flight) is unaffected.
    # Reconnect physically compatible groups into clusters so single-point or
    # multi-point jump bursts do not fragment a valid route, and reject
    # disconnected impossible-jump islands when a stable cluster exists.
    impossible = lambda a, b: distance(a, b) > max(5000., abs(epoch(b[0])-epoch(a[0]))*500/3.6)
    groups = []
    for p in unique:
        if not groups or impossible(groups[-1][-1], p):
            groups.append([])
        groups[-1].append(p)
    clusters = []
    for g in groups:
        reach = [c for c in clusters if not impossible(c[-1][-1], g[0])]
        if reach:
            min(reach, key=lambda c: distance(c[-1][-1], g[0])).append(g)
        else:
            clusters.append([g])
    pts = lambda c: [p for g in c for p in g]
    span = lambda c: sum(epoch(g[-1][0])-epoch(g[0][0]) for g in c)
    moving = lambda c: any(distance(c[0][0], p) > 10. for g in c for p in g)
    stable = max(clusters, key=lambda c: (len(pts(c)) >= 3 and moving(c), len(pts(c)), span(c)), default=[])
    selected = pts(stable) if len(pts(stable)) >= 3 else unique
    rejected_jumps = len(unique) - len(selected)
    raw_gap_epochs = set()
    for gi in (getattr(raw, "segment_start_indices", ()) or ()):
        try:
            if 0 < int(gi) < len(raw):
                raw_gap_epochs.add(epoch(raw[int(gi)][0]))
        except Exception:
            pass
    selected_gaps = tuple(
        idx for idx in range(1, len(selected))
        if epoch(selected[idx][0]) in raw_gap_epochs
    )
    result = MapTrack(selected)
    result.source = source
    result.segment_start_indices = selected_gaps
    result.stats = dict(source=source, input=len(raw or ()), valid=len(result),
        rejected=invalid+rejected_jumps, invalid=invalid, isolated_jumps=rejected_jumps,
        bounds=dict(lat_min=min(p[1] for p in result), lat_max=max(p[1] for p in result),
                    lon_min=min(p[2] for p in result), lon_max=max(p[2] for p in result)) if result else None)
    return result


def select_source(tracks, requested='auto'):
    requested = str(requested or 'auto').lower().strip()
    # A valid external route (FIT, then GPX) always precedes the camera GPS.
    # "gpmf" is the legacy camera preference of older layouts: it selects the
    # GoPro route only when neither FIT nor GPX has a usable one (P10.48A).
    order = ([requested] if requested in ('fit', 'gpx') else []) + ['fit', 'gpx', 'gpmf']
    selected = next((s for s in dict.fromkeys(order) if len(tracks.get(s, ())) >= 2), 'none')
    fallback = ''
    if requested == 'gpmf' and selected in ('fit', 'gpx'):
        fallback = f'gpmf: external {selected} GPS route preferred over the camera'
    elif requested in ('fit', 'gpx', 'gpmf') and selected != requested:
        fallback = f'{requested}: no usable GPS route; selected {selected}'
    elif selected == 'gpmf' and requested == 'auto':
        fallback = 'FIT and GPX have no usable GPS route'
    return selected, fallback


def map_headings(track, smoothing=0.):
    """Use existing course/smoothing algorithms, exclusively on map geometry."""
    from src.telemetry_heading import derive_heading_samples, smooth_heading_samples
    cache = getattr(track, '_headings', None)
    if cache is None:
        cache = {}
        if isinstance(track, MapTrack):
            track._headings = cache
    key = float(smoothing)
    if key not in cache:
        samples = derive_heading_samples(track)
        cache[key] = smooth_heading_samples(samples, key) if key > 0 else samples
    return cache[key]
