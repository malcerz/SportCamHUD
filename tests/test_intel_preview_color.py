import numpy as np
from src.ffmpeg.intel_preview import p010_preview_bgra


def packed(y, u, v, w=16, h=8):
    a=np.empty((h+h//2,w),np.uint16)
    a[:h]=y*64
    a[h:,0::2]=u*64
    a[h:,1::2]=v*64
    return a.tobytes()


def test_neutral_hlg_black_white():
    black=p010_preview_bgra(packed(64,512,512),16,8,4,2)
    white=p010_preview_bgra(packed(940,512,512),16,8,4,2)
    assert np.max(black[...,:3])==0
    assert np.min(white[...,:3])==255
    assert np.all(white[...,3]==255)


def test_uv_pairs_survive_downsampling():
    # A red BT.2020 pixel. Dropping V in a stride would turn it blue/green.
    red=p010_preview_bgra(packed(294,387,960),16,8,4,2)
    assert np.all(red[...,2] > red[...,0]+100)
    assert np.all(red[...,2] > red[...,1]+100)


def test_hlg_reference_white_and_readonly_input():
    original=packed(721,512,512) # 75% HLG signal = diffuse reference white.
    result=p010_preview_bgra(original,16,8,4,2)
    assert result.shape==(2,4,4)
    assert np.min(result[...,:3])>=254
    assert original==packed(721,512,512)
