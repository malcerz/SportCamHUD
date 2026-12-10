"""Mixin for indicator operations, layout setup, ranges, and data stream discovery.

"""



from __future__ import annotations



import math

import os

from datetime import datetime

from pathlib import Path

from typing import Any



from src.gui.indicator_schemas import BUILTIN_FIELDS

from src.gui.qt.models import (

    DataStream,

    canonical_defaults,

    compass_indicator_fields,

    get_schema_for_indicator,

    indicator_default_decimals,

)

from src.telemetry_extract import interpolate_value

from src.telemetry_resolver import distance_m_to_km
from src.gui.qt.i18n import tr





class IndicatorMixin:

    def _on_stream_clicked(self, stream_key: str) -> None:

        """Użytkownik kliknął przycisk strumienia danych."""

        self._selected_stream_key = stream_key



        # Invalidate chart and prepare caches so newly added indicators compute freshly

        self._chart_data_cache = None

        if hasattr(self, "_prepare_cache") and isinstance(self._prepare_cache, dict):

            self._prepare_cache.clear()



        # Upewnij się, że wskaźnik istnieje w layoucie

        if "indicators" not in self.layout:

            self.layout["indicators"] = {}



        set_changed = False

        if stream_key not in self.layout["indicators"]:

            # Copy-on-write: the preview thread may be iterating the old dict.

            self.layout["indicators"] = dict(self.layout["indicators"])

            self._create_indicator(stream_key)

            set_changed = True

        else:

            # Jeśli istnieje ale jest wyłączony (np. z presetu) – włącz go

            cfg = self.layout["indicators"][stream_key]

            if not cfg.get("enabled", True):

                cfg["enabled"] = True

                set_changed = True

                print(f"[STREAM] Enabled existing indicator: {stream_key}", flush=True)

        if set_changed:

            self._commit_indicator_set_change(f"add_{stream_key}")



        cfg = self.layout["indicators"][stream_key]



        # Migracja: time_display zawsze używa form="time_display"

        if stream_key == "time_display" and cfg.get("form") != "time_display":

            cfg["form"] = "time_display"



        form = cfg.get("form", "text")

        bar_style = cfg.get("bar_style", "ruler")

        schema = (

            compass_indicator_fields(cfg)

            if stream_key == "compass"

            else get_schema_for_indicator(

                stream_key,

                form, bar_style=bar_style,

                chart_time_scope=cfg.get("chart_time_scope", "activity"),

                cfg=cfg,

            )

        )



        props_payload = dict(cfg)
        if (stream_key == "lean_indicator" or cfg.get("form") == "lean") and getattr(self, "telemetry", None) is not None and hasattr(self.telemetry, "lean_axis_status"):
            _lean_ok, _lean_msg = self.telemetry.lean_axis_status(cfg)
            if not _lean_ok and _lean_msg:
                props_payload["_lean_status_msg"] = _lean_msg
        self.signals.sig_properties_ready.emit(stream_key, schema, props_payload)



        try:

            self._render_preview()

        except Exception as e:

            import traceback

            traceback.print_exc()

            self.signals.sig_error.emit(

                tr('Błąd renderowania podglądu: {0}', f'{e}')

            )



    def _on_preview_empty_clicked(self) -> None:

        """Kliknięcie pustego obszaru podglądu: odznacz wskaźnik.



        Panel właściwości pokazuje wtedy Synchronizację telemetrii (UI robi

        to samo w PropertyEditor). Przesunięcie nie jest zmieniane.

        """

        self._selected_stream_key = ""



    @staticmethod
    def _has_stream_samples(val: Any) -> bool:
        """Lazy-safe non-empty check without materializing LazySampleList."""
        if val is None:
            return False
        try:
            return len(val) > 0
        except Exception:
            return bool(val)

    def _best_source_for_key(self, key: str) -> str:
        """Resolve highest-priority available source (fit -> gpx -> gpmf) for indicator key."""
        tm = getattr(self, "telemetry", None)
        if tm is None:
            return "gpmf"
        has = self._has_stream_samples
        fit_data = getattr(tm, "fit_data", None) or {}
        k = str(key or "").strip()
        if k in ("speed_text", "speed_visual"):
            if has(fit_data.get("enhanced_speed")) or has(fit_data.get("speed")):
                return "fit"
            if has(getattr(tm, "gpx_speed_samples", None)):
                return "gpx"
            if has(getattr(tm, "speed_samples", None)):
                return "gpmf"
            return "gpmf"
        if k in ("dist_text", "dist_visual"):
            if has(fit_data.get("distance")) or has(fit_data.get("track")):
                return "fit"
            if has(getattr(tm, "gpx_track_samples", None)):
                return "gpx"
            if has(getattr(tm, "track_samples", None)):
                return "gpmf"
            return "gpmf"
        if k in ("alt_text", "alt_visual"):
            if has(fit_data.get("enhanced_altitude")) or has(fit_data.get("altitude")) or has(fit_data.get("alt")):
                return "fit"
            if has(getattr(tm, "gpx_alt_samples", None)):
                return "gpx"
            if has(getattr(tm, "alt_samples", None)):
                return "gpmf"
            return "gpmf"
        if k == "compass":
            fit_trk = getattr(tm, "fit_gps_track", None)
            gpx_trk = getattr(tm, "gpx_gps_track", None)
            gpmf_trk = getattr(tm, "gps_track", None)
            if has(fit_data.get("heading")) or (fit_trk is not None and len(fit_trk) >= 2):
                return "fit"
            if has(getattr(tm, "gpx_heading_samples", None)) or (gpx_trk is not None and len(gpx_trk) >= 2):
                return "gpx"
            if has(getattr(tm, "heading_samples", None)) or (gpmf_trk is not None and len(gpmf_trk) >= 2):
                return "gpmf"
            return "gpmf"
        if k == "slope_text":
            if has(fit_data.get("slope")):
                return "fit"
            if has(getattr(tm, "gpx_slope_samples", None)):
                return "gpx"
            if has(getattr(tm, "slope_samples", None)):
                return "gpmf"
            return "gpmf"
        return "gpmf"

    def _create_indicator(self, key: str) -> None:

        """Tworzy domyślny wskaźnik w layoucie."""

        defaults: dict[str, Any] = {

            "enabled": True, "label": key, "x": 50.0, "y": 50.0,

            "rotation": 0, "form": "text", "font_size": 2.5,

            "font": "",

            "size": 2.5, "thickness": 3, "min_val": 0, "max_val": 100,

            "ticks": 0, "show_value": True, "source": "gpmf",

            # Ticks (decoupled) - canonical defaults ze schematu dostarczą właściwe wymiary

            "major_tick_thickness": 4, "minor_tick_thickness": 2,

            # Text

            "text_offset_x": 0.0, "text_offset_y": 0.0,

            # Gauge

            "start_angle": 180, "sweep_angle": 180,

            "needle_length": 1.1, "needle_width": 4, "needle_color": "#DC3232",

            "marker_size": 6, "marker_color": "#FFFFFF",

            # Chart

            "chart_window_s": 60.0, "chart_color": "#00AAFF",

            "fill_color": "#00AAFF", "fill_alpha": 80,

            "grid_color": "#444444", "show_grid": True,

            "line_width": 2,

            # Segments

            "segments": 30, "segment_gap": 3, "segment_radius": 4,

            "inactive_alpha": 60, "inactive_color": "#333333",

            "direction": "horizontal", "grow_height": False,

            "show_min": True, "show_max": True, "show_label": True,

        }



        # Ustal źródło na podstawie klucza

        if key.startswith("fit_"):

            defaults["source"] = "fit"

            if key.endswith("_text"):

                field_name = key[4:-5]

                defaults["field"] = field_name

                catalog = getattr(getattr(self, "telemetry", None), "fit_data", {})

                cat_dict = getattr(catalog, "field_catalog", {}) if catalog else {}

                meta = cat_dict.get(field_name, {})

                if field_name in ("enhanced_speed", "speed"):

                    defaults["label"] = tr("Speed")

                elif field_name in ("enhanced_altitude", "altitude"):

                    defaults["label"] = tr("Altitude")

                else:

                    defaults["label"] = meta.get("display_name") or field_name.replace("_", " ").title()

                defaults["unit"] = meta.get("unit") or ""

                # Dystans FIT: skala i wartość są zawsze w km (compositor konwertuje

                # metry -> km przez /1000). Wymuś unit="km" zamiast natywnego "m",

                # aby uniknąć rozjazdu jednostek (metry traktowane jako km).

                if "dist" in field_name.lower():

                    defaults["unit"] = "km"

                if not defaults["unit"]:

                    unit_map = {

                        "heart_rate": "BPM", "cadence": "rpm", "power": "W",

                        "temperature": "°C", "altitude": "m", "curVpower": "W",

                        "solar": "%", "solar_pct": "%", "battery": "%", "battery_pct": "%",

                        "discharge": "%/h", "speed": "km/h", "enhanced_speed": "km/h",

                        "enhanced_altitude": "m", "distance": "km", "speed_3d": "km/h",

                    }

                    defaults["unit"] = unit_map.get(field_name, "")

        elif key in ("hr_text", "cad_text", "power_text", "atemp_text", "battery_text"):

            defaults["source"] = "gpx"



        # Ustal domyślną etykietę dla znanych kluczy

        _label_map = {
            "time_display": tr("Czas"),
            "dist_visual": tr("Dystans"),
            "dist_text": tr("Dystans"),
            "dist_text_gpx": tr("Dystans"),
            "alt_visual": tr("Wysokość"),
            "alt_text": tr("Wysokość"),
            "alt_text_gpx": tr("Wysokość"),
            "hr_text": tr("Tętno"),
            "cad_text": tr("Kadencja"),
            "power_text": tr("Moc"),
            "atemp_text": tr("Temp. otoczenia"),
            "battery_text": tr("Bateria"),
            "iso_text": "ISO",
            "exposure_text": tr("Czas naświetlania"),
            "temp_text": tr("Temperatura"),
            "track_map": tr("Mapa"),
        }

        if key in _label_map:

            defaults["label"] = _label_map[key]



        # Dystans (GPMF/GPX): wartość i skala BAR-a są zawsze w km (compositor

        # konwertuje /1000) — wymuś unit="km" dla spójnych etykiet zakresu.

        if key in ("dist_visual", "dist_text", "dist_text_gpx"):

            defaults["unit"] = "km"



        # Specjalne domyślne wartości dla time_display.

        # ETAP 15: bazujemy na sprawdzonym wizualnie baseline z v10

        # (font_size 1.8, per-line 1.2/1.9/1.5/1.5).

        if key == "time_display":

            defaults["show_date"] = True

            defaults["show_time"] = True

            defaults["show_elapsed"] = True

            defaults["show_avg_speed"] = True

            defaults["show_date_label"] = True

            defaults["date_label"] = tr("Data")

            defaults["show_time_label"] = True

            defaults["time_label"] = tr("Godzina")

            defaults["show_elapsed_label"] = True

            defaults["elapsed_label"] = tr("Czas")

            defaults["show_avg_speed_label"] = True

            defaults["avg_speed_label"] = tr("Średnia prędkość")

            defaults["font_size"] = 1.8

            defaults["date_font_size"] = 1.2

            defaults["time_font_size"] = 1.9

            defaults["elapsed_font_size"] = 1.5

            defaults["avg_speed_font_size"] = 1.5

            defaults["x"] = 2.0

            defaults["y"] = 3.0



        # Ustal domyślną formę na podstawie klucza (z rejestru indicators.py)

        from src.indicators import get_form_for_key

        from src.telemetry_resolver import is_integer_only_field

        _form, _form_overrides = get_form_for_key(key)

        defaults["form"] = _form

        defaults.update(_form_overrides)

        if is_integer_only_field(key, defaults):

            defaults.pop("decimals", None)

            defaults.pop("decimal_places", None)

        else:

            _decimal_default = indicator_default_decimals(key, defaults)

            if _decimal_default is not None:

                defaults["decimals"] = _decimal_default

        if defaults.get("form") == "text":

            defaults["size"] = defaults["font_size"]



        if key == "time_display":

            defaults["form"] = "time_display"

            defaults["size"] = 1.0

            defaults["icon"] = "clock"



        if key == "track_map":

            # Mapa – ma własne ustawienia

            defaults["form"] = "map"

            defaults["size"] = 18.0

            defaults["zoom"] = 15

            defaults["map_orientation"] = "track_up"

            defaults["marker_size"] = 7

            defaults["marker_color"] = "#FFFFFF"

            defaults["x"] = 82.0

            defaults["y"] = 20.0

            defaults["map_shape"] = "square"

            defaults["map_geometry_version"] = 2

            defaults["map_anchor"] = "topleft"



            # Zachowaj / użyj aktywnego źródła GPS projektu (FIT > GPX > GPMF)

            ctx = getattr(self, "map_context", None)

            tm = getattr(self, "telemetry", None)

            if tm is not None and hasattr(tm, "resolve_gps_track"):

                selected_track, selected_source = tm.resolve_gps_track("auto")

                defaults["source"] = getattr(selected_track, "source", selected_source)

            elif tm is not None and len(getattr(tm, "fit_gps_track", []) or []) >= 2:

                defaults["source"] = "fit"

            elif tm is not None and len(getattr(tm, "gpx_gps_track", []) or []) >= 2:

                defaults["source"] = "gpx"

            else:

                defaults["source"] = "gpmf"




            # Użyj aktywnego/przygotowanego stylu mapy z MapContext, jeśli dostępny

            if ctx is not None and getattr(ctx, "provider", None):

                defaults["map_style"] = ctx.provider

            else:

                defaults["map_style"] = "light_all"



            # W razie rozbieżności z MapContext natychmiast rozpocznij preload w tle

            if ctx is not None and getattr(ctx, "provider", None) != defaults["map_style"]:

                try:

                    if hasattr(self, "_map_preload_provider_switch"):

                        self._map_preload_provider_switch(defaults["map_style"])

                except Exception:

                    pass



            try:

                if hasattr(self, "_trigger_map_background_prefetch"):

                    self._trigger_map_background_prefetch(reason="add_track_map")

            except Exception:

                pass



        if key == "compass":

            defaults["label"] = tr("COMPASS")

            defaults["form"] = "gauge"

            defaults["gauge_style"] = "compass"

            defaults["field"] = "heading"

            defaults["source"] = self._best_source_for_key("compass")

            defaults["x"] = 70.65

            defaults["y"] = 20.0

            defaults["size"] = 7.8

            defaults["font_size"] = 1.2

            defaults["show_value"] = True

            defaults["unit"] = "°"

            defaults["opacity"] = 1.0

            defaults["compass_show_cardinals"] = True

            defaults["compass_show_heading"] = True

            defaults["compass_heading_format"] = "03d"

            defaults["compass_geometry_version"] = 2

            defaults["compass_subticks"] = 2

            defaults["compass_major_tick_degrees"] = 45

            defaults["compass_tick_color"] = "#DDE7F2"

            defaults["compass_cardinal_color"] = "#FFFFFF"

            defaults["compass_needle_color"] = "#FFD42A"

            defaults["compass_ring_color"] = "#B8C7D9"

            defaults["compass_heading_color"] = "#FFFFFF"



        if key == "slope_text":

            defaults["label"] = tr("SLOPE")

            defaults["field"] = "slope"

            defaults["form"] = "bar"

            # ETAP 11B: Slope NIE jest osobnym stylem — to wspólny Ruler

            # z orientacją pionową. Nowy wskaźnik zapisuje bar_style="ruler" +

            # orientation="vertical"; stary bar_style="slope" jest normalizowany

            # przy renderze (zachowuje wygląd legacy).

            defaults["bar_style"] = "ruler"

            defaults["orientation"] = "vertical"

            defaults["source"] = self._best_source_for_key("slope_text")

            defaults["x"] = 73.0

            defaults["y"] = 52.0

            defaults["size"] = 20.0

            defaults["font_size"] = 1.35

            defaults["unit"] = "%"

            defaults["min_val"] = -20.0

            defaults["max_val"] = 20.0

            defaults["major_tick_mode"] = "step"

            defaults["major_step"] = 5.0

            defaults["minor_ticks"] = 5

            defaults["show_tick_labels"] = True

            defaults["tick_label_signed"] = True

            defaults["show_range_labels"] = False  # etykiety ticków zamiast min/max

            defaults["show_value"] = True

            defaults["show_label"] = True

            defaults["show_units"] = True

            defaults["decimals"] = 1

            defaults["opacity"] = 1.0

            defaults["track_color"] = "#8D9AA7"

            defaults["tick_color"] = "#DDE7F2"

            defaults["zero_tick_color"] = "#FFFFFF"

            defaults["marker_color"] = "#FFD42A"

            defaults["marker_border_color"] = "#FFFFFF"

            defaults["marker_style"] = "line"



        if key == "lean_indicator":

            # Przechył / Lean — osobny wskaźnik animowany (NIE BAR).

            # ETAP 13: źródło IMU = fizyczny roll z complementary filter

            # (precompute deterministyczny); sensitivity działa NA kącie.

            # Domyślna oś: Roll (canonical Y).

            defaults["label"] = tr("PRZECHYŁ")

            defaults["field"] = "lean_roll_y"

            defaults["form"] = "lean"

            defaults["source"] = "gyro"

            defaults["axis"] = "y"

            defaults["calibration"] = 0.0

            defaults["zero_offset"] = 0.0

            defaults["invert_axis"] = False

            defaults["pivot_x"] = 0.5

            defaults["pivot_y"] = 1.0

            defaults["sensitivity"] = 1.0

            defaults["max_angle"] = 30.0

            defaults["graphic"] = "bike"

            defaults["show_value"] = True

            defaults["decimals"] = 0

            defaults["show_reference"] = True

            defaults["show_ticks"] = True

            defaults["unit"] = "°"

            defaults["track_color"] = "#FFFFFF"

            defaults["marker_color"] = "#FFFFFF"

            defaults["x"] = 50.0

            defaults["y"] = 50.0

            defaults["size"] = 14.0



        # Automatycznie ustaw min/max z danych telemetrycznych

        _min_v, _max_v = self._get_indicator_range(key)

        if _min_v is not None and _max_v is not None:

            defaults["min_val"] = _min_v

            defaults["max_val"] = _max_v



        # ── Wzorcowa konfiguracja wyglądu z def_layout.json ─────────

        from src.config_paths import default_layout_path

        import json



        base_dir = getattr(self, "base_dir", None)

        def_path = default_layout_path(base_dir)



        # Ustal wzorzec stylu niezależnie od źródła i identyfikatora pola telemetrycznego:

        # - Wskaźniki prędkości (GPMF, FIT, GPX) współdzielą wzorzec Gauge ("speed_text")

        # - Wskaźniki Solar (FIT solar, solar_pct) współdzielą wzorzec Ruler Bar ("fit_solar_text")

        template_key = key

        is_speed_indicator = key in ("speed_text", "speed_visual", "speed_text_gpx", "fit_speed_text", "fit_enhanced_speed_text")

        is_solar_indicator = key in ("fit_solar_text", "fit_solar_pct_text") or "solar" in key.lower()



        if is_speed_indicator:

            template_key = "speed_text"

        elif key in ("alt_text", "alt_visual", "alt_text_gpx", "fit_altitude_text", "fit_enhanced_altitude_text"):

            template_key = "alt_text"

        elif key in ("dist_text", "dist_visual", "dist_text_gpx", "fit_distance_text"):

            template_key = "fit_distance_text"

        elif is_solar_indicator:

            template_key = "fit_solar_text"



        template_cfg: dict[str, Any] = {}

        if def_path.is_file():

            try:

                raw_def = json.loads(def_path.read_text(encoding="utf-8"))

                if isinstance(raw_def, dict):

                    raw_inds = raw_def.get("indicators", {})

                    if isinstance(raw_inds, dict):

                        if template_key in raw_inds and isinstance(raw_inds[template_key], dict):

                            template_cfg = dict(raw_inds[template_key])

                        elif key in raw_inds and isinstance(raw_inds[key], dict):

                            template_cfg = dict(raw_inds[key])

            except Exception:

                template_cfg = {}



        if template_cfg:

            # Nie kopiuj pozycji x/y ze wzorca

            template_cfg.pop("x", None)

            template_cfg.pop("y", None)

            template_cfg["enabled"] = True



            # ODDZIELENIE STYLU OD DANYCH: Wzorzec definiuje wyłącznie wygląd (form, rozmiar,

            # kolory, czcionki, ticks, efekty). Źródło (source) i pole telemetryczne (field)

            # pozostają ściśle związane z dodanym strumieniem i NIE MOGĄ być podmieniane ze wzorca.

            template_cfg.pop("source", None)

            template_cfg.pop("field", None)

            template_cfg.pop("gps_source", None)



            # Localize shipped captions only when creating an indicator. Retain
            # custom captions from the user's template, as well as all style values.
            stock_caption = {
                "alt_text": "Wys", "exposure_text": "Exp", "temp_text": "GP",
                "track_map": "track_map", "lean_indicator": "PRZECHYŁ",
                "compass": "COMPASS", "time_display": "Czas",
                "fit_gopro_battery_text": "Bat", "fit_temperature_text": "T",
            }.get(template_key)
            template_caption = template_cfg.get("label")
            if stock_caption is not None and template_caption == stock_caption:
                template_cfg.pop("label")
            elif template_key.startswith("fit_") and template_caption in {
                "Battery Pct", "Cadence", "Power", "Discharge", "Distance",
                "Altitude (FIT)", "Speed (FIT)", "Fractional Cadence", "Garmin Battery",
                "Garmin Battery Voltage", "Garmin Temperature", "Heart Rate",
                "Passing Speed", "Passing Speedabs", "Radar Current", "Solar Pct",
            }:
                template_cfg["label"] = tr(template_caption)
            if template_key == "time_display":
                for field, caption in (
                    ("date_label", "Data"), ("time_label", "Godzina"),
                    ("elapsed_label", "Czas"), ("avg_speed_label", "Srednia predkosc"),
                ):
                    if template_cfg.get(field) == caption:
                        template_cfg.pop(field)
            defaults.update(template_cfg)



        # Gwarancja spójności kontraktu źródła danych i pól semantycznych:

        if key.startswith("fit_"):

            defaults["source"] = "fit"

            if key.endswith("_text"):

                defaults["field"] = key[4:-5]

        elif key.endswith("_gpx") or key in ("hr_text", "cad_text", "power_text", "atemp_text", "battery_text", "speed_text_gpx"):

            defaults["source"] = "gpx"

            if key == "speed_text_gpx":

                defaults["field"] = "speed"

        elif key == "lean_indicator":

            defaults["source"] = "gyro"

            defaults["field"] = "lean_roll_y"

        elif key in ("speed_text", "speed_visual"):

            defaults["source"] = self._best_source_for_key(key)

            defaults["field"] = "speed"

        elif key in ("dist_text", "dist_visual"):

            defaults["source"] = self._best_source_for_key(key)

        elif key in ("alt_text", "alt_visual"):

            defaults["source"] = self._best_source_for_key(key)



        if key == "track_map":

            defaults["gps_source"] = defaults["source"]

        if is_speed_indicator:

            defaults["label"] = tr("Speed")

            defaults["unit"] = "km/h"



        if is_solar_indicator:

            defaults["label"] = "Solar"

            defaults["unit"] = "%"

            defaults["form"] = "bar"

            defaults["bar_style"] = "ruler"

            defaults["major_tick_mode"] = "count"

            defaults["auto_scale"] = True

            defaults["size"] = 11.8

            defaults["marker_style"] = "circle"

            defaults["marker_color"] = "#ffe96e"

            defaults["label_offset_y"] = 50.0



        # ── Kompletny config: uzupełnij brakujące pola kanonicznymi

        # defaultami ze schematu (JEDNO źródło prawdy).

        # Dzięki temu model == Property Editor == Preview/Renderer od pierwszej

        # chwili, bez „przeskoku" przy pierwszej edycji właściwości.

        if key == "compass":

            _schema = compass_indicator_fields(defaults)

        else:

            _schema = get_schema_for_indicator(

                key,

                defaults.get("form", "text"),

                bar_style=defaults.get("bar_style", "ruler"),

                chart_time_scope=defaults.get("chart_time_scope", "activity"),

                cfg=defaults,

            )

        for _field_name, _field_default in canonical_defaults(_schema).items():

            if _field_name not in defaults:

                defaults[_field_name] = _field_default



        # Auto-placement: ensure newly created indicator does not overlap active widgets

        from src.gui.autoplacement import find_non_overlapping_position

        _cw = getattr(getattr(self, "src_img", None), "width", 3840) or 3840

        _ch = getattr(getattr(self, "src_img", None), "height", 2160) or 2160

        _font_path = getattr(self, "font_path", "C:/Windows/Fonts/arial.ttf") or "C:/Windows/Fonts/arial.ttf"

        _pos = find_non_overlapping_position(

            self.layout, key, defaults,

            canvas_w=_cw, canvas_h=_ch,

            margin=8, grid=8,

            default_font_path=str(_font_path),

        )

        defaults["x"] = _pos["x"]

        defaults["y"] = _pos["y"]



        self.layout["indicators"][key] = defaults



    def _get_indicator_range(self, key: str) -> tuple[float | None, float | None]:

        """Odczytaj min/max wartości z danych telemetrycznych dla wskaźnika.



        Zwraca (min_val, max_val) zaokrąglone do pełnych dziesiątek,

        lub (None, None) gdy brak danych.

        """

        if key == "slope_text":

            return -20.0, 20.0



        if key == "lean_indicator":

            # Skala wskaźnika przechyłu to clamp maksymalnego kąta (max_angle),

            # nie automatyczny zakres z danych — nie nadpisuj.

            return None, None



        if not getattr(self, "telemetry", None):

            return None, None



        samples: list[tuple] | None = None



        # FIT fields: fit_{field_name}_text

        if key.startswith("fit_") and key.endswith("_text"):

            field_name = key[4:-5]

            if self.telemetry.fit_data and field_name in self.telemetry.fit_data:

                samples = self.telemetry.fit_data[field_name]



        # GPX fields

        elif key in ("hr_text",):

            samples = self.telemetry.gpx_hr_samples

        elif key in ("cad_text",):

            samples = self.telemetry.gpx_cad_samples

        elif key in ("power_text",):

            samples = self.telemetry.gpx_power_samples

        elif key in ("atemp_text",):

            samples = self.telemetry.gpx_atemp_samples

        elif key == "speed_text_gpx":

            samples = self.telemetry.gpx_speed_samples



        elif key in ("battery_text",):

            samples = getattr(self.telemetry, "gpx_battery_samples", None)

        # GPS/GPMF/GPX priority fields

        elif key in ("speed_text", "speed_visual"):

            src = self._best_source_for_key(key)

            samples = self.telemetry.gpx_speed_samples if src == "gpx" else self.telemetry.speed_samples

        elif key in ("dist_text", "dist_visual"):

            src = self._best_source_for_key(key)

            if src == "fit" and getattr(self.telemetry, "fit_data", None):

                samples = self.telemetry.fit_data.get("distance") or self.telemetry.fit_data.get("track")

            elif src == "gpx":

                samples = self.telemetry.gpx_track_samples

            else:

                samples = self.telemetry.track_samples

        elif key in ("alt_text", "alt_visual"):

            src = self._best_source_for_key(key)

            samples = self.telemetry.gpx_alt_samples if src == "gpx" else self.telemetry.alt_samples

        elif key in ("iso_text",):

            samples = self.telemetry.iso_samples

        elif key in ("exposure_text",):

            samples = self.telemetry.exposure_samples

        elif key in ("temp_text",):

            samples = self.telemetry.temperature_samples

        elif key in {

            "accel_x_text", "accel_y_text", "accel_z_text", "accel_magnitude_text",

            "gyro_x_text", "gyro_y_text", "gyro_z_text", "gyro_magnitude_text",

        }:

            samples = getattr(self.telemetry, key[:-5] + "_samples", [])



        if not samples:

            return None, None



        vals = [v for _, v in samples if v is not None]

        if len(vals) < 2:

            return None, None



        is_distance = key in ("dist_text", "dist_visual", "fit_distance_text") or "distance" in key or "dist_" in key

        if is_distance:

            vals = [distance_m_to_km(v) for v in vals]

            raw_min = min(vals)

            raw_max = max(vals)

            min_val = 0.0

            max_val = math.ceil(raw_max)

            if max_val <= min_val:

                max_val = min_val + 5.0

            return min_val, max_val



        raw_min = min(vals)

        raw_max = max(vals)



        is_temperature = key in ("temp_text", "atemp_text") or "temperature" in key or "atemp" in key



        # Temperature: min = 0 unless negative

        if is_temperature:

            if raw_min >= 0:

                min_val = 0.1

            else:

                min_val = math.floor(raw_min / 10.0) * 10.0

        else:

            min_val = math.floor(raw_min / 10.0) * 10.0



        max_val = math.ceil(raw_max / 10.0) * 10.0



        # Zabezpieczenie: max > min

        if max_val <= min_val:

            max_val = min_val + 10.0



        return min_val, max_val



    def _on_indicator_moved(self, key: str, x_norm: float, y_norm: float) -> None:

        """Przeciągnięto wskaźnik myszką — aktualizuj pozycję w layoucie (skala 0-100)."""

        if key not in self.layout.get("indicators", {}):

            return

        cfg = self.layout["indicators"][key]

        cfg["x"] = round(x_norm, 2)

        cfg["y"] = round(y_norm, 2)

        if cfg.get("form") in ("map", "static_map"):

            cfg["map_geometry_version"] = 2

            cfg["map_anchor"] = "topleft"



        form = cfg.get("form", "text")

        bar_style = cfg.get("bar_style", "ruler")

        schema = get_schema_for_indicator(

            key,

            form, bar_style=bar_style,

            chart_time_scope=cfg.get("chart_time_scope", "activity"),

            cfg=cfg,

        )

        self.signals.sig_properties_ready.emit(key, schema, dict(cfg))



        self._render_preview()



    def _commit_indicator_set_change(self, reason: str) -> None:

        """Wskaźnik dodany/włączony/usunięty: zsynchronizuj model HUD z układem.



        Usunięcie wskaźnika lub dodanie wskaźnika korzystającego z już przygotowanego

        kanału telemetrii nie wymaga unieważnienia przygotowanej telemetrii.

        Jedynie zasoby graficzne są odświeżane.

        """

        if self.layout_mgr:

            self.layout_mgr.layout = self.layout



        from src.ffmpeg.intel_native_exporter import is_hud_provider_reusable, intel_hud_data_layout

        current_data_layout = intel_hud_data_layout(dict(self.layout,

            cut_regions=list(getattr(self, "_cut_regions", []) or [])))

        provider = getattr(self, "_prepared_hud_provider", None)



        telemetry_needs_rebuild = True

        if provider is not None and is_hud_provider_reusable(provider, current_data_layout):

            telemetry_needs_rebuild = False

            provider.data_layout = current_data_layout

            print(f"[HUD DATA] DATA_REUSED: {reason} — zachowano przygotowany provider HUD", flush=True)



        if hasattr(self, "_clear_caches"):

            if telemetry_needs_rebuild:

                print(f"[HUD DATA] DATA_REBUILD: {reason} — zmiana zbioru wskaźników wymaga przebudowy danych", flush=True)

                self._clear_caches(clear_telemetry=True)

            else:

                self._clear_caches(clear_telemetry=False)



        if hasattr(self, "_trigger_map_background_prefetch"):

            try:

                self._trigger_map_background_prefetch(reason=reason)

            except Exception:

                pass

        self._layout_dirty = True

        self._save_session_layout()



    def _on_delete_indicator(self, stream_key: str) -> None:

        """Usuwa wyłącznie wskazany wskaźnik z układu."""

        removed = bool(

            stream_key

            and stream_key in self.layout.get("indicators", {})

        )

        if removed:

            # Copy-on-write: the preview thread may be iterating the old dict.

            self.layout["indicators"] = {

                k: v for k, v in self.layout["indicators"].items() if k != stream_key

            }

            self._commit_indicator_set_change(f"delete_{stream_key}")

        self._selected_stream_key = ""

        self.signals.sig_properties_ready.emit("", [], {})

        self._render_preview()



    def _on_reset_layout(self) -> None:

        """Resetuje układ do stanu całkowicie pustego HUD (INDICATOR_COUNT = 0).



        Usuwa wszystkie wskaźniki i teksty użytkownika bez przywracania domyślnego

        presetu czy def_layout.json. Czyści zaznaczenie, edytor właściwości, bounding

        boxy, cache'e i natychmiast odświeża podgląd.

        """

        old_count = len(self.layout.get("indicators", {})) if isinstance(getattr(self, "layout", None), dict) else 0



        source_image = getattr(self, "src_img", None)

        width, height = source_image.size if source_image is not None else (1280, 720)

        current_w = (self.layout.get("width") if isinstance(getattr(self, "layout", None), dict) else None) or width

        current_h = (self.layout.get("height") if isinstance(getattr(self, "layout", None), dict) else None) or height



        # 1. Pusty HUD — zero wskaźników (zachowaj parametry synchronizacji projektu)

        old_sync_offset = self.layout.get("telemetry_sync_offset_s", 0.0) if isinstance(getattr(self, "layout", None), dict) else 0.0

        old_sync_method = self.layout.get("telemetry_sync_method", "none") if isinstance(getattr(self, "layout", None), dict) else "none"

        self.layout = {

            "width": int(current_w),

            "height": int(current_h),

            "indicators": {},

            "custom_texts": [],

            "telemetry_sync_offset_s": old_sync_offset,

            "telemetry_sync_method": old_sync_method,

        }

        if hasattr(self, "_apply_global_chart_preferences"):

            self._apply_global_chart_preferences()

        if getattr(self, "layout_mgr", None) is not None:

            self.layout_mgr.layout = self.layout



        # 2. Wyczyszczenie stanu zaznaczenia i edytora

        self._selected_stream_key = ""

        if hasattr(self, "signals") and self.signals:

            if hasattr(self.signals, "sig_properties_ready"):

                self.signals.sig_properties_ready.emit("", [], {})

            if hasattr(self.signals, "sig_bboxes_ready"):

                self.signals.sig_bboxes_ready.emit({}, int(current_w), int(current_h))



        if hasattr(self, "indicator_bboxes") and isinstance(self.indicator_bboxes, dict):

            self.indicator_bboxes.clear()



        vp = getattr(self, "video_preview_widget", None)

        if vp is not None and hasattr(vp, "clear_editor_state"):

            try:

                vp.clear_editor_state()

            except Exception:

                pass



        # 3. Unieważnienie zasobów graficznych layoutu (Group C).

        # Istniejący provider telemetrii (Group A/B) zostaje zachowany,

        # jego data_layout jest aktualizowany do pustego zbioru wskaźników.

        provider = getattr(self, "_prepared_hud_provider", None)

        if provider is not None:

            from src.ffmpeg.intel_native_exporter import intel_hud_data_layout

            provider.data_layout = intel_hud_data_layout(dict(self.layout,

                cut_regions=list(getattr(self, "_cut_regions", []) or [])))

        if hasattr(self, "_clear_caches"):

            self._clear_caches(clear_telemetry=False)

        if hasattr(self, "_trigger_map_background_prefetch"):

            try:

                self._trigger_map_background_prefetch(reason="reset_layout")

            except Exception:

                pass

        self._chart_data_cache = None

        if hasattr(self, "_prepare_cache") and isinstance(self._prepare_cache, dict):

            self._prepare_cache.clear()

        if hasattr(self, "_invalidate_layout_visual_state"):

            try:

                self._invalidate_layout_visual_state()

            except Exception:

                pass

        try:

            from src.indicators.compositor import clear_reusable_canvases

            clear_reusable_canvases()

        except Exception:

            pass

        try:

            from src.indicators.helpers import clear_map_mask_caches

            clear_map_mask_caches()

        except Exception:

            pass



        # 4. Oznaczenie jako zmodyfikowany (dirty) i zapis stanu w sesji AppData

        self._layout_dirty = True

        if hasattr(self, "_save_session_layout"):

            try:

                self._save_session_layout()

            except Exception:

                pass



        from src.sc_h_env import sc_h_env; _hud_dbg = sc_h_env("HUD_LIFECYCLE_DEBUG", "0") == "1"
        if _hud_dbg:

            print(

                f"[HUD Lifecycle] reset old={old_count} new=0 (EMPTY HUD)",

                flush=True,

            )



        # 5. Natychmiastowe odświeżenie podglądu (video only)

        if hasattr(self, "_render_preview"):

            self._render_preview()

        return



    def _discover_data_streams(self) -> list[DataStream]:

        """Analizuje dane telemetryczne i zwraca listę dostępnych strumieni.

        Dzieli wskaźniki na dwie grupy:
        - camera ("Dane kamery"): parametry kamery niezwiązane z GPS
        - activity ("Dane aktywności"): mapa, dane GPS (FIT -> GPX -> GPS kamery) i czujniki sportowe

        Bez duplikacji przycisków dla metryk dostępnych z wielu źródeł.
        """

        streams: list[DataStream] = []

        tm = self.telemetry

        has = self._has_stream_samples

        fit_data = getattr(tm, "fit_data", None) or {}

        def _clean_name(name: str) -> str:
            s = str(name or "").strip()
            for suffix in (" (FIT)", "(FIT)", " (GPMF)", "(GPMF)", " (GPX)", "(GPX)"):
                s = s.replace(suffix, "")
            return s.strip()

        def _value_range_without_materializing(samples):
            """Return min/max directly from LazySampleList backing data when present."""
            arr = getattr(samples, "_arr", None)
            if arr is not None and getattr(arr, "ndim", 0) == 2 and arr.shape[1] >= 2:
                try:
                    import numpy as np
                    values = arr[:, 1]
                    finite = values[np.isfinite(values)]
                    if len(finite):
                        return float(np.min(finite)), float(np.max(finite))
                except Exception:
                    pass
            values = [value for _, value in samples if value is not None]
            return (min(values), max(values)) if values else (None, None)

        # Ustal źródło kamery (GoPro GPMF / DJI / Insta360)
        make = str(getattr(tm, "camera_make", "") or "").strip().lower()
        if "insta360" in make:
            camera_source = "insta360"
        elif "dji" in make:
            camera_source = "dji"
        elif any(has(getattr(tm, attr, None)) for attr in (
            "records", "iso_samples", "exposure_samples", "temperature_samples",
            "speed_samples", "track_samples", "alt_samples", "gps_track",
            "gyroscope_samples", "accelerometer_samples", "quaternion_samples",
        )):
            camera_source = "gpmf"
        else:
            camera_source = "camera"

        # ══════════════════════════════════════════════════════════════════════
        # GÓRNA GRUPA: DANE KAMERY (bez danych GPS)
        # ══════════════════════════════════════════════════════════════════════

        # 1. Czas kamery (zawsze dostępny)
        streams.append(DataStream(
            key="time_display", display_name="Czas", source=camera_source,
            category="other", unit="", suggested_form="text",
            sample_count=0, value_range=(0, 0), group="camera",
        ))

        # 2. ISO
        iso_s = getattr(tm, "iso_samples", None)
        if has(iso_s):
            vmin, vmax = _value_range_without_materializing(iso_s)
            if vmin is not None and vmax is not None:
                streams.append(DataStream(
                    key="iso_text", display_name="ISO", source=camera_source,
                    category="camera", unit="ISO", suggested_form="text",
                    sample_count=len(iso_s), value_range=(vmin, vmax), group="camera",
                ))

        # 3. Czas naświetlania
        exp_s = getattr(tm, "exposure_samples", None)
        if has(exp_s):
            vmin, vmax = _value_range_without_materializing(exp_s)
            if vmin is not None and vmax is not None:
                streams.append(DataStream(
                    key="exposure_text", display_name="Czas naświetlania",
                    source=camera_source, category="camera", unit="s",
                    suggested_form="text", sample_count=len(exp_s),
                    value_range=(vmin, vmax), group="camera",
                ))

        # 4. Temperatura kamery
        temp_s = getattr(tm, "temperature_samples", None)
        if has(temp_s):
            vmin, vmax = _value_range_without_materializing(temp_s)
            if vmin is not None and vmax is not None:
                streams.append(DataStream(
                    key="temp_text", display_name="Temperatura kamery",
                    source=camera_source, category="camera", unit="°C",
                    suggested_form="text", sample_count=len(temp_s),
                    value_range=(vmin, vmax), group="camera",
                ))

        # 5. Bateria kamery (np. GoPro Battery z ConnectIQ w FIT)
        from src.indicators import get_form_for_key
        for cam_bat_field in ("gopro_battery", "camera_battery"):
            bat_samples = fit_data.get(cam_bat_field)
            if has(bat_samples):
                bat_key = f"fit_{cam_bat_field}_text"
                bat_form, _ = get_form_for_key(bat_key)
                streams.append(DataStream(
                    key=bat_key, display_name="Bateria kamery",
                    source="fit", category="camera", unit="%",
                    suggested_form=bat_form, sample_count=len(bat_samples),
                    value_range=(0.0, 100.0), group="camera",
                ))

        # 6. Przechył Lean (IMU: GoPro / DJI / Insta360)
        has_imu = bool(
            (callable(getattr(tm, "has_imu_arrays", None)) and tm.has_imu_arrays())
            or has(getattr(tm, "gyroscope_samples", None))
            or has(getattr(tm, "accelerometer_samples", None))
            or has(getattr(tm, "quaternion_samples", None))
        )
        if has_imu:
            imu_count = 0
            for attr in ("gyroscope_samples", "quaternion_samples", "accelerometer_samples"):
                seq = getattr(tm, attr, None)
                if has(seq):
                    imu_count = len(seq)
                    break
            streams.append(DataStream(
                key="lean_indicator", display_name="Przechył (Lean)",
                source=camera_source, category="sensor", unit="°",
                suggested_form="lean", sample_count=imu_count,
                value_range=(-90.0, 90.0), group="camera",
            ))

        # 7. Akcelerometr i Żyroskop X/Y/Z/Magnitude
        imu_streams = (
            ("accel_x", "Accelerometer X", "m/s"),
            ("accel_y", "Accelerometer Y", "m/s"),
            ("accel_z", "Accelerometer Z", "m/s"),
            ("accel_magnitude", "Accelerometer Magnitude", "m/s"),
            ("gyro_x", "Gyroscope X", "rad/s"),
            ("gyro_y", "Gyroscope Y", "rad/s"),
            ("gyro_z", "Gyroscope Z", "rad/s"),
            ("gyro_magnitude", "Gyroscope Magnitude", "rad/s"),
        )
        for field_name, display_name, unit in imu_streams:
            samples = getattr(tm, f"{field_name}_samples", None)
            if has(samples):
                value_min, value_max = _value_range_without_materializing(samples)
                if value_min is None or value_max is None:
                    continue
                streams.append(DataStream(
                    key=f"{field_name}_text", display_name=display_name,
                    source=camera_source, category="sensor", unit=unit,
                    suggested_form="chart", sample_count=len(samples),
                    value_range=(value_min, value_max), group="camera",
                ))

        # ══════════════════════════════════════════════════════════════════════
        # DOLNA GRUPA: DANE AKTYWNOŚCI (GPS: FIT -> GPX -> GPS kamery + czujniki)
        # ══════════════════════════════════════════════════════════════════════

        # 1. Mapa (pierwsza w Danych aktywności)
        fit_gps_track = getattr(tm, "fit_gps_track", None)
        gpx_gps_track = getattr(tm, "gpx_gps_track", None)
        gpmf_gps_track = getattr(tm, "gps_track", None)
        has_gps = bool(
            (fit_gps_track is not None and len(fit_gps_track) >= 2)
            or (gpx_gps_track is not None and len(gpx_gps_track) >= 2)
            or (gpmf_gps_track is not None and len(gpmf_gps_track) >= 2)
            or has(getattr(tm, "track_samples", None))
        )
        if has_gps:
            resolved_track, resolved_src = tm.resolve_gps_track("auto") if hasattr(tm, "resolve_gps_track") else ([], "auto")
            if resolved_src not in ("none", "auto"):
                src_name = resolved_src
            elif fit_gps_track is not None and len(fit_gps_track) >= 2:
                src_name = "fit"
            elif gpx_gps_track is not None and len(gpx_gps_track) >= 2:
                src_name = "gpx"
            else:
                src_name = "gpmf"
            streams.append(DataStream(
                key="track_map", display_name="Mapa", source=src_name,
                category="gps", unit="", suggested_form="map",
                sample_count=len(resolved_track) if resolved_track else max(
                    len(getattr(tm, "track_samples", None) or []),
                    len(fit_gps_track or []),
                    len(gpx_gps_track or []),
                    len(gpmf_gps_track or []),
                ),
                value_range=(0, 0), group="activity",
            ))

        # 2. Prędkość (FIT -> GPX -> GPMF, jeden przycisk)
        spd_key, spd_src, spd_samples = None, None, None
        if has(fit_data.get("enhanced_speed")):
            spd_key, spd_src, spd_samples = "fit_enhanced_speed_text", "fit", fit_data["enhanced_speed"]
        elif has(fit_data.get("speed")):
            spd_key, spd_src, spd_samples = "fit_speed_text", "fit", fit_data["speed"]
        elif has(getattr(tm, "gpx_speed_samples", None)):
            spd_key, spd_src, spd_samples = "speed_text", "gpx", tm.gpx_speed_samples
        elif has(getattr(tm, "speed_samples", None)):
            spd_key, spd_src, spd_samples = "speed_text", "gpmf", tm.speed_samples
        if spd_key and spd_samples is not None:
            vmin, vmax = _value_range_without_materializing(spd_samples)
            streams.append(DataStream(
                key=spd_key, display_name="Prędkość", source=spd_src,
                category="gps", unit="km/h", suggested_form="gauge",
                sample_count=len(spd_samples),
                value_range=(vmin if vmin is not None else 0.0, vmax if vmax is not None else 100.0),
                group="activity",
            ))

        # 3. Dystans (FIT -> GPX -> GPMF, jeden przycisk)
        dist_key, dist_src, dist_samples = None, None, None
        if has(fit_data.get("distance")):
            dist_key, dist_src, dist_samples = "fit_distance_text", "fit", fit_data["distance"]
        elif has(fit_data.get("track")):
            dist_key, dist_src, dist_samples = "dist_text", "fit", fit_data["track"]
        elif has(getattr(tm, "gpx_track_samples", None)):
            dist_key, dist_src, dist_samples = "dist_text", "gpx", tm.gpx_track_samples
        elif has(getattr(tm, "track_samples", None)):
            dist_key, dist_src, dist_samples = "dist_text", "gpmf", tm.track_samples
        if dist_key and dist_samples is not None:
            _, vmax = _value_range_without_materializing(dist_samples)
            streams.append(DataStream(
                key=dist_key, display_name="Dystans", source=dist_src,
                category="gps", unit="km", suggested_form="text",
                sample_count=len(dist_samples),
                value_range=(0, vmax if vmax is not None else 0.0),
                group="activity",
            ))

        # 4. Wysokość (FIT -> GPX -> GPMF, jeden przycisk)
        alt_key, alt_src, alt_samples = None, None, None
        for af in ("enhanced_altitude", "altitude", "alt"):
            if has(fit_data.get(af)):
                alt_key, alt_src, alt_samples = f"fit_{af}_text", "fit", fit_data[af]
                break
        if alt_key is None and has(getattr(tm, "gpx_alt_samples", None)):
            alt_key, alt_src, alt_samples = "alt_text", "gpx", tm.gpx_alt_samples
        elif alt_key is None and has(getattr(tm, "alt_samples", None)):
            alt_key, alt_src, alt_samples = "alt_text", "gpmf", tm.alt_samples
        if alt_key and alt_samples is not None:
            vmin, vmax = _value_range_without_materializing(alt_samples)
            streams.append(DataStream(
                key=alt_key, display_name="Wysokość", source=alt_src,
                category="gps", unit="m", suggested_form="bar",
                sample_count=len(alt_samples),
                value_range=(vmin if vmin is not None else 0.0, vmax if vmax is not None else 100.0),
                group="activity",
            ))

        # 5. Kompas / kierunek GPS (FIT -> GPX -> GPMF)
        heading_source = None
        heading_count = 0
        if has(fit_data.get("heading")):
            heading_source, heading_count = "fit", len(fit_data["heading"])
        elif fit_gps_track is not None and len(fit_gps_track) >= 2:
            heading_source, heading_count = "fit", len(fit_gps_track)
        elif has(getattr(tm, "gpx_heading_samples", None)):
            heading_source, heading_count = "gpx", len(tm.gpx_heading_samples)
        elif gpx_gps_track is not None and len(gpx_gps_track) >= 2:
            heading_source, heading_count = "gpx", len(gpx_gps_track)
        elif has(getattr(tm, "heading_samples", None)):
            heading_source, heading_count = "gpmf", len(tm.heading_samples)
        elif gpmf_gps_track is not None and len(gpmf_gps_track) >= 2:
            heading_source, heading_count = "gpmf", len(gpmf_gps_track)
        if heading_source is not None:
            streams.append(DataStream(
                key="compass", display_name="Compass / GPS course",
                source=heading_source, category="gps", unit="°",
                suggested_form="gauge", sample_count=heading_count,
                value_range=(0.0, 360.0), group="activity",
            ))

        # 6. Nachylenie trasy (FIT -> GPX -> GPMF)
        slope_source = None
        slope_samples = None
        if has(fit_data.get("slope")):
            slope_source, slope_samples = "fit", fit_data["slope"]
        elif has(getattr(tm, "gpx_slope_samples", None)):
            slope_source, slope_samples = "gpx", tm.gpx_slope_samples
        elif has(getattr(tm, "slope_samples", None)):
            slope_source, slope_samples = "gpmf", tm.slope_samples
        if slope_source is not None and slope_samples is not None:
            smin, smax = _value_range_without_materializing(slope_samples)
            if smin is not None and smax is not None:
                streams.append(DataStream(
                    key="slope_text", display_name="Nachylenie trasy (Grade)",
                    source=slope_source, category="gps", unit="%",
                    suggested_form="bar", sample_count=len(slope_samples),
                    value_range=(smin, smax), group="activity",
                ))

        # 7. Pozostałe pola FIT (czujniki sportowe, Speed 3D, Track 3D, Garmin Battery, Solar, itd.)
        _skip_fit = {
            "track", "lat", "lon", "timestamp", "heading", "slope",
            "speed", "enhanced_speed", "distance",
            "alt", "altitude", "enhanced_altitude",
            "gopro_battery", "camera_battery",
        }
        has_fit_hr = False
        has_fit_cad = False
        has_fit_power = False
        has_fit_temp = False
        has_fit_battery = False

        catalog = getattr(fit_data, "field_catalog", {}) or {}
        for field_name in sorted(fit_data.keys()):
            if field_name in _skip_fit:
                continue
            samples = fit_data[field_name]
            if not has(samples):
                continue

            fl = field_name.lower()
            if fl in ("hr", "heart_rate"):
                has_fit_hr = True
            elif fl in ("cad", "cadence"):
                has_fit_cad = True
            elif fl in ("power", "curvpower"):
                has_fit_power = True
            elif fl in ("temperature", "atemp", "garmin_temperature", "device_temperature"):
                has_fit_temp = True
            elif "battery" in fl and "voltage" not in fl:
                has_fit_battery = True

            meta = catalog.get(field_name, {})
            raw_display = meta.get("display_name") or field_name.replace("_", " ").title()
            display_name = _clean_name(raw_display)
            unit = meta.get("unit", "")
            if not unit:
                unit_map = {
                    "heart_rate": "BPM", "cadence": "rpm", "power": "W",
                    "temperature": "°C", "altitude": "m", "curVpower": "W",
                    "solar": "%", "solar_pct": "%", "battery": "%", "battery_pct": "%",
                    "discharge": "%/h", "speed": "km/h", "enhanced_speed": "km/h",
                    "speed_3d": "km/h", "enhanced_altitude": "m",
                }
                unit = unit_map.get(field_name, "")

            key = f"fit_{field_name}_text"
            form, _ = get_form_for_key(key)
            val_min, val_max = _value_range_without_materializing(samples)
            if val_min is None or val_max is None:
                val_min, val_max = 0.0, 100.0

            category = "gps" if field_name in ("speed_3d", "track_3d") else "sensor"
            streams.append(DataStream(
                key=key, display_name=display_name, source="fit",
                category=category, unit=unit, suggested_form=form,
                sample_count=len(samples),
                value_range=(val_min, val_max), group="activity",
            ))

        # 8. Czujniki GPX (tylko gdy brak odpowiednika w FIT)
        gpx_hr = getattr(tm, "gpx_hr_samples", None)
        if has(gpx_hr) and not has_fit_hr:
            vmin, vmax = _value_range_without_materializing(gpx_hr)
            if vmin is not None and vmax is not None:
                streams.append(DataStream(
                    key="hr_text", display_name="Tętno", source="gpx",
                    category="sensor", unit="BPM", suggested_form="text",
                    sample_count=len(gpx_hr), value_range=(vmin, vmax), group="activity",
                ))

        gpx_cad = getattr(tm, "gpx_cad_samples", None)
        if has(gpx_cad) and not has_fit_cad:
            vmin, vmax = _value_range_without_materializing(gpx_cad)
            if vmin is not None and vmax is not None:
                streams.append(DataStream(
                    key="cad_text", display_name="Kadencja", source="gpx",
                    category="sensor", unit="rpm", suggested_form="text",
                    sample_count=len(gpx_cad), value_range=(vmin, vmax), group="activity",
                ))

        gpx_power = getattr(tm, "gpx_power_samples", None)
        if has(gpx_power) and not has_fit_power:
            vmin, vmax = _value_range_without_materializing(gpx_power)
            if vmin is not None and vmax is not None:
                streams.append(DataStream(
                    key="power_text", display_name="Moc", source="gpx",
                    category="sensor", unit="W", suggested_form="bar",
                    sample_count=len(gpx_power), value_range=(vmin, vmax), group="activity",
                ))

        gpx_atemp = getattr(tm, "gpx_atemp_samples", None)
        if has(gpx_atemp) and not has_fit_temp:
            vmin, vmax = _value_range_without_materializing(gpx_atemp)
            if vmin is not None and vmax is not None:
                streams.append(DataStream(
                    key="atemp_text", display_name="Temp. otoczenia", source="gpx",
                    category="sensor", unit="°C", suggested_form="text",
                    sample_count=len(gpx_atemp), value_range=(vmin, vmax), group="activity",
                ))

        gpx_battery = getattr(tm, "gpx_battery_samples", None)
        if has(gpx_battery) and not has_fit_battery:
            vmin, vmax = _value_range_without_materializing(gpx_battery)
            if vmin is not None and vmax is not None:
                streams.append(DataStream(
                    key="battery_text", display_name="Bateria", source="gpx",
                    category="sensor", unit="%", suggested_form="bar",
                    sample_count=len(gpx_battery), value_range=(vmin, vmax), group="activity",
                ))

        return streams

    @staticmethod

    def _window_average(

        samples: list, target_dt: datetime, window: int,

    ) -> float:

        """Średnia `window` próbek wokół target_dt."""

        if not samples or window < 2:

            return interpolate_value(samples, target_dt) if samples else 0.0

        # Normalise timezone (samples may be naive, target_dt may be aware)

        ref_dt = target_dt

        if ref_dt.tzinfo is not None:

            ref_dt = ref_dt.replace(tzinfo=None)

        idx = 0

        for i, (dt, _) in enumerate(samples):

            cmp_dt = dt.replace(tzinfo=None) if dt.tzinfo is not None else dt

            if cmp_dt >= ref_dt:

                idx = i

                break

        else:

            idx = len(samples) - 1

        half = window // 2

        start = max(0, idx - half)

        end = min(len(samples), start + window)

        start = max(0, end - window)

        nearby = [v for _, v in samples[start:end]]

        if not nearby:

            return interpolate_value(samples, target_dt)

        return sum(nearby) / len(nearby)



    def _resolve_smoothed_value(

        self, ind_key: str, ind_cfg: dict, target_dt: datetime, window: int,

    ) -> float | None:

        """Zwraca wartość wygładzoną per-wskaźnik, lub None gdy nie dotyczy."""

        source = ind_cfg.get("source", "gpmf")

        if "speed" in ind_key:

            spd_s, _, _ = self.telemetry.get_samples_for_source(source)

            return self._window_average(spd_s, target_dt, window)

        if "dist" in ind_key:

            _, trk_s, _ = self.telemetry.get_samples_for_source(source)

            return self._window_average(trk_s, target_dt, window)

        if "alt" in ind_key:

            _, _, alt_s = self.telemetry.get_samples_for_source(source)

            return self._window_average(alt_s, target_dt, window)

        if "power" in ind_key:

            return self._window_average(

                self.telemetry.resolve_samples("power", source, indicator_key=ind_key), target_dt, window)

        if "hr" in ind_key:

            return self._window_average(

                self.telemetry.resolve_samples("hr", source, indicator_key=ind_key), target_dt, window)

        if "cad" in ind_key:

            return self._window_average(

                self.telemetry.resolve_samples("cad", source, indicator_key=ind_key), target_dt, window)

        if "atemp" in ind_key:

            return self._window_average(

                self.telemetry.resolve_samples("atemp", source, indicator_key=ind_key), target_dt, window)

        if "battery" in ind_key:

            return self._window_average(

                self.telemetry.resolve_samples("battery", source, indicator_key=ind_key), target_dt, window)

        if "iso" in ind_key:

            return self._window_average(

                self.telemetry.resolve_samples("iso", source, indicator_key=ind_key), target_dt, window)

        if "exposure" in ind_key:

            return self._window_average(

                self.telemetry.resolve_samples("exposure", source, indicator_key=ind_key), target_dt, window)

        if "temp" in ind_key and "atemp" not in ind_key:

            return self._window_average(

                self.telemetry.resolve_samples("temperature", source, indicator_key=ind_key), target_dt, window)

        if ind_key.startswith("fit_") and ind_key.endswith("_text"):

            field_name = ind_key[4:-5]

            return self._window_average(

                self.telemetry.resolve_samples(field_name, "fit", indicator_key=ind_key), target_dt, window)

        imu_field = {

            "accel_x_text": "accel_x", "accel_y_text": "accel_y",

            "accel_z_text": "accel_z", "accel_magnitude_text": "accel_magnitude",

            "gyro_x_text": "gyro_x", "gyro_y_text": "gyro_y",

            "gyro_z_text": "gyro_z", "gyro_magnitude_text": "gyro_magnitude",

        }.get(ind_key)

        if imu_field:

            return self._window_average(

                self.telemetry.resolve_samples(imu_field, source, indicator_key=ind_key),

                target_dt, window)

        return None

