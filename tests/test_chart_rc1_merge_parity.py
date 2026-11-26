"""Full and split chart composition must agree even when text crosses the cursor."""
import numpy as np
import pytest
from PIL import Image
from src.indicators.chart import ChartSplit, _chart_text_parts
from src.indicators.dispatcher import render_value_indicator
from src.indicators.helpers import load_font


@pytest.mark.parametrize("offset", [(0.,0.), (.03,.02), (-.12,.15), (.01,-.04)])
def test_split_matches_full_and_fastpath_does_not_leave_ghosts(monkeypatch, offset):
    cfg=dict(enabled=True,form="chart",size=30.,font_size=2.5,x=50.,y=50.,
             text_offset_x=.02,text_offset_y=.06,unit_offset_x=offset[0],unit_offset_y=offset[1],
             _chart_capture_split=True,min_val=0.,max_val=140.,show_label=True,show_grid=True,show_units=True)
    layout={"global":{"text_outline":3},"indicators":{"fit_cadence_text":cfg}}
    def render(pos, text, split=False):
        return render_value_indicator(1280,720,layout,"C:/Windows/Fonts/arial.ttf", "fit_cadence_text",85.,"rpm","Cadence",
            cfg_override=cfg,formatted_val=text,history_data=[70.,85.,110.,90.],current_position=pos,
            split_chart_keys={"fit_cadence_text"} if split else None)[0]
    for pos,text in [(0.,"100 rpm"),(.5,"85 rpm"),(1.,"-- rpm"),(.2,"9 rpm"),(.5,"85 rpm")]:
        monkeypatch.setenv("TELEM_INTEL_CHART_FASTPATH","0")
        full=render(pos,text)
        split=render(pos,text,True)
        assert isinstance(split,ChartSplit)
        composed=split.static.copy()
        for tile,local in [(split.cursor_tile,split.cursor_local),(split.value_tile,split.value_local)]:
            if tile is not None: composed.paste(tile,local)
        assert np.array_equal(np.asarray(full),np.asarray(composed))
        monkeypatch.setenv("TELEM_INTEL_CHART_FASTPATH","1")
        assert render(pos,text).tobytes()==full.tobytes()


@pytest.mark.parametrize("size",[(3840,2160),(1920,1080),(1280,720)])
def test_unit_canvas_fractions_and_value_anchor(size):
    w,h=size;font=load_font("C:/Windows/Fonts/arial.ttf",32)
    base=dict(show_units=True,unit_offset_x=.0001,unit_offset_y=0.)
    moved=dict(base,unit_offset_x=.03,unit_offset_y=-.02)
    p0=_chart_text_parts("85 RPM",base,"rpm",font,round(w*.25),round(h*.2),3,4,w,h)
    p1=_chart_text_parts("85 RPM",moved,"rpm",font,round(w*.25),round(h*.2),3,4,w,h)
    # An offset rounding to zero leaves one string; use a nonzero baseline.
    if len(p0)==1:
        base['unit_offset_x']=1/w
        p0=_chart_text_parts("85 RPM",base,"rpm",font,round(w*.25),round(h*.2),3,4,w,h)
    assert p1[0]==p0[0]
    assert p1[1][1]-p0[1][1]==round(.03*w)-round(base['unit_offset_x']*w)
    assert p1[1][2]-p0[1][2]==round(-.02*h)


def test_detached_unit_does_not_replace_other_hud_widgets():
    cfg=dict(enabled=True,form="chart",size=30.,font_size=2.5,x=50.,y=50.,
             unit_offset_x=.1,unit_offset_y=.1,min_val=0.,max_val=140.)
    layout={"global":{"text_outline":3},"indicators":{"fit_cadence_text":cfg}}
    result=render_value_indicator(1280,720,layout,"C:/Windows/Fonts/arial.ttf", "fit_cadence_text",85.,"rpm","Cadence",
            cfg_override=cfg,formatted_val="85 rpm",history_data=[70.,85.,110.,90.],current_position=.5,
            split_chart_keys={"fit_cadence_text"})[0]
    assert isinstance(result,Image.Image)
