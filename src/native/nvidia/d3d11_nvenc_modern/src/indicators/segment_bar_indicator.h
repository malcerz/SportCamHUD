#ifndef SEGMENT_BAR_INDICATOR_H
#define SEGMENT_BAR_INDICATOR_H

#include "indicator_base.h"
#include "font_cache.h"
#include "static_layer_cache.h"

class SegmentBarIndicator : public IndicatorBase {
public:
    SegmentBarIndicator(const ScHIndicatorDesc& desc, FontCache* pFontCache);
    virtual ~SegmentBarIndicator();

    virtual bool CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) override;
    virtual void DiscardDeviceResources() override;
    void Render(ID2D1DeviceContext* pD2D, const ScHFrameState& state) override;
    void RenderRef(ID2D1DeviceContext* pD2D, const ScHFrameState& state);
    void RenderRefBody(ID2D1DeviceContext* pD2D, const ScHFrameState& state, int active, bool has_val);

    virtual const std::string& GetKey() const override { return m_key; }
    virtual ScHIndicatorType GetType() const override { return SC_H_IND_BAR_SEGMENTS; }
    virtual int32_t GetZOrder() const override { return m_z_order; }

    // Opt-in (reference path only): PIL ImageDraw.rounded_rectangle REPLACES pixels, so an inactive segment
    // overwrites its own (0,0,0,75) shadow instead of blending over it.  Never called by NVIDIA Native: without
    // this call the segments keep the source-over blend.
    void SetPilReplaceFill(bool on) { m_pil_replace = on; }

private:
    bool                    m_pil_replace = false;
    std::string             m_key;
    ScHSegmentBarStyle    m_style;
    float                   m_cx;
    float                   m_cy;
    float                   m_width;
    float                   m_height;
    float                   m_rotation;
    float                   m_alpha;
    int32_t                 m_z_order;

    FontCache*              m_pFontCache;

    ID2D1SolidColorBrush*   m_pActiveBrush;
    ID2D1SolidColorBrush*   m_pInactiveBrush;
    ID2D1SolidColorBrush*   m_pSegBrushes[64];
    int                     m_numSegBrushes;
    ID2D1SolidColorBrush*   m_pTextBrush;
    ID2D1SolidColorBrush*   m_pDimBrush;
    ID2D1SolidColorBrush*   m_pOutlineBrush;

    IDWriteTextFormat*      m_pFmtLabel;
    IDWriteTextFormat*      m_pFmtValue;
    IDWriteTextFormat*      m_pFmtRange;
    StaticLayer             m_refLayer;   // whole reference widget, rebuilt when the active count or value text changes
};

#endif // SEGMENT_BAR_INDICATOR_H
