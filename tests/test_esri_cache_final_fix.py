import io, sqlite3, time
from pathlib import Path
from PIL import Image
from src.moving_map import TileCache
from src.integrations.esri import parse_http_cache_headers

def png(color):
    out = io.BytesIO(); Image.new('RGB', (256,256), color).save(out, 'PNG'); return out.getvalue()

def test_context_axes_and_expiration(tmp_path):
    c = TileCache(tmp_path)
    for p,s,v,u,color in [('esri','svc','v1','one','red'),('esri','svc','v1','two','green'),('other','svc','v1','one','blue'),('esri','svc2','v1','one','yellow'),('esri','svc','v2','one','white')]:
        c.put(1,2,3,'osm',png(color),provider=p,service=s,version=v,user_context=u,expires_at=time.time()+60)
    with sqlite3.connect(str(c.db_path)) as db:
        assert db.execute('select count(*) from tiles').fetchone()[0] == 5
    assert c.get(1,2,3,'osm',provider='esri',service='svc',version='v1',user_context='one').getpixel((0,0))[:3] == (255,0,0)
    assert c.get(1,2,3,'osm',provider='esri',service='svc',version='v1',user_context='two').getpixel((0,0))[:3] == (0,128,0)
    assert c.get(1,2,3,'osm',provider='absent',service='svc',version='v1',user_context='one') is None
    c.put(1,2,4,'osm',png('red'),provider='esri',expires_at=time.time()-1)
    assert not c.has(1,2,4,'osm',provider='esri')
    c.put(1,2,5,'osm',png('red'),provider='esri',no_store=True)
    assert not c.has(1,2,5,'osm',provider='esri')

def test_migration_full_backup_and_repeat(tmp_path):
    path = tmp_path / 'tilecache.sqlite'
    with sqlite3.connect(str(path)) as db:
        db.execute("create table tiles(z int,x int,y int,style text,data blob,provider text,service text,version text,user_context text, primary key(z,x,y,style))")
        db.execute("insert into tiles values(1,2,3,'satellite',?,'satellite','World_Imagery','v1','0123456789abcdef')", (png('red'),))
        db.execute("insert into tiles values(1,2,4,'osm',?,NULL,NULL,NULL,NULL)", (png('blue'),))
    c = TileCache(tmp_path)
    with sqlite3.connect(str(c.db_path)) as db:
        assert db.execute('pragma integrity_check').fetchone()[0] == 'ok'
        assert db.execute('select count(*) from tiles_legacy').fetchone()[0] == 2
        assert db.execute('select count(*) from tiles').fetchone()[0] == 1
    assert list(tmp_path.glob('*.bak'))
    TileCache(tmp_path)
    with sqlite3.connect(str(c.db_path)) as db: assert db.execute('select count(*) from tiles_legacy').fetchone()[0] == 2

def test_http_age_no_cache_and_no_directives():
    now=time.time()
    expiry,_,_,_,_=parse_http_cache_headers({'Cache-Control':'max-age=86400, must-revalidate','Age':'3600'})
    assert 82790 < expiry-now < 82810
    expiry,_,_,_,nc=parse_http_cache_headers({'Cache-Control':'max-age=86400, no-cache'})
    assert nc and expiry < time.time()
    assert parse_http_cache_headers({})[0] < time.time()

def test_two_esri_keys_with_same_tile(tmp_path, monkeypatch):
    from src.integrations import credential_store as store
    from src.integrations.esri import get_esri_user_context
    previous=store._FORCE_MOCK
    store.set_mock_mode(True)
    try:
        c=TileCache(tmp_path)
        store.save_map_api_key('esri','test-alpha')
        alpha=get_esri_user_context()
        c.put(1,2,3,'satellite',png('red'),expires_at=time.time()+60)
        store.save_map_api_key('esri','test-beta')
        assert c.get(1,2,3,'satellite') is None
        c.put(1,2,3,'satellite',png('blue'),expires_at=time.time()+60)
        assert c.get(1,2,3,'satellite').getpixel((0,0))[:3] == (0,0,255)
        store.save_map_api_key('esri','test-alpha')
        assert get_esri_user_context() == alpha
        assert c.get(1,2,3,'satellite').getpixel((0,0))[:3] == (255,0,0)
        with sqlite3.connect(str(c.db_path)) as db:
            assert db.execute('select count(*) from tiles').fetchone()[0] == 2
            assert b'test-alpha' not in db.execute('select group_concat(user_context) from tiles').fetchone()[0].encode()
    finally:
        store._MOCK_STORE.clear()
        store.set_mock_mode(previous)

def test_304_updates_etag_and_preserves_image(tmp_path, monkeypatch):
    from src.integrations import credential_store as store
    from src.integrations.esri import EsriClient
    store.set_mock_mode(True); store._MOCK_STORE.clear(); store.save_map_api_key('esri','test-304')
    monkeypatch.setattr('src.export_paths.load_map_tile_cache_dir', lambda: tmp_path)
    try:
        cache=TileCache(tmp_path); data=png('red')
        cache.put(1,2,3,'satellite',data,expires_at=time.time()-10,etag='"old"')
        client=EsriClient(); client._validated_key='test-304'
        seen=[]
        def request(url,key,extra_headers=None,return_headers=False):
            seen.append(extra_headers)
            return None, {'Cache-Control':'max-age=86400','ETag':'"new"'}
        monkeypatch.setattr(client,'_request',request)
        assert client.tile(1,2,3) == data
        meta=cache.get_tile_metadata(1,2,3,'satellite')
        assert seen[0]['If-None-Match']=='"old"' and meta['etag']=='"new"'
        assert meta['data']==data and meta['expires_at'] > time.time()+86000
    finally:
        store._MOCK_STORE.clear(); store.set_mock_mode(False)

def test_no_cache_and_expired_offline(tmp_path, monkeypatch):
    from src.integrations import credential_store as store
    from src.integrations.esri import EsriClient, EsriError
    store.set_mock_mode(True); store._MOCK_STORE.clear(); store.save_map_api_key('esri','test-nc')
    monkeypatch.setattr('src.export_paths.load_map_tile_cache_dir', lambda: tmp_path)
    try:
        client=EsriClient(); client._validated_key='test-nc'; data=png('red'); calls=[]
        def request(*args, **kwargs):
            calls.append(1)
            if len(calls)>1: raise EsriError('Brak internetu')
            return data, {'Cache-Control':'no-cache, max-age=86400', 'ETag':'"x"'}
        monkeypatch.setattr(client,'_request',request)
        assert client.tile(1,2,3)==data
        assert client.cached_image(1,2,3) is None
        import pytest
        with pytest.raises(EsriError): client.tile(1,2,3)
        assert len(calls)==2
    finally:
        store._MOCK_STORE.clear(); store.set_mock_mode(False)

def test_no_store_immediate_render_no_cache(tmp_path, monkeypatch):
    from src.integrations import credential_store as store
    from src.integrations.esri import esri_client
    from src.moving_map import download_tile_shared
    store.set_mock_mode(True); store._MOCK_STORE.clear(); store.save_map_api_key('esri','test-no-store')
    monkeypatch.setattr('src.export_paths.load_map_tile_cache_dir', lambda: tmp_path)
    esri_client.clear_ram(); esri_client._validated_key='test-no-store'; esri_client._retry_at=0
    try:
        monkeypatch.setattr(esri_client,'_request',lambda *a,**k: (png('red'), {'Cache-Control':'no-store'}))
        image=download_tile_shared(1,2,3,'satellite')
        assert image is not None and image.getpixel((0,0))[:3]==(255,0,0)
        assert (1,2,3) not in esri_client._tiles
        with sqlite3.connect(str(tmp_path/'tilecache.sqlite')) as db:
            assert db.execute('select count(*) from tiles').fetchone()[0]==0
    finally:
        esri_client.clear_ram(); esri_client._validated_key=None
        store._MOCK_STORE.clear(); store.set_mock_mode(False)
