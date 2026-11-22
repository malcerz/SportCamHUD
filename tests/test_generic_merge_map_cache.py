"""RC1 merge: disk persistence across real interpreters and output map tile plans."""
import ctypes
import io
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from src.ffmpeg.generic_gpu_hud import build_output_map_indicator_desc, effective_map_layout, preload_persistent_map_tiles
from src.ffmpeg.nvidia_native_exporter import build_map_indicator_desc
from src.moving_map import TileCache


@pytest.mark.parametrize("style", ["satellite", "light_all", "osm"])
def test_tile_survives_real_process_restart_without_network(tmp_path, style):
    # Fixed test identity in BOTH processes; no user credentials/settings involved.
    script = r'''
import io,sys
from pathlib import Path
from PIL import Image
from src.moving_map import TileCache, set_map_network_allowed
from src.integrations.esri import EsriClient
from unittest.mock import patch
cache=TileCache(Path(sys.argv[1])); style=sys.argv[2]; mode=sys.argv[3]
identity=dict(user_context="0123456789abcdef") if style=="satellite" else {}
if mode=="write":
    buf=io.BytesIO();Image.new("RGB",(256,256),(17,51,83)).save(buf,"PNG")
    cache.put(15,100,200,style,buf.getvalue(),**identity)
else:
    set_map_network_allowed(False)
    with patch("urllib.request.urlopen",side_effect=AssertionError("network forbidden")):
        if style=="satellite":
            with patch("src.moving_map.get_shared_tile_cache",return_value=cache), patch("src.integrations.esri.get_esri_user_context",return_value="0123456789abcdef"):
                client=EsriClient()
                client._validated_key="test-key"
                with patch("src.integrations.esri.get_map_api_key",return_value="test-key"):
                    image=client.cached_image(15,100,200)
        else:
            image=cache.get(15,100,200,style)
        assert image is not None and image.getpixel((128,128))[:3]==(17,51,83)
'''
    for mode in ("write", "read"):
        result = subprocess.run([sys.executable, "-c", script, str(tmp_path), style, mode],
                                cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("size,zoom", [((3840,2160),17), ((1920,1080),16), ((1280,720),15)])
@pytest.mark.parametrize("version", [1,2])
def test_output_tile_zoom_preserves_reference_geometry(size, zoom, version):
    layout={"indicators":{"track_map":dict(enabled=True,x=10.,y=20.,size=18.,zoom=15,
                map_geometry_version=version,pitch=30,map_shape="square",map_orientation="track_up")}}
    layout=effective_map_layout(layout)
    native=build_map_indicator_desc(layout)
    desc=build_output_map_indicator_desc(layout,*size)
    assert (desc.x,desc.y,desc.width,desc.height)==(native.x,native.y,native.width,native.height)
    assert desc.style.map.zoom==zoom
    assert native.style.map.zoom==17  # NVIDIA plan remains at its reference resolution.
    assert list(desc.style.map.pitch_h)==list(native.style.map.pitch_h)


def test_generic_upload_uses_custom_disk_cache_and_provider_identity(tmp_path, monkeypatch):
    cache=TileCache(tmp_path)
    buf=io.BytesIO();Image.new("RGB",(256,256),(17,51,83)).save(buf,"PNG")
    cache.put(16,10,20,"light_all",buf.getvalue())
    cache.put(16,11,20,"light_all",buf.getvalue(),user_context="other")
    cache.put(16,12,20,"light_all",buf.getvalue(),expires_at=1)
    monkeypatch.setattr("src.moving_map.get_shared_tile_cache",lambda:cache)
    class Adapter:
        def __init__(self): self.keys=[]
        def telem_nvenc_preload_map_tile(self,handle,z,x,y,payload,length):
            assert bytes(payload)[:length]==buf.getvalue()
            self.keys.append((z,x,y));return 1
    adapter=Adapter()
    assert preload_persistent_map_tiles(adapter,16,"light_all")==1
    assert adapter.keys==[(16,10,20)]
