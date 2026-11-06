"""Keep covered widgets visible while a new telemetry dependency is prepared."""
DEPENDENCIES = ("source", "field", "axis", "lean_smoothing_s", "slope_source", "gps_source",
                "chart_time_scope", "chart_window_s", "map_orientation")


def covered_preview_layout(layout, prepared_layout):
    previous = prepared_layout.get("indicators", {})
    covered = {}
    for key, cfg in layout.get("indicators", {}).items():
        old = previous.get(key)
        if isinstance(cfg, dict) and isinstance(old, dict) and old.get("enabled", True):
            if all(cfg.get(name) == old.get(name) for name in DEPENDENCIES):
                covered[key] = cfg
    return dict(layout, indicators=covered)


def preview_layout_snapshot(layout):
    import json
    serialized = json.dumps(layout, sort_keys=True, default=str)
    return json.loads(serialized), serialized
