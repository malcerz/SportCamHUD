#include "hud_profile_counters.h"
#include "gauge_indicator.h"
#include "diag_skip.h"
#include "../sc_h_nvenc_env.h"
#include <algorithm>
#include <cmath>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

GaugeIndicator::GaugeIndicator(const ScHIndicatorDesc& desc, FontCache* pFontCache)
    : m_key(desc.key)
    , m_style(desc.style.gauge)
    , m_cx(desc.x)
    , m_cy(desc.y)
    , m_width(desc.width)
    , m_height(desc.height)
    , m_rotation(desc.rotation)
    , m_alpha(desc.alpha)
    , m_z_order(desc.z_order)
    , m_pFontCache(pFontCache)
    , m_pDialBrush(nullptr)
    , m_pShadowBrush(nullptr)
    , m_pTickBrush(nullptr)
    , m_pTextBrush(nullptr)
    , m_pNeedleBrush(nullptr)
    , m_pOutlineBrush(nullptr)
    , m_pFmtGauge(nullptr)
    , m_pFmtValue(nullptr)
    , m_pFmtUnit(nullptr)
    , m_pRingBrush(nullptr)
    , m_pDialTickBrush(nullptr)
    , m_pHeadingBrush(nullptr)
    , m_pRefShadowBrush(nullptr)
    , m_pDialList(nullptr)
    , m_pDialRotate(nullptr)
    , m_pDialShadow(nullptr)
    , m_ext_shadow(desc.fx_opacity > 0.0f)
    , m_pSpeedDial(nullptr)
    , m_pSpeedShadowBrush(nullptr)
{
}

GaugeIndicator::~GaugeIndicator() {
    DiscardDeviceResources();
}

bool GaugeIndicator::CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) {
    DiscardDeviceResources();

    if (!pD2D || !pDWrite || !m_pFontCache) return false;

    // Brushes - high contrast for straight-alpha VideoProcessor blending
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(0.85f, 0.85f, 0.85f, 1.0f), &m_pDialBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.0f, 0.0f, 0.75f), &m_pShadowBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.tick_color ? m_style.tick_color : 0xFFF0F0F0), &m_pTickBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.text_color ? m_style.text_color : 0xFFFFFFFF), &m_pTextBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.needle_color ? m_style.needle_color : 0xFFFF0004), &m_pNeedleBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.0f, 0.0f, 1.0f), &m_pOutlineBrush); });

    const wchar_t* family = m_style.font_family[0] ? m_style.font_family : L"Arial";

    m_pFmtGauge = m_pFontCache->GetFormat(family, m_style.gauge_font_size > 0 ? m_style.gauge_font_size : 46.0f, DWRITE_FONT_WEIGHT_SEMI_BOLD);
    m_pFmtValue = m_pFontCache->GetFormat(family, m_style.value_font_size > 0 ? m_style.value_font_size : 68.0f, DWRITE_FONT_WEIGHT_BOLD);
    m_pFmtUnit = m_pFontCache->GetFormat(family, m_style.unit_font_size > 0 ? m_style.unit_font_size : 32.0f, DWRITE_FONT_WEIGHT_SEMI_BOLD);

    if (m_style.ref_compass) {
        ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.ring_color), &m_pRingBrush); });
        ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.dial_tick_color), &m_pDialTickBrush); });
        ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.heading_color ? m_style.heading_color : 0xFFFFFFFF), &m_pHeadingBrush); });
        ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.0f, 0.0f, std::round(m_style.shadow_opacity * 255.0f) / 255.0f), &m_pRefShadowBrush); });
        ProfileHudResource([&]() { return pD2D->CreateEffect(CLSID_D2D12DAffineTransform, &m_pDialRotate); });
        ProfileHudResource([&]() { return pD2D->CreateEffect(CLSID_D2D1Shadow, &m_pDialShadow); });
        if (m_pDialRotate) {
            m_pDialRotate->SetValue(D2D1_2DAFFINETRANSFORM_PROP_INTERPOLATION_MODE, D2D1_2DAFFINETRANSFORM_INTERPOLATION_MODE_CUBIC);
            m_pDialRotate->SetValue(D2D1_2DAFFINETRANSFORM_PROP_BORDER_MODE, D2D1_BORDER_MODE_SOFT);
        }
        if (m_pDialShadow && m_pDialRotate) {
            m_pDialShadow->SetInputEffect(0, m_pDialRotate);
            m_pDialShadow->SetValue(D2D1_SHADOW_PROP_BLUR_STANDARD_DEVIATION, std::max(0.0f, m_style.shadow_blur));
            m_pDialShadow->SetValue(D2D1_SHADOW_PROP_COLOR, D2D1::Vector4F(0.0f, 0.0f, 0.0f, m_style.shadow_opacity));
            m_pDialShadow->SetValue(D2D1_SHADOW_PROP_OPTIMIZATION, (UINT32)2);  // D2D1_SHADOW_OPTIMIZATION_QUALITY (missing in mingw headers)
        }
    }

    return (m_pDialBrush && m_pTickBrush && m_pTextBrush && m_pNeedleBrush && m_pOutlineBrush);
}

void GaugeIndicator::DiscardDeviceResources() {
    if (m_pDialBrush) { m_pDialBrush->Release(); m_pDialBrush = nullptr; }
    if (m_pShadowBrush) { m_pShadowBrush->Release(); m_pShadowBrush = nullptr; }
    if (m_pTickBrush) { m_pTickBrush->Release(); m_pTickBrush = nullptr; }
    if (m_pTextBrush) { m_pTextBrush->Release(); m_pTextBrush = nullptr; }
    if (m_pNeedleBrush) { m_pNeedleBrush->Release(); m_pNeedleBrush = nullptr; }
    if (m_pOutlineBrush) { m_pOutlineBrush->Release(); m_pOutlineBrush = nullptr; }
    m_pFmtGauge = nullptr;
    m_pFmtValue = nullptr;
    m_pFmtUnit = nullptr;
    if (m_pRingBrush) { m_pRingBrush->Release(); m_pRingBrush = nullptr; }
    if (m_pDialTickBrush) { m_pDialTickBrush->Release(); m_pDialTickBrush = nullptr; }
    if (m_pHeadingBrush) { m_pHeadingBrush->Release(); m_pHeadingBrush = nullptr; }
    if (m_pRefShadowBrush) { m_pRefShadowBrush->Release(); m_pRefShadowBrush = nullptr; }
    if (m_pDialShadow) { m_pDialShadow->Release(); m_pDialShadow = nullptr; }
    if (m_pDialRotate) { m_pDialRotate->Release(); m_pDialRotate = nullptr; }
    m_pDialInput = nullptr;
    if (m_pDialBitmap) { m_pDialBitmap->Release(); m_pDialBitmap = nullptr; }
    if (m_pDialList) { m_pDialList->Release(); m_pDialList = nullptr; }
    if (m_pSpeedDial) { m_pSpeedDial->Release(); m_pSpeedDial = nullptr; }
    if (m_pSpeedShadowBrush) { m_pSpeedShadowBrush->Release(); m_pSpeedShadowBrush = nullptr; }
    if (m_pMarkerBrush) { m_pMarkerBrush->Release(); m_pMarkerBrush = nullptr; }
    if (m_pMarkerEdgeBrush) { m_pMarkerEdgeBrush->Release(); m_pMarkerEdgeBrush = nullptr; }
}

void GaugeIndicator::Render(ID2D1DeviceContext* pD2D, const ScHFrameState& state) {
    if (m_key == "compass") {
        RenderCompass(pD2D, state);
        return;
    }
    if (!pD2D || !m_pTickBrush || !m_pNeedleBrush) return;
    if (m_style.ref_speed) {
        RenderSpeedRef(pD2D, state);
        return;
    }

    float radius = (m_width > 0.0f) ? (m_width / 2.4f) : 367.2f;
    float cx = m_cx;
    float cy = m_cy;

    float start_deg = m_style.start_deg > 0 ? m_style.start_deg : 180.0f;
    float sweep_deg = m_style.sweep_deg > 0 ? m_style.sweep_deg : 180.0f;
    float end_deg = start_deg + sweep_deg;

    int major_intervals = m_style.major_intervals > 0 ? m_style.major_intervals : 3;
    int sub_ticks = m_style.sub_ticks_count > 0 ? m_style.sub_ticks_count : 10;
    int total_ticks = m_style.ticks > 0 ? m_style.ticks : (major_intervals * sub_ticks);
    if (total_ticks <= 0) total_ticks = 60;

    float min_val = m_style.min_val;
    float max_val = m_style.max_val > min_val ? m_style.max_val : 30.0f;
    float outline_w = m_style.outline_width > 0 ? m_style.outline_width : 5.0f;

    float rad_ratio = radius / 367.2f;
    float maj_l = 51.8f * rad_ratio;
    float maj_w = std::max(3.0f, 10.0f * rad_ratio);
    float mid_l = 47.7f * rad_ratio;
    float mid_w = std::max(2.0f, 6.0f * rad_ratio);
    float min_l = 34.5f * rad_ratio;
    float min_w = std::max(1.0f, 3.0f * rad_ratio);

    // 1. Static: Ticks & Tick Numbers
    for (int i = 0; i <= total_ticks; ++i) {
        float deg = start_deg + (end_deg - start_deg) * ((float)i / (float)total_ticks);
        float rad = (float)(deg * M_PI / 180.0);
        float cos_a = std::cos(rad);
        float sin_a = std::sin(rad);

        bool is_major = (i % sub_ticks == 0);
        bool is_mid = (!is_major && sub_ticks % 2 == 0 && (i % (sub_ticks / 2) == 0));

        float tick_len = is_major ? maj_l : (is_mid ? mid_l : min_l);
        float tick_width = is_major ? maj_w : (is_mid ? mid_w : min_w);

        float r_in = radius - tick_len;
        float r_out = radius;

        D2D1_POINT_2F p1 = D2D1::Point2F(cx + cos_a * r_in, cy + sin_a * r_in);
        D2D1_POINT_2F p2 = D2D1::Point2F(cx + cos_a * r_out, cy + sin_a * r_out);

        // Shadow & tick line with thick high-contrast stroke for 4K parity
        if (!m_ext_shadow) {
            pD2D->DrawLine(D2D1::Point2F(p1.x, p1.y + 2.5f), D2D1::Point2F(p2.x, p2.y + 2.5f), m_pShadowBrush, tick_width + 4.0f);
        }
        pD2D->DrawLine(p1, p2, m_pTickBrush, tick_width);

        if (is_major && m_pFmtGauge) {
            float tick_val = min_val + (max_val - min_val) * ((float)i / (float)total_ticks);
            wchar_t wTick[32];
            swprintf_s(wTick, L"%.0f", tick_val);

            float text_r = radius - tick_len - (radius * 0.16f);
            float tx = cx + cos_a * text_r;
            float ty = cy + sin_a * text_r;

            D2D1_RECT_F textRect = D2D1::RectF(tx - 55.0f, ty - 30.0f, tx + 55.0f, ty + 30.0f);
            FontCache::DrawTextOutlined(pD2D, wTick, m_pFmtGauge, textRect, m_pTextBrush, m_pOutlineBrush, outline_w * 0.85f, DWRITE_TEXT_ALIGNMENT_CENTER);
        }
    }

    // 2. Dynamic: Needle (tapered triangular polygon matching Pillow gauge.py)
    const char* val_str = state.speed_str[0] ? state.speed_str : "--";
    bool has_valid_val = (val_str[0] && strcmp(val_str, "--") != 0);

    if (has_valid_val) {
        float raw_speed = state.speed_kmh;
        float span = max_val - min_val;
        if (span <= 0.001f) span = 1.0f;
        float norm_frac = std::max(0.0f, std::min(1.0f, (raw_speed - min_val) / span));

        float needle_deg = start_deg + (end_deg - start_deg) * norm_frac;
        float needle_rad = (float)(needle_deg * M_PI / 180.0);
        float cos_n = std::cos(needle_rad);
        float sin_n = std::sin(needle_rad);
        float pdx = -sin_n;
        float pdy = cos_n;

        float needle_len = radius * (m_style.needle_length > 0 ? m_style.needle_length : 1.0f);
        float needle_w = m_style.needle_width > 0 ? m_style.needle_width : 36.0f;
        float hw = needle_w * 0.5f;

        float needle_r_in = radius * 0.05f;
        float needle_r_out = needle_len;

        D2D1_POINT_2F base_pt = D2D1::Point2F(cx + cos_n * needle_r_in, cy + sin_n * needle_r_in);
        D2D1_POINT_2F tip_pt  = D2D1::Point2F(cx + cos_n * needle_r_out, cy + sin_n * needle_r_out);

        D2D1_POINT_2F p1 = D2D1::Point2F(base_pt.x + pdx * hw, base_pt.y + pdy * hw);
        D2D1_POINT_2F p2 = D2D1::Point2F(base_pt.x - pdx * hw, base_pt.y - pdy * hw);
        D2D1_POINT_2F p3 = tip_pt;

        ID2D1Factory* pFactory = nullptr;
        pD2D->GetFactory(&pFactory);
        if (pFactory) {
            ID2D1PathGeometry* pNeedleGeom = nullptr;
            if (SUCCEEDED(ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&pNeedleGeom); }))) {
                ID2D1GeometrySink* pSink = nullptr;
                if (SUCCEEDED(pNeedleGeom->Open(&pSink))) {
                    pSink->BeginFigure(p1, D2D1_FIGURE_BEGIN_FILLED);
                    pSink->AddLine(p2);
                    pSink->AddLine(p3);
                    pSink->EndFigure(D2D1_FIGURE_END_CLOSED);
                    pSink->Close();
                    pSink->Release();

                    // Needle shadow offset (3.0, 3.5)
                    D2D1_MATRIX_3X2_F prior;
                    pD2D->GetTransform(&prior);
                    if (!m_ext_shadow) {
                        pD2D->SetTransform(D2D1::Matrix3x2F::Translation(3.0f, 3.5f) * prior);
                        pD2D->FillGeometry(pNeedleGeom, m_pShadowBrush);
                        pD2D->SetTransform(prior);
                    }

                    // Needle core (gauge.py: no needle outline unless outline_enabled)
                    pD2D->FillGeometry(pNeedleGeom, m_pNeedleBrush);
                    if (!m_ext_shadow) pD2D->DrawGeometry(pNeedleGeom, m_pOutlineBrush, 2.0f);
                }
                pNeedleGeom->Release();
            }

            // Center hub circle omitted matching Pillow show_marker=False
        }
    }

    // 3. Dynamic: Center speed value & Unit inside dial
    wchar_t wSpeed[64] = { 0 };
    MultiByteToWideChar(CP_UTF8, 0, val_str, -1, wSpeed, 64);
    std::wstring fullDigitalText = wSpeed;
    const wchar_t* unit_str = m_style.unit[0] ? m_style.unit : L"";
    if (unit_str[0] && strcmp(val_str, "--") != 0 && fullDigitalText.find(unit_str) == std::wstring::npos) {
        fullDigitalText += L" ";
        fullDigitalText += unit_str;
    }

    if (m_pFmtValue) {
        float out_gauge_size = radius * 2.4f;
        float ox = m_style.text_offset_x * out_gauge_size;
        float oy = m_style.text_offset_y * out_gauge_size;
        float val_x = cx + ox;
        float val_y = cy + (radius * 0.15f) + oy + 8.0f;

        D2D1_RECT_F valRect = D2D1::RectF(val_x - 300.0f, val_y, val_x + 300.0f, val_y + (m_style.value_font_size > 0.0f ? m_style.value_font_size * 1.5f : 80.0f));
        FontCache::DrawTextOutlined(pD2D, fullDigitalText.c_str(), m_pFmtValue, valRect, m_pTextBrush, m_pOutlineBrush, outline_w * 0.9f, DWRITE_TEXT_ALIGNMENT_CENTER);
    }
}

void GaugeIndicator::RenderCompass(ID2D1DeviceContext* pD2D, const ScHFrameState& state) {
    if (!pD2D || !m_pTickBrush || !m_pNeedleBrush || !m_pTextBrush) return;
    if (m_style.ref_compass && m_pRingBrush && m_pDialTickBrush) {
        RenderCompassRef(pD2D, state);
        return;
    }

    D2D1_MATRIX_3X2_F priorTransform;
    pD2D->GetTransform(&priorTransform);

    float cx = m_cx;
    float cy = m_cy;
    float outline_w = (m_style.outline_width > 0.0f) ? m_style.outline_width : 4.0f;

    float heading = m_compass_valid ? m_compass_heading : 0.0f;
    while (heading < 0.0f) heading += 360.0f;
    while (heading >= 360.0f) heading -= 360.0f;

    // Pillow compass contract: img_size = size_px * 2.4, ring_r = size_px * 0.95
    float size_px = (m_width > 0.0f) ? (m_width / 2.4f) : 160.0f;
    float radius = size_px;
    float ring_r = radius * 0.95f;
    float ring_width = (m_style.needle_width > 0.0f) ? (m_style.needle_width * 0.42f) : 6.0f;

    // 1. Rotating Rose Dial (ring, ticks, cardinals)
    D2D1_MATRIX_3X2_F dialRot = D2D1::Matrix3x2F::Rotation(-heading, D2D1::Point2F(cx, cy));
    pD2D->SetTransform(dialRot * priorTransform);

    // Dial outer ring shadow + line
    D2D1_ELLIPSE ringEllipse = D2D1::Ellipse(D2D1::Point2F(cx, cy), ring_r, ring_r);
    if (m_pShadowBrush) {
        D2D1_ELLIPSE ringShadow = D2D1::Ellipse(D2D1::Point2F(cx, cy + 2.0f), ring_r, ring_r);
        pD2D->DrawEllipse(&ringShadow, m_pShadowBrush, ring_width + 2.0f);
    }
    pD2D->DrawEllipse(&ringEllipse, m_pTickBrush, ring_width);

    // Ticks: major every 45 deg, minor every 9 deg
    for (int deg_i = 0; deg_i < 360; deg_i += 9) {
        bool is_major = (deg_i % 45 == 0);
        float rad = (float)((deg_i - 90) * M_PI / 180.0);
        float cos_a = std::cos(rad);
        float sin_a = std::sin(rad);

        float tick_len = is_major ? (radius * 0.16f) : (radius * 0.08f);
        float tick_w = is_major ? 3.5f : 1.8f;
        float r_out = ring_r - ring_width * 0.5f;
        float r_in = r_out - tick_len;

        D2D1_POINT_2F p1 = D2D1::Point2F(cx + cos_a * r_in, cy + sin_a * r_in);
        D2D1_POINT_2F p2 = D2D1::Point2F(cx + cos_a * r_out, cy + sin_a * r_out);

        if (m_pShadowBrush) {
            pD2D->DrawLine(D2D1::Point2F(p1.x, p1.y + 1.5f), D2D1::Point2F(p2.x, p2.y + 1.5f), m_pShadowBrush, tick_w + 1.5f);
        }
        pD2D->DrawLine(p1, p2, m_pTickBrush, tick_w);
    }

    // Cardinals N, E, S, W
    if (m_pFmtGauge) {
        float label_r = ring_r - radius * 0.26f;
        const struct { int deg; const wchar_t* txt; } cardinals[] = {
            { 0, L"N" },
            { 90, L"E" },
            { 180, L"S" },
            { 270, L"W" }
        };
        for (const auto& card : cardinals) {
            float rad = (float)((card.deg - 90) * M_PI / 180.0);
            float tx = cx + std::cos(rad) * label_r;
            float ty = cy + std::sin(rad) * label_r;
            D2D1_RECT_F r = D2D1::RectF(tx - 30.0f, ty - 20.0f, tx + 30.0f, ty + 20.0f);
            FontCache::DrawTextOutlined(pD2D, card.txt, m_pFmtGauge, r, m_pTextBrush, m_pOutlineBrush, outline_w * 0.8f, DWRITE_TEXT_ALIGNMENT_CENTER);
        }
    }

    // 2. Restore transform for static needle & digital heading text
    pD2D->SetTransform(priorTransform);

    float needle_tip_len = radius * (m_style.needle_length > 0.0f ? m_style.needle_length : 0.75f);
    float needle_base_r = std::max(4.0f, radius * 0.12f);
    float half_w = (m_style.needle_width > 0.0f ? m_style.needle_width : 14.0f) * 0.5f;

    ID2D1Factory* pFactory = nullptr;
    pD2D->GetFactory(&pFactory);
    if (pFactory) {
        ID2D1PathGeometry* pNeedleGeom = nullptr;
        if (SUCCEEDED(ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&pNeedleGeom); }))) {
            ID2D1GeometrySink* pSink = nullptr;
            if (SUCCEEDED(pNeedleGeom->Open(&pSink))) {
                pSink->BeginFigure(D2D1::Point2F(cx, cy - needle_tip_len), D2D1_FIGURE_BEGIN_FILLED);
                pSink->AddLine(D2D1::Point2F(cx + half_w, cy - needle_base_r));
                pSink->AddLine(D2D1::Point2F(cx - half_w, cy - needle_base_r));
                pSink->EndFigure(D2D1_FIGURE_END_CLOSED);
                pSink->Close();
                pSink->Release();

                if (m_pShadowBrush) {
                    D2D1_MATRIX_3X2_F shadTrans = D2D1::Matrix3x2F::Translation(0.0f, 2.5f) * priorTransform;
                    pD2D->SetTransform(shadTrans);
                    pD2D->FillGeometry(pNeedleGeom, m_pShadowBrush);
                    pD2D->SetTransform(priorTransform);
                }

                if (m_pOutlineBrush && outline_w > 0.5f) {
                    pD2D->DrawGeometry(pNeedleGeom, m_pOutlineBrush, outline_w);
                }
                pD2D->FillGeometry(pNeedleGeom, m_pNeedleBrush);
            }
            pNeedleGeom->Release();
        }
    }

    // Center hub circle
    D2D1_ELLIPSE hub = D2D1::Ellipse(D2D1::Point2F(cx, cy), needle_base_r, needle_base_r);
    if (m_pOutlineBrush && outline_w > 0.5f) {
        pD2D->DrawEllipse(&hub, m_pOutlineBrush, outline_w);
    }
    pD2D->FillEllipse(&hub, m_pNeedleBrush);

    // 3. Digital Heading Text (e.g. "045°" or "--°") below center
    wchar_t wHeading[32];
    if (m_compass_valid) {
        swprintf_s(wHeading, L"%03d\x00B0", (int)std::round(heading) % 360);
    } else {
        wcscpy_s(wHeading, L"--\x00B0");
    }

    if (m_pFmtUnit) {
        float text_y = cy + radius * 0.36f;
        D2D1_RECT_F textRect = D2D1::RectF(cx - 100.0f, text_y, cx + 100.0f, text_y + 50.0f);
        FontCache::DrawTextOutlined(pD2D, wHeading, m_pFmtUnit, textRect, m_pTextBrush, m_pOutlineBrush, outline_w, DWRITE_TEXT_ALIGNMENT_CENTER);
    }
}


// ---------------------------------------------------------------------------
// Compass with the CPU/Intel reference contract (src/indicators/gauge.py,
// _render_compass_indicator, ss=1). Coordinates follow PIL: the dial raster is
// out x out px with its centre on pixel out//2; polygons are sampled at pixel
// centres (+0.5 in D2D), text is placed on pixel corners.
// ---------------------------------------------------------------------------
void GaugeIndicator::RenderCompassRef(ID2D1DeviceContext* pD2D, const ScHFrameState& state) {
    const float out = std::round(m_width);
    const float c_img = std::floor(out * 0.5f);          // dial centre pixel index
    const float paste_x = m_cx - 0.5f - c_img;            // raster top-left on the canvas
    const float paste_y = m_cy - 0.5f - c_img;
    const float ring_r = m_style.ring_r;
    const float ring_w = std::max(1.0f, m_style.ring_width);
    const bool has_heading = m_compass_valid != 0;
    float heading = has_heading ? m_compass_heading : 0.0f;
    heading = std::fmod(heading, 360.0f);
    if (heading < 0.0f) heading += 360.0f;

    D2D1_MATRIX_3X2_F prior;
    pD2D->GetTransform(&prior);

    // 1. Static dial (ring, ticks, cardinals at heading 0), recorded once.
    if (!m_pDialList) {
        ID2D1CommandList* pList = nullptr;
        if (SUCCEEDED(ProfileHudResource([&]() { return pD2D->CreateCommandList(&pList); }))) {
            ID2D1Image* pOldTarget = nullptr;
            pD2D->GetTarget(&pOldTarget);
            D2D1_ANTIALIAS_MODE oldAa = pD2D->GetAntialiasMode();
            pD2D->SetTarget(pList);
            pD2D->SetTransform(D2D1::Matrix3x2F::Identity());
            const float cc = c_img + 0.5f;  // pixel-centre coordinates of the dial centre

            // PIL draws ring/tick polygons without anti-aliasing.
            pD2D->SetAntialiasMode(D2D1_ANTIALIAS_MODE_ALIASED);
            // PIL ellipse outline: band of width w inside the bbox (cx-r .. cx+r, inclusive).
            D2D1_ELLIPSE ring = D2D1::Ellipse(D2D1::Point2F(cc, cc), ring_r + 0.5f - ring_w * 0.5f, ring_r + 0.5f - ring_w * 0.5f);
            pD2D->DrawEllipse(&ring, m_pRingBrush, ring_w);

            ID2D1Factory* pFactory = nullptr;
            pD2D->GetFactory(&pFactory);
            const float step = m_style.tick_step_deg > 0.0f ? m_style.tick_step_deg : 15.0f;
            const int per_major = std::max(1, (int)m_style.ticks_per_major);
            const int count = (int)std::floor(360.0f / step + 1e-6f);
            for (int i = 0; i < count && pFactory; ++i) {
                const float deg = i * step;
                if (deg >= 360.0f - 1e-6f) break;
                const bool major = (i % per_major) == 0;
                const double a = (deg - 90.0) * M_PI / 180.0;
                const float ca = (float)std::cos(a), sa = (float)std::sin(a);
                const float len = major ? m_style.tick_len_major : m_style.tick_len_minor;
                const float r_out = ring_r - ring_w;
                const float r_in = r_out - len;
                const float hw = (major ? m_style.tick_w_major : m_style.tick_w_minor) * 0.5f;
                const float pdx = -sa, pdy = ca;
                const float x1 = cc + ca * r_in, y1 = cc + sa * r_in;
                const float x2 = cc + ca * r_out, y2 = cc + sa * r_out;
                ID2D1PathGeometry* pPoly = nullptr;
                if (SUCCEEDED(ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&pPoly); }))) {
                    ID2D1GeometrySink* pSink = nullptr;
                    if (SUCCEEDED(pPoly->Open(&pSink))) {
                        pSink->BeginFigure(D2D1::Point2F(x1 + pdx * hw, y1 + pdy * hw), D2D1_FIGURE_BEGIN_FILLED);
                        pSink->AddLine(D2D1::Point2F(x1 - pdx * hw, y1 - pdy * hw));
                        pSink->AddLine(D2D1::Point2F(x2 - pdx * hw, y2 - pdy * hw));
                        pSink->AddLine(D2D1::Point2F(x2 + pdx * hw, y2 + pdy * hw));
                        pSink->EndFigure(D2D1_FIGURE_END_CLOSED);
                        pSink->Close();
                        pSink->Release();
                        pD2D->FillGeometry(pPoly, m_pDialTickBrush);
                    }
                    pPoly->Release();
                }
            }
            if (pFactory) pFactory->Release();
            pD2D->SetAntialiasMode(D2D1_ANTIALIAS_MODE_PER_PRIMITIVE);

            if (m_style.show_cardinals && m_pFmtGauge) {
                const struct { int deg; const wchar_t* txt; } cards[] = { { 0, L"N" }, { 90, L"E" }, { 180, L"S" }, { 270, L"W" } };
                for (const auto& cd : cards) {
                    const double a = (cd.deg - 90.0) * M_PI / 180.0;
                    const float tx = c_img + (float)std::cos(a) * m_style.label_radius;
                    const float ty = c_img + (float)std::sin(a) * m_style.label_radius;
                    FontCache::DrawTextPil(pD2D, cd.txt, m_pFmtGauge, tx, ty, 'm', 'm', m_pTextBrush, m_pOutlineBrush, m_style.cardinal_stroke);
                }
            }
            pD2D->SetAntialiasMode(oldAa);
            pD2D->SetTarget(pOldTarget);
            if (pOldTarget) pOldTarget->Release();
            pD2D->SetTransform(prior);
            if (SUCCEEDED(pList->Close())) {
                m_pDialList = pList;
                if (m_pDialRotate) m_pDialRotate->SetInput(0, m_pDialList);
                m_pDialInput = m_pDialList;
            } else {
                pList->Release();
            }
        }
    }

    // 1b. The dial list is static, but as an effect input it is played back (glyph outlines re-tessellated) for the
    // shadow AND the dial every frame. Rasterise it once into an out x out bitmap at the same pixel grid (the list
    // is recorded in raster coordinates 0..out) and feed the bitmap to the rotation effect instead.
    // Production default (approved 2026-11-06): ~-0.38 ms CPU/frame; differs from the command-list input only by
    // anti-aliasing on the dial edges (max_diff 3/255, Raporty/RAPORT_NVIDIA_COMPASS_SEGBAR_PRODUCTION_DEPLOYMENT.md).
    // SC_H_NVIDIA_COMPASS_DIAL_BITMAP=0 restores the command-list input (diagnostics). The bitmap lives in this
    // indicator object: released in DiscardDeviceResources(), rebuilt for every new layout/device/indicator.
    if (m_pDialList && m_pDialRotate && !m_pDialBitmap) {
        static const std::string dial_mode = sc_h_nvenc_env("SC_H_NVIDIA_COMPASS_DIAL_BITMAP", "TELEM_NVIDIA_COMPASS_DIAL_BITMAP").value_or("");
        ID2D1Image* pOldTarget = nullptr;
        pD2D->GetTarget(&pOldTarget);
        ID2D1Bitmap* pTargetBitmap = nullptr;
        const bool bitmap_target = pOldTarget && SUCCEEDED(pOldTarget->QueryInterface(__uuidof(ID2D1Bitmap), (void**)&pTargetBitmap)) && pTargetBitmap;
        if (pTargetBitmap) pTargetBitmap->Release();
        const UINT32 n = (UINT32)out;
        if ((dial_mode.empty() || dial_mode[0] != '0') && bitmap_target && n > 0) {
            D2D1_BITMAP_PROPERTIES1 bp = D2D1::BitmapProperties1(D2D1_BITMAP_OPTIONS_TARGET,
                D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED));
            ID2D1Bitmap1* pBmp = nullptr;
            if (SUCCEEDED(ProfileHudResource([&]() { return pD2D->CreateBitmap(D2D1::SizeU(n, n), nullptr, 0, &bp, &pBmp); })) && pBmp) {
                NoteHudStaticRebuild();
                D2D1_ANTIALIAS_MODE oldAa = pD2D->GetAntialiasMode();
                pD2D->SetTarget(pBmp);
                pD2D->SetTransform(D2D1::Matrix3x2F::Identity());
                pD2D->Clear(D2D1::ColorF(0.0f, 0.0f, 0.0f, 0.0f));
                pD2D->DrawImage(m_pDialList);
                pD2D->SetAntialiasMode(oldAa);
                pD2D->SetTarget(pOldTarget);
                pD2D->SetTransform(prior);
                m_pDialBitmap = pBmp;
            }
        }
        if (pOldTarget) pOldTarget->Release();
    }

    // 2. Rotated dial (+ blurred drop shadow), rotation about ((out-1)/2, (out-1)/2) pixel centre.
    const float dial_deg = m_style.rose_mode ? heading : 0.0f;
    if (m_pDialList && m_pDialRotate && !DiagSkip('D')) {
        // Unrotated dial (no heading / heading exactly 0): the command list keeps the reference raster exactly
        // (the bitmap input flips single aliased ring pixels there); rotated dial: the pre-rasterised bitmap.
        ID2D1Image* want = (m_pDialBitmap && dial_deg != 0.0f) ? (ID2D1Image*)m_pDialBitmap : (ID2D1Image*)m_pDialList;
        if (want != m_pDialInput) {
            m_pDialRotate->SetInput(0, want);
            m_pDialInput = want;
        }
        const float pc = (out - 1.0f) * 0.5f + 0.5f;
        // cv2.getRotationMatrix2D(+angle) turns counter-clockwise on screen.
        D2D1_MATRIX_3X2_F rot = D2D1::Matrix3x2F::Rotation(-dial_deg, D2D1::Point2F(pc, pc));
        m_pDialRotate->SetValue(D2D1_2DAFFINETRANSFORM_PROP_TRANSFORM_MATRIX, rot);
        if (m_style.shadow_opacity > 0.0f && m_pDialShadow && !DiagSkip('S')) {
            pD2D->DrawImage(m_pDialShadow, D2D1::Point2F(paste_x + m_style.shadow_dx, paste_y + m_style.shadow_dy));
        }
        pD2D->DrawImage(m_pDialRotate, D2D1::Point2F(paste_x, paste_y));
    }

    // 3. Needle: fixed at 12 o'clock in rose mode, rotating in needle mode.
    if ((has_heading || m_style.rose_mode) && !DiagSkip('N')) {
        const float needle_deg = m_style.rose_mode ? 0.0f : heading;
        const double a = (needle_deg - 90.0) * M_PI / 180.0;
        const float ca = (float)std::cos(a), sa = (float)std::sin(a);
        const float cxp = m_cx, cyp = m_cy;      // centre pixel, pixel-centre coordinates
        const float px = -sa, py = ca;
        const float hw = m_style.needle_half_w;
        const float tip_x = cxp + ca * m_style.needle_tip, tip_y = cyp + sa * m_style.needle_tip;
        const float bx = cxp + ca * m_style.needle_base, by = cyp + sa * m_style.needle_base;
        const float mr = m_style.marker_r;

        ID2D1Factory* pFactory = nullptr;
        pD2D->GetFactory(&pFactory);
        ID2D1PathGeometry* pNeedle = nullptr;
        if (pFactory && SUCCEEDED(ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&pNeedle); }))) {
            ID2D1GeometrySink* pSink = nullptr;
            if (SUCCEEDED(pNeedle->Open(&pSink))) {
                pSink->BeginFigure(D2D1::Point2F(bx + px * hw, by + py * hw), D2D1_FIGURE_BEGIN_FILLED);
                pSink->AddLine(D2D1::Point2F(bx - px * hw, by - py * hw));
                pSink->AddLine(D2D1::Point2F(tip_x, tip_y));
                pSink->EndFigure(D2D1_FIGURE_END_CLOSED);
                pSink->Close();
                pSink->Release();
                // PIL ellipse bbox (c-r .. c+r inclusive) -> radius r + 0.5 around the pixel centre.
                D2D1_ELLIPSE hub = D2D1::Ellipse(D2D1::Point2F(cxp, cyp), mr + 0.5f, mr + 0.5f);
                if (m_style.shadow_opacity > 0.0f && m_pRefShadowBrush) {
                    pD2D->SetTransform(D2D1::Matrix3x2F::Translation(m_style.shadow_dx, m_style.shadow_dy) * prior);
                    pD2D->FillGeometry(pNeedle, m_pRefShadowBrush);
                    pD2D->FillEllipse(&hub, m_pRefShadowBrush);
                    pD2D->SetTransform(prior);
                }
                pD2D->FillGeometry(pNeedle, m_pNeedleBrush);
                pD2D->FillEllipse(&hub, m_pNeedleBrush);
                // outline=(ring_rgb, 255), width=1: outermost pixel ring of the disc
                float oldOp = m_pRingBrush->GetOpacity();
                m_pRingBrush->SetOpacity(1.0f);
                D2D1_COLOR_F rc = m_pRingBrush->GetColor();
                ID2D1SolidColorBrush* pHubLine = nullptr;
                ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(rc.r, rc.g, rc.b, 1.0f), &pHubLine); });
                if (pHubLine) {
                    D2D1_ELLIPSE edge = D2D1::Ellipse(D2D1::Point2F(cxp, cyp), mr, mr);
                    pD2D->DrawEllipse(&edge, pHubLine, 1.0f);
                    pHubLine->Release();
                }
                m_pRingBrush->SetOpacity(oldOp);
            }
            pNeedle->Release();
        }
        if (pFactory) pFactory->Release();
    }

    // 4. Heading text below the centre: shadow copy, then stroked text (anchor "mm").
    if (m_style.show_heading && m_pFmtUnit && !DiagSkip('H')) {
        wchar_t wHeading[32];
        if (has_heading) swprintf_s(wHeading, L"%03d\x00B0", (int)std::lround(heading) % 360);
        else wcscpy_s(wHeading, L"--\x00B0");
        const float tx = m_cx - 0.5f;
        const float ty = m_cy - 0.5f + m_style.heading_dy;
        if (m_style.shadow_opacity > 0.0f && m_pRefShadowBrush) {
            FontCache::DrawTextPil(pD2D, wHeading, m_pFmtUnit, tx + m_style.shadow_dx, ty + m_style.shadow_dy, 'm', 'm',
                                   m_pRefShadowBrush, nullptr, 0.0f);
        }
        FontCache::DrawTextPil(pD2D, wHeading, m_pFmtUnit, tx, ty, 'm', 'm',
                               m_pHeadingBrush ? (ID2D1Brush*)m_pHeadingBrush : (ID2D1Brush*)m_pTextBrush,
                               m_pOutlineBrush, m_style.heading_stroke);
    }
}


// ---------------------------------------------------------------------------
// Speed gauge with the CPU/Intel reference contract (gauge.py,
// _render_gauge_indicator). The static dial (ticks, scale numbers and the
// blurred dial shadow trail) is rasterised once into a bitmap; every frame only
// draws that bitmap, the needle (with its own sharp shadow trail) and the value.
// Supersampled coordinates v map to output px as (v + 0.5) / ss for polygons and
// v / ss for text, matching PIL drawing at ss followed by a LANCZOS downscale.
// ---------------------------------------------------------------------------
void GaugeIndicator::RenderSpeedRef(ID2D1DeviceContext* pD2D, const ScHFrameState& state) {
    const float ss = std::max(1.0f, m_style.ss);
    const float out = std::round(m_width);
    const float img_ss = std::floor(m_style.radius_ss * 2.4f);
    const float c_ss = std::floor(img_ss * 0.5f);
    const float start_deg = m_style.start_deg > 0 ? m_style.start_deg : 180.0f;
    const float sweep_deg = m_style.sweep_deg > 0 ? m_style.sweep_deg : 180.0f;
    const int sub = std::max(1, (int)m_style.sub_ticks_count);
    const int total = std::max(1, (int)m_style.ticks);
    const float min_val = m_style.min_val;
    const float max_val = m_style.max_val > min_val ? m_style.max_val : min_val + 10.0f;

    D2D1_MATRIX_3X2_F prior;
    pD2D->GetTransform(&prior);

    if (!m_pSpeedShadowBrush) ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(0, 0, 0, 1.0f), &m_pSpeedShadowBrush); });

    if (!m_pSpeedDial) {
        NoteHudStaticRebuild();
        const UINT32 n = (UINT32)out;
        D2D1_BITMAP_PROPERTIES1 bp = D2D1::BitmapProperties1(D2D1_BITMAP_OPTIONS_TARGET,
            D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED));
        ID2D1Bitmap1* pArt = nullptr;
        ID2D1Bitmap1* pDial = nullptr;
        if (SUCCEEDED(ProfileHudResource([&]() { return pD2D->CreateBitmap(D2D1::SizeU(n, n), nullptr, 0, &bp, &pArt); })) &&
            SUCCEEDED(ProfileHudResource([&]() { return pD2D->CreateBitmap(D2D1::SizeU(n, n), nullptr, 0, &bp, &pDial); }))) {
            ID2D1Image* pTarget = nullptr;
            pD2D->GetTarget(&pTarget);

            // (a) ticks + scale numbers
            pD2D->SetTarget(pArt);
            pD2D->SetTransform(D2D1::Matrix3x2F::Identity());
            pD2D->Clear(D2D1::ColorF(0, 0, 0, 0));
            ID2D1Factory* pFactory = nullptr;
            pD2D->GetFactory(&pFactory);
            ID2D1SolidColorBrush* pTick = nullptr;
            ID2D1SolidColorBrush* pNum = nullptr;
            ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(240 / 255.0f, 240 / 255.0f, 240 / 255.0f, 1.0f), &pTick); });
            ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(1.0f, 1.0f, 1.0f, 240 / 255.0f), &pNum); });
            auto P = [&](float vx, float vy) { return D2D1::Point2F((vx + 0.5f) / ss, (vy + 0.5f) / ss); };
            for (int i = 0; i <= total && pFactory && pTick; ++i) {
                const double a = (start_deg + sweep_deg * (double)i / total) * M_PI / 180.0;
                const float ca = (float)std::cos(a), sa = (float)std::sin(a);
                const bool major = (i % sub) == 0;
                const bool mid = !major && (sub % 2 == 0) && (i % (sub / 2) == 0);
                const float len = major ? m_style.maj_len_ss : (mid ? m_style.mid_len_ss : m_style.min_len_ss);
                const float hw = (major ? m_style.maj_w_ss : (mid ? m_style.mid_w_ss : m_style.min_w_ss)) * 0.5f;
                const float r_out = m_style.radius_ss, r_in = m_style.radius_ss - len;
                const float x1 = c_ss + ca * r_in, y1 = c_ss + sa * r_in, x2 = c_ss + ca * r_out, y2 = c_ss + sa * r_out;
                const float pdx = -sa, pdy = ca;
                ID2D1PathGeometry* pPoly = nullptr;
                if (SUCCEEDED(ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&pPoly); }))) {
                    ID2D1GeometrySink* pSink = nullptr;
                    if (SUCCEEDED(pPoly->Open(&pSink))) {
                        pSink->BeginFigure(P(x1 + pdx * hw, y1 + pdy * hw), D2D1_FIGURE_BEGIN_FILLED);
                        pSink->AddLine(P(x1 - pdx * hw, y1 - pdy * hw));
                        pSink->AddLine(P(x2 - pdx * hw, y2 - pdy * hw));
                        pSink->AddLine(P(x2 + pdx * hw, y2 + pdy * hw));
                        pSink->EndFigure(D2D1_FIGURE_END_CLOSED);
                        pSink->Close();
                        pSink->Release();
                        pD2D->FillGeometry(pPoly, pTick);
                    }
                    pPoly->Release();
                }
                if (major && m_pFmtGauge && pNum) {
                    const float tv = min_val + (max_val - min_val) * ((float)i / total);
                    wchar_t w[32];
                    swprintf_s(w, L"%.0f", tv);
                    const float tr = m_style.radius_ss - len - m_style.radius_ss * 0.16f;
                    FontCache::DrawTextPil(pD2D, w, m_pFmtGauge, (c_ss + ca * tr) / ss, (c_ss + sa * tr) / ss, 'm', 'm',
                                           pNum, m_pOutlineBrush, m_style.label_stroke_ss / ss, nullptr, 1.0f);
                }
            }
            if (pTick) pTick->Release();
            if (pNum) pNum->Release();

            // (b) dial = shadow trail of (a) (max over steps, * opacity) + (a)
            pD2D->SetTarget(pDial);
            pD2D->Clear(D2D1::ColorF(0, 0, 0, 0));
            if (m_style.speed_shadow_opacity > 0.0f) {
                const int steps = (m_style.dial_s_len_ss > 0.0f) ? std::max(1, std::min(30, (int)m_style.dial_s_len_ss)) : 0;
                ID2D1Layer* pLayer = nullptr;
                if (SUCCEEDED(ProfileHudResource([&]() { return pD2D->CreateLayer(nullptr, &pLayer); }))) {
                    pD2D->PushLayer(D2D1::LayerParameters(D2D1::RectF(0, 0, out, out), nullptr, D2D1_ANTIALIAS_MODE_PER_PRIMITIVE,
                                                          D2D1::IdentityMatrix(), m_style.speed_shadow_opacity), pLayer);
                    pD2D->SetPrimitiveBlend((D2D1_PRIMITIVE_BLEND)4);  // D2D1_PRIMITIVE_BLEND_MAX
                    for (int k = 0; k <= steps; ++k) {
                        const float f = steps ? (float)k / steps : 0.0f;
                        const float w = std::max(0.0f, 1.0f - m_style.shadow_fade * f);
                        const float off = std::round(m_style.dial_s_dist_ss + f * m_style.dial_s_len_ss) / ss;   // 45 deg
                        ID2D1Effect* pSh = nullptr;
                        if (w > 0.0f && SUCCEEDED(ProfileHudResource([&]() { return pD2D->CreateEffect(CLSID_D2D1Shadow, &pSh); }))) {
                            pSh->SetInput(0, pArt);
                            pSh->SetValue(D2D1_SHADOW_PROP_BLUR_STANDARD_DEVIATION, m_style.dial_blur_ss / ss);
                            pSh->SetValue(D2D1_SHADOW_PROP_COLOR, D2D1::Vector4F(0, 0, 0, w));
                            pD2D->DrawImage(pSh, D2D1::Point2F(off, off));
                            pSh->Release();
                        }
                    }
                    pD2D->SetPrimitiveBlend(D2D1_PRIMITIVE_BLEND_SOURCE_OVER);
                    pD2D->PopLayer();
                    pLayer->Release();
                }
            }
            pD2D->DrawBitmap(pArt);
            pD2D->SetTarget(pTarget);
            if (pTarget) pTarget->Release();
            pD2D->SetTransform(prior);
            if (pFactory) pFactory->Release();
            m_pSpeedDial = pDial;
            pDial = nullptr;
        }
        if (pArt) pArt->Release();
        if (pDial) pDial->Release();
    }

    // 1. Static dial
    if (m_pSpeedDial) {
        D2D1_RECT_F dst = D2D1::RectF(m_style.tile_x, m_style.tile_y, m_style.tile_x + out, m_style.tile_y + out);
        pD2D->DrawBitmap(m_pSpeedDial, &dst, 1.0f, D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR);
    }

    // 2. Needle (output px; cv2.fillPoly sub-pixel AA -> pixel centres at +0.5)
    const char* val_str = state.speed_str[0] ? state.speed_str : "--";
    const bool has_val = strcmp(val_str, "--") != 0;
    const float c_out = std::floor(out * 0.5f);
    if (has_val) {
        const float frac = std::max(0.0f, std::min(1.0f, (state.speed_kmh - min_val) / (max_val - min_val)));
        const double ang = (start_deg + sweep_deg * frac) * M_PI / 180.0;
        const float ca = (float)std::cos(ang), sa = (float)std::sin(ang);
        const float pdx = -sa, pdy = ca;
        // Pillow style: cv2.fillPoly(LINE_AA) also draws the anti-aliased contour line, so the needle is wider and
        // longer than its polygon by a soft raster pixel on every side.  Measured on the reference raster the solid
        // equivalent is 0.6 px per side (equal opaque needle area; 0 px is 12 % too thin, 1 px 8 % too thick).
        // It is a property of the rasteriser in output pixels, not of the canvas size.
        const float grow = m_pil_needle ? 0.6f : 0.0f;
        const float hw = m_style.needle_width * 0.5f + grow;
        const float ox = m_style.tile_x + 0.5f, oy = m_style.tile_y + 0.5f;
        const float r_tip = m_style.needle_r_out + grow, r_base = m_style.needle_r_in - grow;
        const float tipx = c_out + ca * r_tip, tipy = c_out + sa * r_tip;
        const float bx = c_out + ca * r_base, by = c_out + sa * r_base;
        ID2D1Factory* pFactory = nullptr;
        pD2D->GetFactory(&pFactory);
        ID2D1PathGeometry* pNeedle = nullptr;
        if (pFactory && SUCCEEDED(ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&pNeedle); }))) {
            ID2D1GeometrySink* pSink = nullptr;
            if (SUCCEEDED(pNeedle->Open(&pSink))) {
                pSink->BeginFigure(D2D1::Point2F(ox + bx + pdx * hw, oy + by + pdy * hw), D2D1_FIGURE_BEGIN_FILLED);
                pSink->AddLine(D2D1::Point2F(ox + bx - pdx * hw, oy + by - pdy * hw));
                if (m_pil_needle && m_pil_tip_w > 0.0f) {
                    // gauge.py needle_tip_width > 0: trapezoid (base width -> tip width), same point order
                    const float thw = m_pil_tip_w * 0.5f + grow;
                    pSink->AddLine(D2D1::Point2F(ox + tipx - pdx * thw, oy + tipy - pdy * thw));
                    pSink->AddLine(D2D1::Point2F(ox + tipx + pdx * thw, oy + tipy + pdy * thw));
                } else {
                    pSink->AddLine(D2D1::Point2F(ox + tipx, oy + tipy));
                }
                pSink->EndFigure(D2D1_FIGURE_END_CLOSED);
                pSink->Close();
                pSink->Release();
                if (m_style.speed_shadow_opacity > 0.0f && m_pSpeedShadowBrush) {
                    // Steps far -> near; cv2 AA fill replaces toward each step alpha (no accumulation).
                    const int steps = (m_style.needle_s_len > 0.0f) ? std::max(1, (int)std::lround(m_style.needle_s_len)) : 0;
                    for (int k = steps; k >= 0; --k) {
                        const float f = (m_style.needle_s_len > 0.0f && steps) ? (float)k / steps : 0.0f;
                        const float reach = m_style.needle_s_dist + m_style.needle_s_len * f;
                        const float off = std::round(0.70710678f * reach * 16.0f) / 16.0f;
                        const float w = std::max(0.0f, 1.0f - m_style.shadow_fade * f) * m_style.speed_shadow_opacity;
                        m_pSpeedShadowBrush->SetOpacity(std::round(w * 255.0f) / 255.0f);
                        pD2D->SetTransform(D2D1::Matrix3x2F::Translation(off, off) * prior);
                        pD2D->FillGeometry(pNeedle, m_pSpeedShadowBrush);
                    }
                    pD2D->SetTransform(prior);
                }
                pD2D->FillGeometry(pNeedle, m_pNeedleBrush);
            }
            pNeedle->Release();
        }
        if (pFactory) pFactory->Release();
    }

    // 2b. Centre marker (gauge.py show_marker): drawn after the needle, also without a value, no shadow.
    // PIL draws ellipse [c-r, c+r] at 4x and downsamples: centre c + 1/8 px, radius r + 1/8 px, scaled grey rim.
    if (m_pil_needle && m_pil_marker_r > 0.0f) {
        if (!m_pMarkerBrush) ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_pil_marker_color | 0xFF000000u), &m_pMarkerBrush); });
        if (!m_pMarkerEdgeBrush) ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(120 / 255.0f, 120 / 255.0f, 120 / 255.0f, 1.0f), &m_pMarkerEdgeBrush); });
        const float mcx = m_style.tile_x + c_out + 0.125f, mcy = m_style.tile_y + c_out + 0.125f;
        const float mr = m_pil_marker_r + 0.125f;
        const float rim_w = m_pil_marker_outline_w > 0.0f ? m_pil_marker_outline_w : 1.0f;
        const bool draw_rim = (m_pMarkerEdgeBrush && mr > 1.0f);
        const float eff_rim_w = draw_rim ? std::min(rim_w, mr) : 0.0f;
        if (m_pMarkerBrush) {
            const float fill_r = draw_rim ? std::max(0.5f, mr - eff_rim_w * 0.5f) : mr;
            D2D1_ELLIPSE dot = D2D1::Ellipse(D2D1::Point2F(mcx, mcy), fill_r, fill_r);
            pD2D->FillEllipse(&dot, m_pMarkerBrush);
        }
        if (draw_rim) {
            D2D1_ELLIPSE rim = D2D1::Ellipse(D2D1::Point2F(mcx, mcy), mr - eff_rim_w * 0.5f, mr - eff_rim_w * 0.5f);
            pD2D->DrawEllipse(&rim, m_pMarkerEdgeBrush, eff_rim_w);
        }
    }

    // 3. Value text: anchor "la" at (cx - tw // 2, py), black stroke max(1, outline)
    if (m_pFmtValue) {
        wchar_t wSpeed[64] = { 0 };
        MultiByteToWideChar(CP_UTF8, 0, val_str, -1, wSpeed, 64);
        std::wstring txt = wSpeed;
        if (m_style.unit[0] && has_val) {
            txt += L" ";
            txt += m_style.unit;
        }
        float asc = 0.0f, desc = 0.0f;
        FontCache::GetPilMetrics(m_pFmtValue, &asc, &desc);
        IDWriteTextLayout* pLayout = nullptr;
        float tw = 0.0f;
        if (m_pFontCache && m_pFontCache->GetFactory() &&
            SUCCEEDED(m_pFontCache->GetFactory()->CreateTextLayout(txt.c_str(), (UINT32)txt.length(), m_pFmtValue, 8192.0f, 1024.0f, &pLayout))) {
            DWRITE_TEXT_METRICS tm;
            if (SUCCEEDED(pLayout->GetMetrics(&tm))) tw = std::round(tm.widthIncludingTrailingWhitespace);
            pLayout->Release();
        }
        const float px = m_style.tile_x + m_style.value_cx - std::floor(tw * 0.5f);
        const float py = m_style.tile_y + m_style.value_py;
        FontCache::DrawTextPil(pD2D, txt, m_pFmtValue, px, py, 'l', 'a', m_pTextBrush, m_pOutlineBrush, m_style.value_stroke, nullptr, 1.0f);
    }
}
