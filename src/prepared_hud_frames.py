"""One prepared per-frame HUD model; consumers never resolve telemetry again."""
from __future__ import annotations
import math
import pickle
import tempfile
from pathlib import Path


class HUDNotReady(RuntimeError):
    pass


class HUDFrameRangeMismatch(HUDNotReady):
    """The prepared HUD model exists, but its frame range is not the range being exported.

    Unlike a plain HUDNotReady this is not cured by waiting or by reloading the project:
    the message names the actual source/output frame ranges that disagree.
    """


class PreparedHUDFrameProvider:
    def __init__(self, cache, fps, timeline=None):
        if cache is None or cache.frames < 1:
            raise HUDNotReady("NOT READY: brak przygotowanych klatek HUD")
        if hasattr(cache, "built_frames") and cache.built_frames != cache.frames:
            raise HUDNotReady("NOT READY: tabela HUD nie jest kompletna")
        self.cache, self.fps, self.timeline = cache, float(fps), timeline
        self.frames = int(cache.frames)
        self._snapshot = None

    def frame_index(self, seconds):
        seconds = max(0.0, float(seconds))
        if self.timeline is not None and getattr(self.timeline, "clip_count", 0):
            clip, local = self.timeline.global_to_clip(seconds)
            counts = self.timeline.output_frame_counts(self.fps)
            index = (sum(counts[:clip]) + int(math.floor(local * self.fps + .5))
                     - round(self.timeline.clips[clip].local_start_s * self.fps)) if clip is not None else 0
        else:
            index = int(math.floor(seconds * self.fps + .5))
        return min(self.frames - 1, max(0, index))

    def frame(self, frame_index, channels=None):
        if not 0 <= frame_index < self.frames:
            raise IndexError(frame_index)
        data = self.cache.lookup(int(frame_index))
        from src.indicators.prepared_metrics import bind_metric_values
        return bind_metric_values(data, getattr(self, "data_layout", {}), self.cache, int(frame_index), channels)

    def at_time(self, seconds):
        return self.frame(self.frame_index(seconds))

    def prepare_snapshot(self):
        # Prepared data only, never Esri tiles or raw IMU arrays. A child receives
        # a small descriptor, not another pickle of all frame records in its job.
        if self._snapshot is None:
            root = Path(tempfile.mkdtemp(prefix="SportCamHUD_prepared_"))
            path = root / "hud_frames.pickle"
            with path.open("wb") as output:
                # Never pickle the full FrameRec graph: the C pickler holds the
                # GIL long enough to freeze Qt even from a background thread.
                # Frame columns are published separately and mapped by children.
                pickle.dump((self.fps, self.timeline), output, protocol=5)
            self._snapshot = str(path)
        return self._snapshot

    def prepare_columnar(self, source_ctx=None):
        from dataclasses import fields
        import numpy as np
        from src.render_telemetry_cache import RenderTelemetryCache, RenderTelemetryStatic
        records, static = self.cache.records, self.cache.static
        def column(values):
            return np.array([float(v) if v is not None else np.nan for v in values], dtype=np.float64)
        names = {"speed": "speed_value", "dist": "distance_m", "alt": "alt_value",
                 "iso": "iso_value", "exposure": "exposure_value", "temp": "temp_value",
                 "heading": "heading_value", "heading_compass": "compass_heading_value",
                 "map_heading": "map_heading_value", "slope": "slope_value",
                 "current_position": "current_position", "elapsed_seconds": "elapsed_seconds",
                 "avg_speed_kmh": "avg_speed_kmh"}
        columns = {key: column(getattr(r, attr) for r in records) for key, attr in names.items()}
        for group, keys, attr in (("fit", static.fit_keys, "fit_vals"),
                                  ("dyn", static.dynamic_keys, "dynamic_vals"),
                                  ("lean", static.lean_keys, "lean_vals"),
                                  ("std", ("power", "atemp", "hr", "cad", "battery"), "std_vals")):
            for index, key in enumerate(keys):
                columns[f"{group}_{key}"] = column(getattr(r, attr)[index] for r in records)
        ind_keys = sorted({key for r in records for key in r.indicator_values})
        for key in ind_keys:
            columns[f"ind_{key}"] = column(r.indicator_values.get(key) for r in records)
        if source_ctx is not None:
            from src.indicators.prepared_metrics import prepare_metric_columns
            columns.update(prepare_metric_columns(source_ctx, records))
        base = records[0].target_dt
        columns["target_ts"] = column((r.target_dt - base).total_seconds() for r in records)
        tables = {"dates": [r.date_text for r in records], "times": [r.time_text for r in records], "ind_keys": ind_keys}
        out_static = RenderTelemetryStatic(**{f.name: getattr(static, f.name) for f in fields(RenderTelemetryStatic)})
        cache = RenderTelemetryCache(frames=self.frames, fps=self.fps, base_dt=base, tz_offset_hours=0,
                    columns=columns, string_tables=tables, static=out_static, build_ms=self.cache.build_ms,
                    memory_bytes=sum(v.nbytes for v in columns.values()))
        root = Path(self.prepare_snapshot()).parent / "columns"
        self.columnar_manifest = str(cache.save(root))
        return cache

    def columnar_cache(self):
        from src.render_telemetry_cache import RenderTelemetryCache
        cache = RenderTelemetryCache.load(self.columnar_manifest, mmap=True)
        if getattr(self, "frame_index_map", None):
            import numpy as np
            cache = FrameIndexView(cache, np.load(self.frame_index_map, mmap_mode="r"))
        return cache

    def __getstate__(self):
        if self._snapshot is None or not getattr(self, "columnar_manifest", None):
            raise HUDNotReady("NOT READY: przygotowany snapshot procesu potomnego nie istnieje")
        return {"snapshot": self._snapshot, "native_states_path": getattr(self, "native_states_path", None),
                "columnar_manifest": getattr(self, "columnar_manifest", None),
                "frame_index_map": getattr(self, "frame_index_map", None),
                "data_layout": getattr(self, "data_layout", {}),
                "prepared_data_layout": getattr(self, "prepared_data_layout", None)}

    def __setstate__(self, state):
        self.data_layout = state.get("data_layout", {})
        # Source bindings the columns were prepared with (src/hud_source_rebind.py).
        self.prepared_data_layout = state.get("prepared_data_layout")
        self.columnar_manifest = state.get("columnar_manifest")
        self.frame_index_map = state.get("frame_index_map")
        if not self.columnar_manifest:
            raise HUDNotReady("NOT READY: brak gotowych kolumn HUD")
        self.cache = self.columnar_cache()
        with Path(state["snapshot"]).open("rb") as source:
            self.fps, self.timeline = pickle.load(source)
        self.frames = self.cache.frames
        self._snapshot = state["snapshot"]
        self.native_states_path = state.get("native_states_path")


class FrameIndexView:
    """A retained export range references the original prepared columns."""
    def __init__(self, source, indices):
        self.source, self.indices = source, indices
        self.frames, self.fps, self.static = len(indices), source.fps, source.static
        self.built_frames = self.frames

    def __getattr__(self, name):
        return getattr(self.source, name)

    def lookup(self, index):
        return self.source.lookup(int(self.indices[index]))

    def get_scalar(self, channel, index):
        return self.source.get_scalar(channel, int(self.indices[index]))

    def get_vector(self, channel):
        values = self.source.get_vector(channel)
        return values[self.indices] if values is not None else None

    @property
    def records(self):
        from src.render_telemetry_cache import _FrameRecordSequence
        return _FrameRecordSequence(self)

    def record(self, index):
        return self.source.record(int(self.indices[index]))

    def worker_view(self):
        view = self.source.worker_view()
        view.frames = self.frames
        return view

    def stats(self):
        return dict(self.source.stats(), frames=self.frames, structure="prepared-frame-index-view")


def prepare_export_view(provider, cut_regions):
    if not cut_regions or provider.timeline is None:
        return provider
    import numpy as np
    timeline, sources = provider.timeline.subset_excluding(cut_regions, with_sources=True)
    original_counts = provider.timeline.output_frame_counts(provider.fps)
    counts = timeline.output_frame_counts(provider.fps)
    arrays = []
    for (source, local_start, _), count in zip(sources, counts):
        offset = sum(original_counts[:source])
        start = offset + round(local_start * provider.fps) - round(provider.timeline.clips[source].local_start_s * provider.fps)
        arrays.append(np.clip(np.arange(count, dtype=np.int64) + start, offset, offset + original_counts[source] - 1))
    indices = np.concatenate(arrays) if arrays else np.array([], dtype=np.int64)
    view = PreparedHUDFrameProvider(FrameIndexView(provider.columnar_cache(), indices), provider.fps, timeline)
    view.data_layout = getattr(provider, "data_layout", {})
    view.prepared_data_layout = getattr(provider, "prepared_data_layout", None)
    view.columnar_manifest = provider.columnar_manifest
    root = Path(view.prepare_snapshot()).parent
    path = root / "source_frame_indices.npy"
    np.save(path, indices)
    view.frame_index_map = str(path)
    # Which cuts this view was built for: an export with other cuts must rebuild it.
    view.export_cut_regions = tuple((float(a), float(b)) for a, b in cut_regions)
    # The view's native states are the source provider's states of the retained frames:
    # take them from the ready snapshot instead of preparing every HUD frame again.
    from src.prepared_native_hud import derive_cut_native_states, prepare_native_states
    if not derive_cut_native_states(provider, view, indices):
        prepare_native_states(view)
    return view
