import pathlib,tempfile,pytest
import src.export_paths as ep
with tempfile.TemporaryDirectory(prefix='telem_regression_') as d:
    ep.load_map_tile_cache_dir=lambda: pathlib.Path(d)
    raise SystemExit(pytest.main(['tests/test_esri_cache_final_fix.py','tests/test_esri_persistent_cache.py','tests/test_esri_byok.py','tests/test_esri_attribution.py','tests/test_esri_settings_gui.py','tests/test_esri_hud_resilience.py','tests/test_map_licensing_and_capabilities.py','tests/test_map_geometry_and_attribution.py','tests/test_map_style_5w.py','tests/test_preview_map_panel_parity.py','tests/test_persistent_map_cache.py','-q']))
