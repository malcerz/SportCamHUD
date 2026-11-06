#ifndef CHART_INDICATOR_H
#define CHART_INDICATOR_H

#include "indicator_base.h"
#include "font_cache.h"
#include <vector>

class ChartIndicator : public IndicatorBase {
public:
    ChartIndicator(const TelemIndicatorDesc& desc, FontCache* pFontCache);
    virtual ~ChartIndicator();

    virtual bool CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) override;
    virtual void DiscardDeviceResources() override;
    virtual void Render(ID2D1DeviceContext* pD2D, const TelemFrameState& state) override;

    void SetSamples(const float* samples, uint32_t count);
    void SetCursorTrack(bool x_axis, const float* values, uint32_t count);
    void SetStatic(const uint8_t* rgba_straight, uint32_t width, uint32_t height, float x, float y);

    virtual const std::string& GetKey() const override { return m_key; }
    virtual TelemIndicatorType GetType() const override { return TELEM_IND_CHART; }
    virtual int32_t GetZOrder() const override { return m_z_order; }

private:
    std::string             m_key;
    TelemChartStyle         m_style;
    float                   m_cx;
    float                   m_cy;
    float                   m_width;
    float                   m_height;
    float                   m_rotation;
    float                   m_alpha;
    int32_t                 m_z_order;

    std::vector<float>      m_samples;
    std::vector<float>      m_track_x;          // reference cursor per provider frame (canvas px)
    std::vector<float>      m_track_y;
    std::vector<uint8_t>    m_static_pbgra;     // premultiplied BGRA of the reference static layer
    uint32_t                m_static_w = 0;
    uint32_t                m_static_h = 0;
    float                   m_static_x = 0.0f;
    float                   m_static_y = 0.0f;
    ID2D1Bitmap*            m_pStaticBmp = nullptr;
    std::vector<uint8_t>    m_static_sbgra;     // same layer, straight colour (export composite)
    ID2D1Bitmap*            m_pStaticBmpStraight = nullptr;
    void RenderRef(ID2D1DeviceContext* pD2D, const TelemFrameState& state);
public:
    bool GetStraightBounds(D2D1_RECT_F* rect) const override {
        if (m_static_sbgra.empty()) return false;
        *rect = D2D1::RectF(m_static_x, m_static_y, m_static_x + m_static_w, m_static_y + m_static_h);
        return true;
    }
private:

    FontCache*              m_pFontCache;
    ID2D1Factory*           m_pD2DFactory;

    ID2D1SolidColorBrush*   m_pLineBrush;
    ID2D1SolidColorBrush*   m_pFillBrush;
    ID2D1SolidColorBrush*   m_pGridBrush;
    ID2D1SolidColorBrush*   m_pTextBrush;
    ID2D1SolidColorBrush*   m_pDimTextBrush;
    ID2D1SolidColorBrush*   m_pCursorBrush;
    ID2D1SolidColorBrush*   m_pOutlineBrush;

    IDWriteTextFormat*      m_pFmtHeader;
    IDWriteTextFormat*      m_pFmtAxis;
    IDWriteTextFormat*      m_pFmtValue;
};

#endif // CHART_INDICATOR_H
