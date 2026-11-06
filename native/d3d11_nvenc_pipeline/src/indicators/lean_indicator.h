#ifndef LEAN_INDICATOR_H
#define LEAN_INDICATOR_H

#include "indicator_base.h"
#include "font_cache.h"
#include "icon_cache.h"
#include <d2d1effects.h>

class LeanIndicator : public IndicatorBase {
public:
    LeanIndicator(const TelemIndicatorDesc& desc, FontCache* pFontCache, IconCache* pIconCache);
    ~LeanIndicator() override;

    bool CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) override;
    void DiscardDeviceResources() override;
    void Render(ID2D1DeviceContext* pD2D, const TelemFrameState& state) override;

    const std::string& GetKey() const override { return m_key; }
    TelemIndicatorType GetType() const override { return TELEM_IND_LEAN; }
    int32_t GetZOrder() const override { return m_z_order; }

private:
    std::string             m_key;
    TelemLeanStyle          m_style;
    float                   m_cx;
    float                   m_cy;
    float                   m_width;
    float                   m_height;
    float                   m_rotation;
    float                   m_alpha;
    int32_t                 m_z_order;

    FontCache*              m_pFontCache;
    IconCache*              m_pIconCache;

    ID2D1SolidColorBrush*   m_pTextBrush;
    ID2D1SolidColorBrush*   m_pOutlineBrush;
    IDWriteTextFormat*      m_pFmtTitle;
    IDWriteTextFormat*      m_pFmtValue;
    ID2D1SolidColorBrush*   m_pBlackBrush;
    ID2D1Effect*            m_pSilhouette;   // colour matrix: rgb -> 0, keeps alpha

    void RenderRef(ID2D1DeviceContext* pD2D, float angle);
};

#endif // LEAN_INDICATOR_H
