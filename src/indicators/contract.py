"""Source-independent widget semantics, preserving historical project keys."""
from src.telemetry_resolver import canonical_telemetry_field


def indicator_metric(key, cfg):
    field = str(cfg.get("field") or canonical_telemetry_field(key)).lower()
    if key.endswith("_gpx") and not cfg.get("field"):
        field = canonical_telemetry_field(key[:-4]).lower()
    return {
        "speed": "speed", "enhanced_speed": "speed", "ground_speed": "speed",
        "alt": "altitude", "altitude": "altitude", "enhanced_altitude": "altitude",
        "distance": "distance", "dist": "distance",
    }.get(field)


def metric_template(key, cfg):
    return {"speed": "speed_text", "altitude": "alt_text",
            "distance": "fit_distance_text"}.get(indicator_metric(key, cfg), key)
