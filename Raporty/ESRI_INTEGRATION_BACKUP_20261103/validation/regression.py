import os,sys,pathlib,sqlite3,pytest,tempfile
from urllib.parse import urlparse,unquote
root=pathlib.Path(os.environ['ESRI_RUN_DIR']).resolve(); prod=pathlib.Path(os.environ['REAL_TILE_DB']).resolve(); original=sqlite3.connect
def guarded(db,*a,**kw):
 if isinstance(db,(str,bytes,os.PathLike)):
  raw=os.fsdecode(db)
  if raw.startswith('file:'): raw=unquote(urlparse(raw).path).lstrip('/')
  if pathlib.Path(raw).resolve()==prod: raise RuntimeError('production cache access blocked')
 return original(db,*a,**kw)
sqlite3.connect=guarded
import src.integrations.credential_store as creds
def deny(*a,**kw): raise RuntimeError('Credential Manager mutation blocked')
creds._win_write_credential=deny;creds._win_delete_credential=deny;creds._win_read_credential=lambda *a,**kw:None
import src.export_paths as ep
ep.load_map_tile_cache_dir=lambda:root/'regression_cache'
args=['tests/test_esri_cache_final_fix.py','tests/test_esri_persistent_cache.py','tests/test_esri_byok.py','tests/test_esri_attribution.py','tests/test_esri_settings_gui.py','tests/test_esri_hud_resilience.py','tests/test_map_licensing_and_capabilities.py','tests/test_map_geometry_and_attribution.py','tests/test_map_style_5w.py','tests/test_preview_map_panel_parity.py','tests/test_persistent_map_cache.py','-q']
raise SystemExit(pytest.main(args))
