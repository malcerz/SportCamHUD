#ifndef GAUGE_INDICATOR_H
#define GAUGE_INDICATOR_H

#include "indicator_base.h"
#include "font_cache.h"
#include <d2d1effects.h>

class GaugeIndicator : public IndicatorBase {
public:
    GaugeIndicator(const ScHIndicatorDesc& desc, FontCache* pFontCache);
    virtual ~GaugeIndicator();

    virtual bool CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) override;
    virtual void DiscardDeviceResources() override;
    virtual void Render(ID2D1DeviceContext* pD2D, const ScHFrameState& state) override;

    virtual const std::string& GetKey() const override { return m_key; }
    virtual ScHIndicatorType GetType() const override { return SC_H_IND_GAUGE; }
    virtual int32_t GetZOrder() const override { return m_z_order; }

    void SetCompassHeading(float heading, bool valid) { m_compass_heading = heading; m_compass_valid = valid; }
    // Opt-in needle style of the reference speed gauge (gauge.py: needle_tip_width, show_marker/marker_size/
    // marker_color).  Never called by NVIDIA Native: without this call the needle stays the sharp triangle without
    // a hub.  tip_width_px > 0 -> trapezoid/rectangular needle; marker_radius_px > 0 -> centre dot (ARGB colour).
    void SetPilNeedleStyle(float tip_width_px, float marker_radius_px, uint32_t marker_argb, float marker_outline_w = 1.0f) {
        m_pil_needle = true;
        m_pil_tip_w = tip_width_px > 0.0f ? tip_width_px : 0.0f;
        m_pil_marker_r = marker_radius_px > 0.0f ? marker_radius_px : 0.0f;
        m_pil_marker_color = marker_argb;
        m_pil_marker_outline_w = marker_outline_w > 1.0f ? marker_outline_w : 1.0f;
    }
    void RenderCompass(ID2D1DeviceContext* pD2D, const ScHFrameState& state);
    void RenderCompassRef(ID2D1DeviceContext* pD2D, const ScHFrameState& state);
    void RenderSpeedRef(ID2D1DeviceContext* pD2D, const ScHFrameState& state);

private:
    float m_compass_heading{0.0f};
    bool m_compass_valid{false};
    std::string             m_key;
    ScHGaugeStyle         m_style;
    float                   m_cx;
    float                   m_cy;
    float                   m_width;
    float                   m_height;
    float                   m_rotation;
    float                   m_alpha;
    int32_t                 m_z_order;

    FontCache*              m_pFontCache;

    ID2D1SolidColorBrush*   m_pDialBrush;
    ID2D1SolidColorBrush*   m_pShadowBrush;
    ID2D1SolidColorBrush*   m_pTickBrush;
    ID2D1SolidColorBrush*   m_pTextBrush;
    ID2D1SolidColorBrush*   m_pNeedleBrush;
    ID2D1SolidColorBrush*   m_pOutlineBrush;

    IDWriteTextFormat*      m_pFmtGauge;
    IDWriteTextFormat*      m_pFmtValue;
    IDWriteTextFormat*      m_pFmtUnit;

    // Reference (gauge.py) compass resources
    ID2D1SolidColorBrush*   m_pRingBrush;
    ID2D1SolidColorBrush*   m_pDialTickBrush;
    ID2D1SolidColorBrush*   m_pHeadingBrush;
    ID2D1SolidColorBrush*   m_pRefShadowBrush;
    ID2D1CommandList*       m_pDialList;     // unrotated dial raster, recorded once
    ID2D1Bitmap1*           m_pDialBitmap = nullptr;  // m_pDialList rasterised once (effect input instead of the list)
    ID2D1Image*             m_pDialInput = nullptr;   // current (non-owning) input of m_pDialRotate
    ID2D1Effect*            m_pDialRotate;   // 2D affine, cubic (cv2.warpAffine INTER_CUBIC)
    ID2D1Effect*            m_pDialShadow;   // blurred alpha * opacity
    bool                    m_ext_shadow;    // pipeline draws the reference shadow trail
    ID2D1Bitmap1*           m_pSpeedDial;    // reference speed dial (ticks, numbers, dial shadow), built once
    ID2D1SolidColorBrush*   m_pSpeedShadowBrush;
    // SetPilNeedleStyle (default off: NVIDIA Native rendering unchanged)
    bool                    m_pil_needle = false;
    float                   m_pil_tip_w = 0.0f;
    float                   m_pil_marker_r = 0.0f;
    uint32_t                m_pil_marker_color = 0;
    float                   m_pil_marker_outline_w = 1.0f;
    ID2D1SolidColorBrush*   m_pMarkerBrush = nullptr;
    ID2D1SolidColorBrush*   m_pMarkerEdgeBrush = nullptr;
};

#endif // GAUGE_INDICATOR_H
