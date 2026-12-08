"""Upload keyed, prepared metric channels without resolving source telemetry."""
import ctypes
import numpy as np
from src.indicators.contract import indicator_metric
from src.indicators.prepared_metrics import metric_channel_name


def upload_metric_values(dll, handle, layout, provider, indicators, frame=None):
    ver_fn = getattr(dll, "sc_h_nvenc_metric_values_version", None) or getattr(dll, "telem_nvenc_metric_values_version", None)
    if ver_fn is None:
        # Older vendor-isolated Pascal DLLs keep their existing ABI/behaviour.
        return
    set_samples_fn = getattr(dll, "sc_h_nvenc_set_chart_samples", None) or getattr(dll, "telem_nvenc_set_chart_samples", None)
    for desc in indicators:
        key = bytes(desc.key).split(b"\0", 1)[0].decode("utf-8")
        cfg = layout.get("indicators", {}).get(key, {})
        if key == "compass" and ver_fn() >= 2:
            if frame is not None:
                heading = provider.frame(frame).get("heading_compass")
                values = [np.nan if heading is None else heading]
            else:
                values = provider.cache.get_vector("heading_compass")
                if values is None:
                    values = [np.nan]
            values = np.ascontiguousarray(values, dtype=np.float32)
            if not set_samples_fn(handle, b"compass#heading",
                                  values.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), len(values)):
                raise RuntimeError("Could not upload prepared compass heading")
            continue
        metric = indicator_metric(key, cfg)
        if metric is None:
            continue
        channel = metric_channel_name(key, cfg)
        if frame is not None:
            data = provider.frame(frame)
            known = bool(channel and getattr(provider.cache, "has_channel", lambda name: False)(channel))
            if known:
                value = provider.cache.get_scalar(channel, frame)
            else:
                value = data.get("indicator_values", {}).get(key)
                known = key in data.get("indicator_values", {})
            if value is None and not known:
                value = (data.get("extra_indicators", {}).get(key) or (None,))[0]
            if value is None and not known:
                continue
            values = np.array([value if value is not None else np.nan], dtype=np.float32)
        else:
            get_vector = getattr(provider.cache, "get_vector", None)
            if get_vector is None:
                continue
            values = get_vector(channel) if channel else None
            if values is None:
                values = get_vector("ind_" + key)
            if values is None:
                values = get_vector("fit_" + key)
            if values is None:
                continue
            values = np.asarray(values, dtype=np.float32)
        if metric == "distance":
            values = values / 1000.0  # prepared values are metres; rulers display km
        values = np.ascontiguousarray(values, dtype=np.float32)
        if not set_samples_fn(handle, (key + "#value").encode("utf-8"),
                              values.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), len(values)):
            raise RuntimeError(f"Could not upload metric channel {key}")


def register_layout_fonts(dll, handle, layout):
    """Register resolved files in this pipeline's DirectWrite collection."""
    add = getattr(dll, "sc_h_nvenc_add_font", None) or getattr(dll, "telem_nvenc_add_font", None)
    if add is None:
        return
    from src.indicators.helpers import resolve_indicator_font_path
    from src.gui.layout_manager import resolve_font_path
    import os
    add.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    add.restype = ctypes.c_int
    default = resolve_font_path(layout.get("global", {}).get("font") or "Arial")
    files = {resolve_indicator_font_path(cfg.get("font"), default)
             for cfg in layout.get("indicators", {}).values() if isinstance(cfg, dict) and cfg.get("enabled", True)}
    for path in sorted(files):
        if path and os.path.isfile(path) and not add(handle, path):
            raise RuntimeError(f"DirectWrite could not register selected font: {path}")
