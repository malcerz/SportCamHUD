import sys, tempfile, subprocess, pathlib, os
with tempfile.TemporaryDirectory(prefix='esri_restart_') as d:
 code = r'''
import sys,time,io,json,pathlib,urllib.request
from unittest.mock import patch
from PIL import Image
from src.integrations import credential_store as store
from src.integrations.esri import EsriClient
import src.export_paths as ep
p=pathlib.Path(sys.argv[1]); phase=sys.argv[2]; ep.load_map_tile_cache_dir=lambda:p
store.set_mock_mode(True); store.save_map_api_key('esri','synthetic-restart-key')
class R:
 headers={'Cache-Control':'max-age=86400','Content-Type':'image/jpeg'}
 def __init__(self,b): self.b=b
 def __enter__(self): return self
 def __exit__(self,*a): pass
 def read(self): return self.b
out=io.BytesIO(); Image.new('RGB',(256,256),'red').save(out,'JPEG'); data=out.getvalue(); count=[0]
def fetch(req,**kwargs):
 count[0]+=1
 if phase=='read': raise AssertionError('network during restart')
 return R(data)
c=EsriClient(); c._validated_key='synthetic-restart-key'; keys=[(13,100+i,200) for i in range(50)]
t=time.perf_counter()
with patch('urllib.request.urlopen',side_effect=fetch):
 n=c.fetch_tiles(keys); have=len(c.has_tiles(keys))
print(json.dumps({'phase':phase,'tiles':n,'available':have,'http':count[0],'seconds':round(time.perf_counter()-t,3)}))
assert n==50 and have==50 and count[0]==(50 if phase=='write' else 0)
'''
 for phase in ('write','read'):
  r=subprocess.run([sys.executable,'-c',code,d,phase],capture_output=True,text=True,cwd=os.getcwd(),timeout=90)
  print('exit',r.returncode,r.stdout.strip(),r.stderr.strip());
  if r.returncode: raise SystemExit(r.returncode)
