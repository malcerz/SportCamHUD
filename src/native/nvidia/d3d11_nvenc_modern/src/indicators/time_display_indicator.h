#ifndef TIME_DISPLAY_INDICATOR_H
#define TIME_DISPLAY_INDICATOR_H

#include "indicator_base.h"
#include "font_cache.h"
#include <vector>
#include "icon_cache.h"
#include "static_layer_cache.h"

class TimeDisplayIndicator : public IndicatorBase {
public:
    TimeDisplayIndicator(const TelemIndicatorDesc& desc, FontCache* pFontCache, IconCache* pIconCache);
    virtual ~TimeDisplayIndicator();

    virtual bool CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) override;
    virtual void DiscardDeviceResources() override;
    virtual void Render(ID2D1DeviceContext* pD2D, const TelemFrameState& state) override;
    // Reference icon raster (text.py/time_display.py render_icon), straight RGBA.
    void SetIcon(const uint8_t* rgba_straight, uint32_t width, uint32_t height);
private:
    std::vector<uint8_t> m_icon_pbgra;
    uint32_t             m_icon_w = 0;
    uint32_t             m_icon_h = 0;
    ID2D1Bitmap*         m_pRefIcon = nullptr;
    StaticLayer          m_textLayer;   // whole widget, rebuilt only when a displayed string changes
    void RenderBody(ID2D1DeviceContext* pD2D, const TelemFrameState& state);
public:

    virtual const std::string& GetKey() const override { return m_key; }
    virtual TelemIndicatorType GetType() const override { return TELEM_IND_TIME_DISPLAY; }
    virtual int32_t GetZOrder() const override { return m_z_order; }

private:
    std::string             m_key;
    TelemTimeDisplayStyle   m_style;
    float                   m_x;
    float                   m_y;
    float                   m_width;
    float                   m_height;
    float                   m_rotation;
    float                   m_alpha;
    int32_t                 m_z_order;

    FontCache*              m_pFontCache;
    IconCache*              m_pIconCache;

    ID2D1SolidColorBrush*   m_pBrushDate;
    ID2D1SolidColorBrush*   m_pBrushTime;
    ID2D1SolidColorBrush*   m_pBrushElapsed;
    ID2D1SolidColorBrush*   m_pBrushAvgSpeed;
    ID2D1SolidColorBrush*   m_pBrushOutline;

    IDWriteTextFormat*      m_pFmtDate;
    IDWriteTextFormat*      m_pFmtTime;
    IDWriteTextFormat*      m_pFmtElapsed;
    IDWriteTextFormat*      m_pFmtAvgSpeed;
};

#endif // TIME_DISPLAY_INDICATOR_H
