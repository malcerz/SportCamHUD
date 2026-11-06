import sys,os,pathlib,time,statistics,io,json,psutil,sqlite3
from collections import OrderedDict
from PIL import Image
from src.moving_map import TileCache
base=pathlib.Path(os.environ['ESRI_RUN_DIR']).resolve(); cache=TileCache(base/'bench'); out=io.BytesIO(); Image.new('RGB',(256,256),(61,122,177)).save(out,'JPEG'); raw=out.getvalue()
for i in range(200): cache.put(12,i,0,'osm',raw,expires_at=time.time()+3600)
proc=psutil.Process(); counts={'db':0,'decode':0}; original=cache.get_tile_metadata
def meta(*a,**kw): counts['db']+=1; return original(*a,**kw)
cache.get_tile_metadata=meta
original_get=cache.get
def get(*a,**kw): counts['decode']+=1; return original_get(*a,**kw)
def run(n,use_lru):
 counts['db']=counts['decode']=0; mem=OrderedDict(); rss0=proc.memory_info().rss; elapsed=[]
 def get_lru(i):
  ident=(str(cache.db_path),)+cache._identity(12,i,0,'osm')
  ent=mem.get(ident)
  if ent is not None and time.time()<ent[0]: mem.move_to_end(ident); return ent[1].copy()
  m=meta(12,i,0,'osm')
  if not m or cache._is_expired('osm',m['cached_at'],m['expires_at']): return None
  counts['decode']+=1
  im=Image.open(io.BytesIO(m['data'])).convert('RGBA'); mem[ident]=(m['expires_at'],im)
  if len(mem)>256: mem.popitem(last=False)
  return im.copy()
 for turn in range(2):
  t=time.perf_counter()
  for i in range(n): assert (get_lru(i) if use_lru else get(12,i,0,'osm')) is not None
  elapsed.append(round((time.perf_counter()-t)*1000,2))
 return {'tiles':n,'mode':'prototype_LRU' if use_lru else 'current','pass_ms':elapsed,'sqlite_reads':counts['db'],'jpeg_decodes':counts['decode'],'rss_delta_bytes':proc.memory_info().rss-rss0,'stored':len(mem)}
for n in (50,200):
 for mode in (False,True): print(json.dumps(run(n,mode)))
