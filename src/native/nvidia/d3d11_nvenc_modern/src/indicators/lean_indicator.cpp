#include "hud_profile_counters.h"
#include "lean_indicator.h"
#include <algorithm>
#include <cmath>

LeanIndicator::LeanIndicator(const TelemIndicatorDesc& desc, FontCache* pFontCache, IconCache* pIconCache)
    : m_key(desc.key)
    , m_style(desc.style.lean)
    , m_cx(desc.x)
    , m_cy(desc.y)
    , m_width(desc.width)
    , m_height(desc.height)
    , m_rotation(desc.rotation)
    , m_alpha(desc.alpha)
    , m_z_order(desc.z_order)
    , m_pFontCache(pFontCache)
    , m_pIconCache(pIconCache)
    , m_pTextBrush(nullptr)
    , m_pOutlineBrush(nullptr)
    , m_pFmtTitle(nullptr)
    , m_pFmtValue(nullptr)
    , m_pBlackBrush(nullptr)
    , m_pSilhouette(nullptr)
{
}

LeanIndicator::~LeanIndicator() {
    DiscardDeviceResources();
}

bool LeanIndicator::CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) {
    DiscardDeviceResources();

    if (!pD2D || !pDWrite || !m_pFontCache) return false;

    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.text_color ? m_style.text_color : 0xFFFFFFFF), &m_pTextBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.0f, 0.0f, 1.0f), &m_pOutlineBrush); });

    const wchar_t* family = m_style.font_family[0] ? m_style.font_family : L"Arial";

    m_pFmtTitle = m_pFontCache->GetFormat(family, m_style.title_font_size > 0 ? m_style.title_font_size : 46.0f, DWRITE_FONT_WEIGHT_SEMI_BOLD);
    m_pFmtValue = m_pFontCache->GetFormat(family, m_style.value_font_size > 0 ? m_style.value_font_size : 42.0f, DWRITE_FONT_WEIGHT_BOLD);

    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.0f, 0.0f, 1.0f), &m_pBlackBrush); });
    if (m_style.ref_lean && SUCCEEDED(ProfileHudResource([&]() { return pD2D->CreateEffect(CLSID_D2D1ColorMatrix, &m_pSilhouette); }))) {
        D2D1_MATRIX_5X4_F m = D2D1::Matrix5x4F(0, 0, 0, 0,
                                               0, 0, 0, 0,
                                               0, 0, 0, 0,
                                               0, 0, 0, 1,
                                               0, 0, 0, 0);
        m_pSilhouette->SetValue(D2D1_COLORMATRIX_PROP_COLOR_MATRIX, m);
    }

    return (m_pTextBrush && m_pOutlineBrush && m_pFmtTitle && m_pFmtValue);
}

void LeanIndicator::DiscardDeviceResources() {
    if (m_pTextBrush) { m_pTextBrush->Release(); m_pTextBrush = nullptr; }
    if (m_pOutlineBrush) { m_pOutlineBrush->Release(); m_pOutlineBrush = nullptr; }
    m_pFmtTitle = nullptr;
    m_pFmtValue = nullptr;
    if (m_pBlackBrush) { m_pBlackBrush->Release(); m_pBlackBrush = nullptr; }
    if (m_pSilhouette) { m_pSilhouette->Release(); m_pSilhouette = nullptr; }
}

void LeanIndicator::Render(ID2D1DeviceContext* pD2D, const TelemFrameState& state) {
    if (!pD2D || !m_pTextBrush) return;

    float calib = m_style.calibration;
    float raw_roll = state.lean_roll_deg;
    float sensitivity = m_style.sensitivity > 0.0f ? m_style.sensitivity : 1.0f;
    float angle = (raw_roll + calib) * (m_style.invert_axis ? -1.0f : 1.0f) * sensitivity;
    float max_a = m_style.max_angle > 0.0f ? m_style.max_angle : 30.0f;
    angle = std::max(-max_a, std::min(max_a, angle));

    if (m_style.ref_lean) {
        RenderRef(pD2D, angle);
        return;
    }

    float outline_w = m_style.outline_width > 0.0f ? m_style.outline_width : 4.0f;
    float target_size = m_style.size_px > 0.0f ? m_style.size_px : 192.0f;

    // 1. Title at top (only if title is non-empty and show_label is true)
    bool has_title = (m_style.show_label && m_style.title[0] != L'\0');
    if (has_title && m_pFmtTitle) {
        float title_y = m_cy - (target_size * 0.5f) - 48.0f;
        D2D1_RECT_F titleRect = D2D1::RectF(m_cx - 250.0f, title_y - 10.0f, m_cx + 250.0f, title_y + 60.0f);
        FontCache::DrawTextOutlined(pD2D, m_style.title, m_pFmtTitle, titleRect, m_pTextBrush, m_pOutlineBrush, outline_w, DWRITE_TEXT_ALIGNMENT_CENTER);
    }

    // 2. Bike bitmap rotated around pivot (bottom center of bike)
    // Offset center slightly upwards if value is shown below
    float bike_cy = m_cy - (m_style.show_value ? 22.0f : 0.0f);
    ID2D1Bitmap* pBitmap = m_pIconCache ? m_pIconCache->GetIcon(pD2D, "rower_ico") : nullptr;
    if (pBitmap) {
        D2D1_SIZE_F bSize = pBitmap->GetSize();
        float scale = target_size / std::max(1.0f, std::max(bSize.width, bSize.height));
        float gw = bSize.width * scale;
        float gh = bSize.height * scale;

        float bike_x = m_cx - gw * 0.5f;
        float bike_y = bike_cy - gh * 0.5f;
        D2D1_POINT_2F pivot = D2D1::Point2F(m_cx, bike_y + gh);

        D2D1_MATRIX_3X2_F prior;
        pD2D->GetTransform(&prior);
        // Direct2D Rotation parameter is clockwise in degrees, matching physical bike roll
        D2D1_MATRIX_3X2_F rot = D2D1::Matrix3x2F::Rotation(angle, pivot);
        pD2D->SetTransform(rot * prior);

        // High contrast drop-shadow behind bike icon for dark road/forest scenes
        D2D1_RECT_F shadowRect = D2D1::RectF(bike_x + 3.0f, bike_y + 3.0f, bike_x + gw + 3.0f, bike_y + gh + 3.0f);
        pD2D->DrawBitmap(pBitmap, &shadowRect, 0.65f);

        D2D1_RECT_F bikeRect = D2D1::RectF(bike_x, bike_y, bike_x + gw, bike_y + gh);
        pD2D->DrawBitmap(pBitmap, &bikeRect, 1.0f);

        pD2D->SetTransform(prior);
    }

    // 3. Readout value below bike
    if (m_style.show_value && m_pFmtValue) {
        wchar_t wAngle[32];
        if (m_style.decimals > 0) {
            swprintf_s(wAngle, L"%+.*f\u00b0", (int)m_style.decimals, angle);
        } else {
            swprintf_s(wAngle, L"%+.0f\u00b0", angle);
        }
        float val_y = bike_cy + (target_size * 0.5f) + 14.0f;
        D2D1_RECT_F valRect = D2D1::RectF(m_cx - 200.0f, val_y - 5.0f, m_cx + 200.0f, val_y + 65.0f);
        FontCache::DrawTextOutlined(pD2D, wAngle, m_pFmtValue, valRect, m_pTextBrush, m_pOutlineBrush, outline_w, DWRITE_TEXT_ALIGNMENT_CENTER);
    }
}


// Reference contract (src/indicators/lean.py + effects.py v2): the icon is scaled to
// graphic_w x graphic_h, rotated about the pad centre (PIL transform with
// rad = -angle, i.e. counter-clockwise for positive angles), value text is
// anchored "ma" under the graphic, and the whole widget casts an unblurred
// shadow (alpha * opacity) shifted by (shadow_dx, shadow_dy).
void LeanIndicator::RenderRef(ID2D1DeviceContext* pD2D, float angle) {
    ID2D1Bitmap* pBitmap = m_pIconCache ? m_pIconCache->GetIcon(pD2D, "rower_ico") : nullptr;
    const float q_angle = std::round(angle * 10.0f) / 10.0f;   // lean.py caches patches per 0.1 deg

    wchar_t wAngle[32] = { 0 };
    if (m_style.show_value) swprintf_s(wAngle, L"%+.*f\u00b0", (int)m_style.decimals, angle);

    D2D1_MATRIX_3X2_F prior;
    pD2D->GetTransform(&prior);
    D2D1_MATRIX_3X2_F bikeXf = D2D1::Matrix3x2F::Identity();
    if (pBitmap) {
        D2D1_SIZE_F bs = pBitmap->GetSize();
        bikeXf = D2D1::Matrix3x2F::Scale(m_style.graphic_w / std::max(1.0f, bs.width), m_style.graphic_h / std::max(1.0f, bs.height))
               * D2D1::Matrix3x2F::Translation(m_style.graphic_left, m_style.graphic_top)
               * D2D1::Matrix3x2F::Rotation(-q_angle, D2D1::Point2F(m_style.pivot_x, m_style.pivot_y));
    }

    auto drawWidget = [&](bool shadow) {
        const D2D1_MATRIX_3X2_F off = shadow ? D2D1::Matrix3x2F::Translation(m_style.shadow_dx, m_style.shadow_dy)
                                             : D2D1::Matrix3x2F::Identity();
        if (pBitmap) {
            pD2D->SetTransform(bikeXf * off * prior);
            if (shadow && m_pSilhouette) {
                m_pSilhouette->SetInput(0, pBitmap);
                pD2D->DrawImage(m_pSilhouette, D2D1_INTERPOLATION_MODE_HIGH_QUALITY_CUBIC);
            } else if (!shadow) {
                pD2D->DrawBitmap(pBitmap, nullptr, 1.0f, D2D1_INTERPOLATION_MODE_HIGH_QUALITY_CUBIC);
            }
        }
        pD2D->SetTransform(off * prior);
        if (wAngle[0] && m_pFmtValue) {
            FontCache::DrawTextPil(pD2D, wAngle, m_pFmtValue, m_style.value_x, m_style.value_y, 'm', 'a',
                                   shadow ? (ID2D1Brush*)m_pBlackBrush : (ID2D1Brush*)m_pTextBrush,
                                   shadow ? (ID2D1Brush*)m_pBlackBrush : (ID2D1Brush*)m_pOutlineBrush,
                                   m_style.value_stroke);
        }
        pD2D->SetTransform(prior);
    };

    if (m_style.shadow_opacity > 0.0f && m_pBlackBrush) {
        // One layer so overlapping shadow parts do not compound (effects.py uses max()).
        ID2D1Layer* pLayer = nullptr;
        if (SUCCEEDED(ProfileHudResource([&]() { return pD2D->CreateLayer(nullptr, &pLayer); }))) {
            // Bounded layer (an infinite one allocates a full-frame intermediate).
            const float ext = std::max(m_style.graphic_w, m_style.graphic_h) * 1.5f + 64.0f;
            D2D1_RECT_F lb = D2D1::RectF(m_style.pivot_x - ext, m_style.pivot_y - ext * 1.5f,
                                         m_style.pivot_x + ext, m_style.pivot_y + ext);
            pD2D->PushLayer(D2D1::LayerParameters(lb, nullptr, D2D1_ANTIALIAS_MODE_PER_PRIMITIVE,
                                                  D2D1::IdentityMatrix(), m_style.shadow_opacity), pLayer);
            drawWidget(true);
            pD2D->PopLayer();
            pLayer->Release();
        }
    }
    drawWidget(false);
}
