#include "hud_profile_counters.h"
#include "bar_indicator.h"
#include <algorithm>
#include <cmath>

namespace {
// bar.py _line_with_shadow(): a (0,0,0,170) line 2 px wider drawn at the SAME
// position under the stroke (a thin halo, not an offset drop shadow).
inline void LineWithShadow(ID2D1DeviceContext* pD2D, D2D1_POINT_2F a, D2D1_POINT_2F b,
                           ID2D1Brush* pFill, ID2D1Brush* pShadow, float w) {
    if (pShadow) pD2D->DrawLine(a, b, pShadow, w + 2.0f);
    pD2D->DrawLine(a, b, pFill, w);
}
// PIL ImageDraw.line(width=w) at integer coordinate v fills pixels
// [v - (w-1)//2, v - (w-1)//2 + w); return the D2D stroke centre covering the same pixels.
inline float PilLineCenter(float v, float w) {
    float iw = std::max(1.0f, std::round(w));
    return std::round(v) - std::floor((iw - 1.0f) * 0.5f) + iw * 0.5f;
}
} // namespace

BarIndicator::BarIndicator(const TelemIndicatorDesc& desc, FontCache* pFontCache)
    : m_key(desc.key)
    , m_type(desc.type)
    , m_style(desc.style.bar)
    , m_cx(desc.x)
    , m_cy(desc.y)
    , m_width(desc.width)
    , m_height(desc.height)
    , m_rotation(desc.rotation)
    , m_alpha(desc.alpha)
    , m_z_order(desc.z_order)
    , m_pFontCache(pFontCache)
    , m_pTrackBrush(nullptr)
    , m_pShadowBrush(nullptr)
    , m_pTickBrush(nullptr)
    , m_pTextBrush(nullptr)
    , m_pDimTextBrush(nullptr)
    , m_pMarkerBrush(nullptr)
    , m_pMarkerBorderBrush(nullptr)
    , m_pOutlineBrush(nullptr)
    , m_pZeroTickBrush(nullptr)
    , m_pFmtTitle(nullptr)
    , m_pFmtRange(nullptr)
    , m_pFmtValue(nullptr)
{
}

BarIndicator::~BarIndicator() {
    DiscardDeviceResources();
}

bool BarIndicator::CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) {
    DiscardDeviceResources();

    if (!pD2D || !pDWrite || !m_pFontCache) return false;

    // Brushes
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.track_color ? m_style.track_color : 0xFFF4F4F4), &m_pTrackBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.0f, 0.0f, 170.0f / 255.0f), &m_pShadowBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.tick_color ? m_style.tick_color : 0xFFF6F6F6), &m_pTickBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.text_color ? m_style.text_color : 0xFFF4F4F4), &m_pTextBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.dim_text_color ? m_style.dim_text_color : 0xFFE0E0E0), &m_pDimTextBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.marker_color ? m_style.marker_color : 0xFFFFFFFF), &m_pMarkerBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.marker_border_color ? m_style.marker_border_color : 0xFFD8D8D8), &m_pMarkerBorderBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.0f, 0.0f, 1.0f), &m_pOutlineBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(1.0f, 1.0f, 1.0f, 1.0f), &m_pZeroTickBrush); });  // bar.py zero_tick_color

    const wchar_t* family = m_style.font_family[0] ? m_style.font_family : L"Arial";

    m_pFmtTitle = m_pFontCache->GetFormat(family, m_style.title_font_size > 0 ? m_style.title_font_size : 40.0f, DWRITE_FONT_WEIGHT_SEMI_BOLD);
    m_pFmtRange = m_pFontCache->GetFormat(family, m_style.range_font_size > 0 ? m_style.range_font_size : 32.0f);
    m_pFmtValue = m_pFontCache->GetFormat(family, m_style.value_font_size > 0 ? m_style.value_font_size : 48.0f, DWRITE_FONT_WEIGHT_BOLD);

    return (m_pTrackBrush && m_pShadowBrush && m_pTickBrush && m_pTextBrush && m_pMarkerBrush && m_pOutlineBrush);
}

void BarIndicator::DiscardDeviceResources() {
    if (m_pTrackBrush) { m_pTrackBrush->Release(); m_pTrackBrush = nullptr; }
    if (m_pShadowBrush) { m_pShadowBrush->Release(); m_pShadowBrush = nullptr; }
    if (m_pTickBrush) { m_pTickBrush->Release(); m_pTickBrush = nullptr; }
    if (m_pTextBrush) { m_pTextBrush->Release(); m_pTextBrush = nullptr; }
    if (m_pDimTextBrush) { m_pDimTextBrush->Release(); m_pDimTextBrush = nullptr; }
    if (m_pMarkerBrush) { m_pMarkerBrush->Release(); m_pMarkerBrush = nullptr; }
    if (m_pMarkerBorderBrush) { m_pMarkerBorderBrush->Release(); m_pMarkerBorderBrush = nullptr; }
    if (m_pOutlineBrush) { m_pOutlineBrush->Release(); m_pOutlineBrush = nullptr; }
    if (m_pZeroTickBrush) { m_pZeroTickBrush->Release(); m_pZeroTickBrush = nullptr; }
    m_pFmtTitle = nullptr;
    m_pFmtRange = nullptr;
    m_pFmtValue = nullptr;
    m_staticLayer.Reset();
}

void BarIndicator::Render(ID2D1DeviceContext* pD2D, const TelemFrameState& state) {
    if (!pD2D || !m_pTrackBrush) return;

    if (m_type == TELEM_IND_BAR_RULER_V) {
        RenderVertical(pD2D, state);
    } else {
        RenderHorizontal(pD2D, state);
    }
}

void BarIndicator::RenderHorizontal(ID2D1DeviceContext* pD2D, const TelemFrameState& state) {
    float x1 = (m_style.track_canvas_x > 0.0f) ? m_style.track_canvas_x : (m_cx - m_width * 0.5f);
    float track_len = (m_style.track_len > 0.0f) ? m_style.track_len : m_width;
    float x2 = x1 + track_len;
    float y = (m_style.track_canvas_y > 0.0f) ? m_style.track_canvas_y : m_cy;

    const bool ref_style = m_style.tick_width > 0.0f;
    float track_w = ref_style ? std::max(1.0f, m_style.track_width)
                              : std::max(3.5f, m_style.track_width > 0 ? m_style.track_width : 3.5f);
    float major_l = m_style.major_len > 0 ? m_style.major_len : 34.0f;
    float minor_l = m_style.minor_len > 0 ? m_style.minor_len : 20.0f;
    float outline_w = m_style.outline_width > 0 ? m_style.outline_width : 6.0f;

    const bool has_raster = m_style.raster_x1 > m_style.raster_x0 && m_style.raster_y1 > m_style.raster_y0;
    const D2D1_RECT_F raster = D2D1::RectF(m_style.raster_x0, m_style.raster_y0, m_style.raster_x1, m_style.raster_y1);
    const bool pil_text = ref_style && m_style.title_anchor_v != 0;
    auto drawStatic = [&]() {
    // 1. Static: Track shadow & Track line
    if (ref_style) {
        float yc = PilLineCenter(y, track_w);
        LineWithShadow(pD2D, D2D1::Point2F(std::round(x1), yc), D2D1::Point2F(std::round(x2) + 1.0f, yc), m_pTrackBrush, m_pShadowBrush, track_w);
    } else {
        pD2D->DrawLine(D2D1::Point2F(x1, y + 2.5f), D2D1::Point2F(x2, y + 2.5f), m_pShadowBrush, track_w + 3.0f);
        pD2D->DrawLine(D2D1::Point2F(x1, y), D2D1::Point2F(x2, y), m_pTrackBrush, track_w);
    }
    // bar.py: ticks run from track_y - length down to track_y + max(1, line_w // 2).
    const float tick_foot = ref_style ? std::max(1.0f, std::floor(track_w * 0.5f)) : 0.0f;

    // 2. Static: Ticks (extending upwards from track_y)
    int major_divs = m_style.major_divisions > 0 ? m_style.major_divisions : 10;
    int minor_per = m_style.minor_per_major > 0 ? m_style.minor_per_major : 5;
    float val_min = m_style.min_val;
    float val_max = m_style.max_val;
    float span = val_max - val_min;
    if (span <= 0.001f) span = 1.0f;

    if (m_style.major_step > 0.0f && std::abs(span) > 0.0f) {
        float step = m_style.major_step;
        float minor_step = step / (float)minor_per;
        int k_min = (int)std::floor(val_min / minor_step - 1e-7f);
        int k_max = (int)std::ceil(val_max / minor_step + 1e-7f);
        for (int k = k_min; k <= k_max; ++k) {
            float v = (float)k * minor_step;
            if (v >= val_min - 1e-7f && v <= val_max + 1e-7f) {
                float frac = (v - val_min) / span;
                float tx = x1 + frac * (x2 - x1);
                float m_k = std::round(v / step);
                bool is_major = std::abs(m_k * step - v) < 1e-5f;
                float tl = is_major ? major_l : minor_l;
                if (ref_style) {
                    float tw = is_major ? std::max(m_style.tick_width, 2.0f) : m_style.tick_width;
                    tx = PilLineCenter(tx, tw);
                    LineWithShadow(pD2D, D2D1::Point2F(tx, std::round(y) - tl), D2D1::Point2F(tx, std::round(y) + tick_foot + 1.0f), m_pTickBrush, m_pShadowBrush, tw);
                    continue;
                }
                float tw = is_major ? std::max(4.0f, track_w * 1.3f) : std::max(2.5f, track_w * 0.9f);

                pD2D->DrawLine(D2D1::Point2F(tx, y + 2.5f), D2D1::Point2F(tx, y - tl + 2.5f), m_pShadowBrush, tw + 3.0f);
                pD2D->DrawLine(D2D1::Point2F(tx, y), D2D1::Point2F(tx, y - tl), m_pTickBrush, tw);
            }
        }
    } else {
        int total_divs = major_divs * minor_per;
        for (int i = 0; i <= total_divs; ++i) {
            float frac = (float)i / (float)total_divs;
            float tx = x1 + frac * (x2 - x1);
            bool is_major = (i % minor_per == 0);
            float tl = is_major ? major_l : minor_l;
            if (ref_style) {
                float tw = is_major ? std::max(m_style.tick_width, 2.0f) : m_style.tick_width;
                tx = PilLineCenter(tx, tw);
                LineWithShadow(pD2D, D2D1::Point2F(tx, std::round(y) - tl), D2D1::Point2F(tx, std::round(y) + tick_foot + 1.0f), m_pTickBrush, m_pShadowBrush, tw);
                continue;
            }
            float tw = is_major ? std::max(4.0f, track_w * 1.3f) : std::max(2.5f, track_w * 0.9f);

            pD2D->DrawLine(D2D1::Point2F(tx, y + 2.5f), D2D1::Point2F(tx, y - tl + 2.5f), m_pShadowBrush, tw + 3.0f);
            pD2D->DrawLine(D2D1::Point2F(tx, y), D2D1::Point2F(tx, y - tl), m_pTickBrush, tw);
        }
    }

    // 3. Static: Title at top (centered above track)
    if (pil_text && m_style.show_label && m_style.title[0] && m_pFmtTitle) {
        FontCache::DrawTextPil(pD2D, m_style.title, m_pFmtTitle, m_style.title_canvas_x, m_style.title_canvas_y,
                               'm', (char)m_style.title_anchor_v, m_pTextBrush, m_pOutlineBrush, outline_w,
                               has_raster ? &raster : nullptr);
    } else if (m_style.show_label && m_style.title[0] && m_pFmtTitle) {
        std::wstring upperTitle = m_style.title;
        for (auto& c : upperTitle) c = towupper(c);
        float title_y = (m_style.title_canvas_y > 0.0f) ? m_style.title_canvas_y : (y - major_l - 60.0f);
        float title_x = (m_style.title_canvas_x > 0.0f) ? m_style.title_canvas_x : (x1 + track_len * 0.5f);
        D2D1_RECT_F titleRect = D2D1::RectF(title_x - 1000.0f, title_y, title_x + 1000.0f, title_y + 55.0f);
        FontCache::DrawTextOutlined(pD2D, upperTitle.c_str(), m_pFmtTitle, titleRect, m_pTextBrush, m_pOutlineBrush, outline_w, DWRITE_TEXT_ALIGNMENT_CENTER);
    }

    // 4. Static: Range labels (min, mid, max) below track
    if (m_style.show_range && m_pFmtRange) {
        wchar_t wMin[32], wMax[32], wMid[32];
        float span = std::abs(m_style.max_val - m_style.min_val);
        int r_dec = (m_style.range_decimals >= 0) ? m_style.range_decimals
                                                   : ((span > 0.0f && span < 10.0f) ? 1 : 0);
        if (m_style.range_units && m_style.unit[0]) {
            swprintf_s(wMin, L"%.*f %s", r_dec, m_style.min_val, m_style.unit);
            swprintf_s(wMax, L"%.*f %s", r_dec, m_style.max_val, m_style.unit);
            swprintf_s(wMid, L"%.*f %s", r_dec, (m_style.min_val + m_style.max_val) * 0.5f, m_style.unit);
        } else {
            swprintf_s(wMin, L"%.*f", r_dec, m_style.min_val);
            swprintf_s(wMax, L"%.*f", r_dec, m_style.max_val);
            swprintf_s(wMid, L"%.*f", r_dec, (m_style.min_val + m_style.max_val) * 0.5f);
        }

        float range_y = (m_style.range_canvas_y > 0.0f) ? m_style.range_canvas_y : (y + 16.0f);
        if (pil_text) {
            // bar.py: "la" at the track start, "ma" at the raster centre, "ra" at the track end
            FontCache::DrawTextPil(pD2D, wMin, m_pFmtRange, std::round(x1), range_y, 'l', 'a', m_pDimTextBrush, m_pOutlineBrush, outline_w, has_raster ? &raster : nullptr);
            if (m_style.show_mid)
                FontCache::DrawTextPil(pD2D, wMid, m_pFmtRange, (m_style.raster_x0 + m_style.raster_x1) * 0.5f, range_y, 'm', 'a', m_pDimTextBrush, m_pOutlineBrush, outline_w, has_raster ? &raster : nullptr);
            FontCache::DrawTextPil(pD2D, wMax, m_pFmtRange, std::round(x2), range_y, 'r', 'a', m_pDimTextBrush, m_pOutlineBrush, outline_w, has_raster ? &raster : nullptr);
        } else {

        // Min label (leading / left-aligned)
        D2D1_RECT_F minRect = D2D1::RectF(x1, range_y, x1 + 250.0f, range_y + 40.0f);
        FontCache::DrawTextOutlined(pD2D, wMin, m_pFmtRange, minRect, m_pDimTextBrush, m_pOutlineBrush, outline_w * 0.8f, DWRITE_TEXT_ALIGNMENT_LEADING);

        // Mid label (centered)
        if (m_style.show_mid) {
            float mid_x = x1 + track_len * 0.5f;
            D2D1_RECT_F midRect = D2D1::RectF(mid_x - 150.0f, range_y, mid_x + 150.0f, range_y + 40.0f);
            FontCache::DrawTextOutlined(pD2D, wMid, m_pFmtRange, midRect, m_pDimTextBrush, m_pOutlineBrush, outline_w * 0.8f, DWRITE_TEXT_ALIGNMENT_CENTER);
        }

        // Max label (trailing / right-aligned)
        D2D1_RECT_F maxRect = D2D1::RectF(x2 - 250.0f, range_y, x2, range_y + 40.0f);
        FontCache::DrawTextOutlined(pD2D, wMax, m_pFmtRange, maxRect, m_pDimTextBrush, m_pOutlineBrush, outline_w * 0.8f, DWRITE_TEXT_ALIGNMENT_TRAILING);
        }
    }

    };
    if (!DrawCachedStatic(pD2D, m_staticLayer, 0x5441ull, 'B', drawStatic)) drawStatic();

    // 5. Dynamic: Live value marker & value text
    float raw_val = 0.0f;
    const char* val_str = "";

    if (m_key == "fit_distance_text" || m_style.telemetry_field == TELEM_FIELD_DISTANCE) {
        raw_val = state.distance_km;
        val_str = state.distance_str;
    } else if (m_key == "fit_solar_text" || m_style.telemetry_field == TELEM_FIELD_SOLAR) {
        raw_val = state.solar_pct;
        val_str = state.solar_str;
    } else if (m_key == "fit_curVpower_text" || m_style.telemetry_field == TELEM_FIELD_POWER) {
        raw_val = state.power_w;
        val_str = state.power_str;
    }

    float span = m_style.max_val - m_style.min_val;
    if (span <= 0.001f) span = 1.0f;
    float norm_frac = std::max(0.0f, std::min(1.0f, (raw_val - m_style.min_val) / span));

    bool has_valid_val = (val_str && val_str[0] && strcmp(val_str, "--") != 0);
    float marker_x = has_valid_val ? (x1 + norm_frac * track_len) : (x1 + track_len * 0.5f);
    float dot_radius = m_style.marker_size > 0 ? (m_style.marker_size * 1.5f) : 12.0f;

    if (has_valid_val && m_style.marker_radius_px > 0.0f) {
        // bar.py: (0,0,0,130) shadow of r+border offset by 2 px, border disc, fill disc.
        // PIL ellipse bbox (c-r .. c+r inclusive) == D2D ellipse at c+0.5, radius r+0.5.
        float mx = std::round(marker_x) + 0.5f;
        float my = std::round(y) + 0.5f;
        float r = m_style.marker_radius_px + 0.5f;
        float b = m_style.marker_border_px;
        float oldOp = m_pShadowBrush->GetOpacity();
        m_pShadowBrush->SetOpacity(oldOp * (130.0f / 170.0f));
        D2D1_ELLIPSE sh = D2D1::Ellipse(D2D1::Point2F(mx + 2.0f, my + 2.0f), r + b, r + b);
        pD2D->FillEllipse(&sh, m_pShadowBrush);
        m_pShadowBrush->SetOpacity(oldOp);
        D2D1_ELLIPSE br = D2D1::Ellipse(D2D1::Point2F(mx, my), r + b, r + b);
        pD2D->FillEllipse(&br, m_pMarkerBorderBrush);
        D2D1_ELLIPSE dot = D2D1::Ellipse(D2D1::Point2F(mx, my), r, r);
        pD2D->FillEllipse(&dot, m_pMarkerBrush);
    } else if (has_valid_val) {
        // Marker shadow & dot
        D2D1_ELLIPSE dotShadow = D2D1::Ellipse(D2D1::Point2F(marker_x, y + 2.0f), dot_radius + 2.0f, dot_radius + 2.0f);
        pD2D->FillEllipse(&dotShadow, m_pShadowBrush);

        D2D1_ELLIPSE dot = D2D1::Ellipse(D2D1::Point2F(marker_x, y), dot_radius, dot_radius);
        pD2D->FillEllipse(&dot, m_pMarkerBrush);
        pD2D->DrawEllipse(&dot, m_pMarkerBorderBrush, 2.5f);
    }

    // Dynamic value text (above track, centered at marker_x)
    if (pil_text && m_style.show_value && m_pFmtValue && has_valid_val) {
        // compositor formatting + bar.py anchor "ma" at (marker_x + offset, value_y), clamped to the raster
        wchar_t wVal[64] = { 0 };
        swprintf_s(wVal, L"%.*f%s", std::max(0, (int)m_style.value_decimals), raw_val, m_style.value_suffix);
        FontCache::DrawTextPil(pD2D, wVal, m_pFmtValue, std::round(marker_x) + m_style.value_offset_x, m_style.value_canvas_y,
                               'm', 'a', m_pTextBrush, m_pOutlineBrush, outline_w, has_raster ? &raster : nullptr);
    } else if (m_style.show_value && m_pFmtValue && val_str && val_str[0]) {
        std::wstring fullValText;
        wchar_t wVal[64] = { 0 };
        MultiByteToWideChar(CP_UTF8, 0, val_str, -1, wVal, 64);
        fullValText = wVal;
        if (has_valid_val && m_style.unit[0] && fullValText.find(m_style.unit) == std::wstring::npos) {
            fullValText += L" ";
            fullValText += m_style.unit;
        }

        float val_y = (m_style.value_canvas_y > 0.0f) ? m_style.value_canvas_y : (y - major_l - 48.0f);
        float val_center_x = marker_x + m_style.value_offset_x;

        float text_w = (m_style.value_font_size > 0 ? m_style.value_font_size : 40.0f) * 2.5f;
        if (m_pFontCache && m_pFontCache->GetFactory() && m_pFmtValue) {
            IDWriteTextLayout* pLayout = nullptr;
            if (SUCCEEDED(m_pFontCache->GetFactory()->CreateTextLayout(fullValText.c_str(), (UINT32)fullValText.length(), m_pFmtValue, 1000.0f, 100.0f, &pLayout))) {
                DWRITE_TEXT_METRICS tm;
                if (SUCCEEDED(pLayout->GetMetrics(&tm))) {
                    text_w = tm.widthIncludingTrailingWhitespace;
                }
                pLayout->Release();
            }
        }
        float half_w = text_w * 0.5f;
        float pad_x = m_style.marker_size > 0 ? std::max(m_style.marker_size + 8.0f, 16.0f) : 20.0f;
        float raster_left = x1 - pad_x;
        float raster_right = x2 + pad_x;
        if (val_center_x - half_w < raster_left) val_center_x = raster_left + half_w;
        if (val_center_x + half_w > raster_right) val_center_x = raster_right - half_w;

        D2D1_RECT_F valRect = D2D1::RectF(val_center_x - 200.0f, val_y, val_center_x + 200.0f, val_y + 55.0f);
        FontCache::DrawTextOutlined(pD2D, fullValText.c_str(), m_pFmtValue, valRect, m_pTextBrush, m_pOutlineBrush, outline_w, DWRITE_TEXT_ALIGNMENT_CENTER);
    }
}

void BarIndicator::RenderVertical(ID2D1DeviceContext* pD2D, const TelemFrameState& state) {
    float x = (m_style.track_canvas_x > 0.0f) ? m_style.track_canvas_x : m_cx;
    float y1 = (m_style.track_canvas_y > 0.0f) ? m_style.track_canvas_y : (m_cy - m_height * 0.5f);
    float track_len = (m_style.track_len > 0.0f) ? m_style.track_len : m_height;
    float y2 = y1 + track_len;

    const bool ref_style = m_style.tick_width > 0.0f;
    float track_w = m_style.track_width > 0 ? m_style.track_width : 3.0f;
    float major_l = m_style.major_len > 0 ? m_style.major_len : 44.0f;
    float minor_l = m_style.minor_len > 0 ? m_style.minor_len : 24.0f;
    float outline_w = m_style.outline_width > 0 ? m_style.outline_width : 6.0f;

    const bool has_raster = m_style.raster_x1 > m_style.raster_x0 && m_style.raster_y1 > m_style.raster_y0;
    const D2D1_RECT_F raster = D2D1::RectF(m_style.raster_x0, m_style.raster_y0, m_style.raster_x1, m_style.raster_y1);
    auto drawStatic = [&]() {
    // 0. Static: Title at top
    if (m_style.show_label && m_style.title[0] && m_pFmtTitle) {
        std::wstring upperTitle = m_style.title;
        for (auto& c : upperTitle) c = towupper(c);
        float title_x = (m_style.title_canvas_x > 0.0f) ? m_style.title_canvas_x : (x - major_l - 60.0f);
        float title_y = (m_style.title_canvas_y > 0.0f) ? m_style.title_canvas_y : (y1 - 35.0f);
        D2D1_RECT_F titleRect = D2D1::RectF(title_x, title_y, title_x + 400.0f, title_y + 40.0f);
        FontCache::DrawTextOutlined(pD2D, upperTitle.c_str(), m_pFmtTitle, titleRect, m_pTextBrush, m_pOutlineBrush, outline_w, DWRITE_TEXT_ALIGNMENT_LEADING);
    }

    // 1. Static: Track shadow & Track line
    if (ref_style) {
        float xc = PilLineCenter(x, track_w);
        LineWithShadow(pD2D, D2D1::Point2F(xc, std::round(y1)), D2D1::Point2F(xc, std::round(y2) + 1.0f), m_pTrackBrush, m_pShadowBrush, track_w);
    } else {
        pD2D->DrawLine(D2D1::Point2F(x + 2.0f, y1), D2D1::Point2F(x + 2.0f, y2), m_pShadowBrush, track_w + 2.0f);
        pD2D->DrawLine(D2D1::Point2F(x, y1), D2D1::Point2F(x, y2), m_pTrackBrush, track_w);
    }
    // Labels are anchored "rm" (right edge, vertical middle) like bar.py.
    const float label_gap = (m_style.tick_label_gap > 0.0f) ? m_style.tick_label_gap : 16.0f;
    auto drawRightMiddle = [&](const wchar_t* txt, float right_x, float cy_) {
        FontCache::DrawTextPil(pD2D, txt, m_pFmtRange, std::round(right_x), cy_, 'r', 'm', m_pDimTextBrush, m_pOutlineBrush, outline_w,
                               has_raster ? &raster : nullptr);
    };

    // 2. Static: Ticks extending to left
    int major_divs = m_style.major_divisions > 0 ? m_style.major_divisions : 4;
    int minor_per = m_style.minor_per_major > 0 ? m_style.minor_per_major : 10;
    float val_min = m_style.min_val;
    float val_max = m_style.max_val;
    float span = val_max - val_min;
    if (span <= 0.001f) span = 1.0f;

    if (m_style.major_step > 0.0f && std::abs(span) > 0.0f) {
        float step = m_style.major_step;
        float minor_step = step / (float)minor_per;
        int k_min = (int)std::floor(val_min / minor_step - 1e-7f);
        int k_max = (int)std::ceil(val_max / minor_step + 1e-7f);
        for (int k = k_min; k <= k_max; ++k) {
            float v = (float)k * minor_step;
            if (v >= val_min - 1e-7f && v <= val_max + 1e-7f) {
                float frac = (v - val_min) / span;
                float ty = y2 - frac * (y2 - y1);
                float m_k = std::round(v / step);
                bool is_major = std::abs(m_k * step - v) < 1e-5f;
                float tl = is_major ? major_l : minor_l;
                if (ref_style) {
                    ty = std::round(ty);
                    float tyc = PilLineCenter(ty, m_style.tick_width);
                    LineWithShadow(pD2D, D2D1::Point2F(std::round(x) - tl, tyc), D2D1::Point2F(std::round(x) + 1.0f, tyc),
                                   (std::abs(v) < 1e-6f && m_pZeroTickBrush) ? m_pZeroTickBrush : m_pTickBrush,
                                   m_pShadowBrush, m_style.tick_width);
                    if (is_major && m_style.show_tick_labels && m_pFmtRange) {
                        wchar_t wTick[32];
                        swprintf_s(wTick, L"%.0f", v);
                        drawRightMiddle(wTick, x - tl - label_gap, ty);
                    }
                    continue;
                }
                float tw = is_major ? (track_w * 1.3f) : track_w;

                pD2D->DrawLine(D2D1::Point2F(x - tl, ty + 2.0f), D2D1::Point2F(x, ty + 2.0f), m_pShadowBrush, tw + 2.0f);
                pD2D->DrawLine(D2D1::Point2F(x - tl, ty), D2D1::Point2F(x, ty), m_pTickBrush, tw);

                if (is_major && m_style.show_tick_labels && m_pFmtRange) {
                    wchar_t wTick[32];
                    swprintf_s(wTick, L"%.0f", v);
                    float range_fs = (m_style.range_font_size > 0.0f) ? m_style.range_font_size : 36.0f;
                    float h_half = range_fs * 0.45f;
                    D2D1_RECT_F tickRect = D2D1::RectF(x - tl - 150.0f, ty - h_half, x - tl - 16.0f, ty + h_half + 4.0f);
                    FontCache::DrawTextOutlined(pD2D, wTick, m_pFmtRange, tickRect, m_pDimTextBrush, m_pOutlineBrush, outline_w * 0.8f, DWRITE_TEXT_ALIGNMENT_TRAILING);
                }
            }
        }
    } else {
        int total_divs = major_divs * minor_per;
        for (int i = 0; i <= total_divs; ++i) {
            float frac = (float)i / (float)total_divs;
            float ty = y2 - frac * (y2 - y1);
            bool is_major = (i % minor_per == 0);
            float tl = is_major ? major_l : minor_l;
            if (ref_style) {
                float tick_val = m_style.min_val + frac * (m_style.max_val - m_style.min_val);
                ty = std::round(ty);
                float tyc = PilLineCenter(ty, m_style.tick_width);
                LineWithShadow(pD2D, D2D1::Point2F(std::round(x) - tl, tyc), D2D1::Point2F(std::round(x) + 1.0f, tyc),
                               (std::abs(tick_val) < 1e-6f && m_pZeroTickBrush) ? m_pZeroTickBrush : m_pTickBrush,
                               m_pShadowBrush, m_style.tick_width);
                if (is_major && m_style.show_tick_labels && m_pFmtRange) {
                    wchar_t wTick[32];
                    swprintf_s(wTick, L"%.0f", tick_val);
                    drawRightMiddle(wTick, x - tl - label_gap, ty);
                }
                continue;
            }
            float tw = is_major ? (track_w * 1.3f) : track_w;

            pD2D->DrawLine(D2D1::Point2F(x - tl, ty + 2.0f), D2D1::Point2F(x, ty + 2.0f), m_pShadowBrush, tw + 2.0f);
            pD2D->DrawLine(D2D1::Point2F(x - tl, ty), D2D1::Point2F(x, ty), m_pTickBrush, tw);

            if (is_major && m_style.show_tick_labels && m_pFmtRange) {
                float tick_val = m_style.min_val + frac * (m_style.max_val - m_style.min_val);
                wchar_t wTick[32];
                swprintf_s(wTick, L"%.0f", tick_val);
                float range_fs = (m_style.range_font_size > 0.0f) ? m_style.range_font_size : 36.0f;
                float h_half = range_fs * 0.45f;
                D2D1_RECT_F tickRect = D2D1::RectF(x - tl - 150.0f, ty - h_half, x - tl - 16.0f, ty + h_half + 4.0f);
                FontCache::DrawTextOutlined(pD2D, wTick, m_pFmtRange, tickRect, m_pDimTextBrush, m_pOutlineBrush, outline_w * 0.8f, DWRITE_TEXT_ALIGNMENT_TRAILING);
            }
        }
    }

    // 2b. Range labels when show_range && !show_tick_labels
    if (m_style.show_range && !m_style.show_tick_labels && m_pFmtRange) {
        wchar_t wMax[32], wMin[32];
        bool hasFrac = (std::abs(val_max - std::round(val_max)) > 1e-3f) || (std::abs(val_min - std::round(val_min)) > 1e-3f);
        if (hasFrac) {
            swprintf_s(wMax, L"%.1f", val_max);
            swprintf_s(wMin, L"%.1f", val_min);
        } else {
            swprintf_s(wMax, L"%.0f", val_max);
            swprintf_s(wMin, L"%.0f", val_min);
        }
        if (m_style.range_decimals >= 0) {
            if (m_style.range_units && m_style.unit[0]) {
                swprintf_s(wMax, L"%.*f %s", (int)m_style.range_decimals, val_max, m_style.unit);
                swprintf_s(wMin, L"%.*f %s", (int)m_style.range_decimals, val_min, m_style.unit);
            } else {
                swprintf_s(wMax, L"%.*f", (int)m_style.range_decimals, val_max);
                swprintf_s(wMin, L"%.*f", (int)m_style.range_decimals, val_min);
            }
        }
        float range_fs = (m_style.range_font_size > 0.0f) ? m_style.range_font_size : 36.0f;
        float h_half = range_fs * 0.45f;
        if (ref_style) {
            drawRightMiddle(wMax, x - major_l - label_gap, y1);
            drawRightMiddle(wMin, x - major_l - label_gap, y2);
        } else {
        // Top range label (at y1)
        D2D1_RECT_F maxRect = D2D1::RectF(x - major_l - 150.0f, y1 - h_half, x - major_l - 16.0f, y1 + h_half + 4.0f);
        FontCache::DrawTextOutlined(pD2D, wMax, m_pFmtRange, maxRect, m_pDimTextBrush, m_pOutlineBrush, outline_w * 0.8f, DWRITE_TEXT_ALIGNMENT_TRAILING);

        // Bottom range label (at y2)
        D2D1_RECT_F minRect = D2D1::RectF(x - major_l - 150.0f, y2 - h_half, x - major_l - 16.0f, y2 + h_half + 4.0f);
        FontCache::DrawTextOutlined(pD2D, wMin, m_pFmtRange, minRect, m_pDimTextBrush, m_pOutlineBrush, outline_w * 0.8f, DWRITE_TEXT_ALIGNMENT_TRAILING);
        }
    }

    };
    if (!DrawCachedStatic(pD2D, m_staticLayer, 0x5643ull, 'B', drawStatic)) drawStatic();

    // 3. Dynamic: Live value marker & value text
    float raw_val = 0.0f;
    const char* val_str = "";
    if (m_key == "alt_text" || m_style.telemetry_field == TELEM_FIELD_ALTITUDE) {
        raw_val = state.altitude_m;
        val_str = state.altitude_str;
    } else if (m_key == "fit_temperature_text") {
        // Garmin FIT ambient temperature only; missing FIT data stays "--" (no GPMF fallback)
        raw_val = state.fit_temperature_c;
        val_str = state.has_fit_temperature ? "fit" : "--";
    } else if (m_style.telemetry_field == TELEM_FIELD_TEMPERATURE) {
        raw_val = state.temperature_c;
        val_str = state.temp_str;
    } else {
        raw_val = state.altitude_m;
        val_str = state.altitude_str;
    }

    float span = m_style.max_val - m_style.min_val;
    if (span <= 0.001f) span = 1.0f;
    float norm_frac = std::max(0.0f, std::min(1.0f, (raw_val - m_style.min_val) / span));

    float marker_y = y2 - norm_frac * (y2 - y1);
    float dot_radius = m_style.marker_size > 0 ? (m_style.marker_size * 1.5f) : 12.0f;

    if (m_style.marker_radius_px > 0.0f) {
        // bar.py dot marker: (0,0,0,150) disc r+inset, border disc r, fill disc r-inset; no offset.
        float mx = std::round(x) + 0.5f;
        float my = std::round(marker_y) + 0.5f;
        float r = m_style.marker_radius_px + 0.5f;
        float b = std::max(1.0f, m_style.marker_border_px);
        float oldOp = m_pShadowBrush->GetOpacity();
        m_pShadowBrush->SetOpacity(oldOp * (150.0f / 170.0f));
        D2D1_ELLIPSE sh = D2D1::Ellipse(D2D1::Point2F(mx, my), r + b, r + b);
        pD2D->FillEllipse(&sh, m_pShadowBrush);
        m_pShadowBrush->SetOpacity(oldOp);
        D2D1_ELLIPSE br = D2D1::Ellipse(D2D1::Point2F(mx, my), r, r);
        pD2D->FillEllipse(&br, m_pMarkerBorderBrush);
        D2D1_ELLIPSE dot = D2D1::Ellipse(D2D1::Point2F(mx, my), std::max(1.0f, r - b), std::max(1.0f, r - b));
        pD2D->FillEllipse(&dot, m_pMarkerBrush);
    } else {
    // Marker shadow & dot
    D2D1_ELLIPSE dotShadow = D2D1::Ellipse(D2D1::Point2F(x + 2.0f, marker_y + 2.0f), dot_radius + 2.0f, dot_radius + 2.0f);
    pD2D->FillEllipse(&dotShadow, m_pShadowBrush);

    D2D1_ELLIPSE dot = D2D1::Ellipse(D2D1::Point2F(x, marker_y), dot_radius, dot_radius);
    pD2D->FillEllipse(&dot, m_pMarkerBrush);
    pD2D->DrawEllipse(&dot, m_pMarkerBorderBrush, 2.5f);
    }

    // Dynamic value text to the right of the marker
    if (m_style.show_value && val_str[0] && m_pFmtValue) {
        wchar_t wVal[64] = { 0 };
        if (m_style.value_decimals >= 0 && strcmp(val_str, "--") != 0) {
            // bar.py: f"{_fmt_number(value, decimals)} {unit}" from the raw value.
            swprintf_s(wVal, L"%.*f", (int)m_style.value_decimals, raw_val);
        } else {
            MultiByteToWideChar(CP_UTF8, 0, val_str, -1, wVal, 64);
        }
        std::wstring fullValText = wVal;
        if (m_style.value_suffix[0] && m_style.value_decimals >= 0 && strcmp(val_str, "--") != 0) {
            fullValText += m_style.value_suffix;   // compositor: "%" or " <unit>"
        } else if (m_style.unit[0] && fullValText.find(m_style.unit) == std::wstring::npos) {
            fullValText += L" ";
            fullValText += m_style.unit;
        }

        float val_fs = (m_style.value_font_size > 0.0f) ? m_style.value_font_size : 40.0f;
        if (m_style.value_canvas_y > 0.0f && ref_style) {
            // bar.py _add_static_value_band: stroked ink box centred, its top at band top + pad.
            FontCache::DrawTextPil(pD2D, fullValText, m_pFmtValue, m_style.value_offset_x, m_style.value_canvas_y, 'I', 'T', m_pTextBrush, m_pOutlineBrush, outline_w);
        } else if (!(m_style.value_canvas_y > 0.0f) && ref_style) {
            // bar.py: value text anchored "lm" at (value_x, marker_y).
            float val_x = (m_style.value_offset_x > 0.0f) ? m_style.value_offset_x : (x + dot_radius + 20.0f);
            FontCache::DrawTextPil(pD2D, fullValText, m_pFmtValue, val_x, std::round(marker_y), 'l', 'm', m_pTextBrush, m_pOutlineBrush, outline_w);
        } else if (m_style.value_canvas_y > 0.0f) {
            // Static value band (centered horizontally above or below ruler track)
            float val_x = m_style.value_offset_x;
            D2D1_RECT_F valRect = D2D1::RectF(val_x - 150.0f, m_style.value_canvas_y, val_x + 150.0f, m_style.value_canvas_y + val_fs * 1.5f);
            FontCache::DrawTextOutlined(pD2D, fullValText, m_pFmtValue, valRect, m_pTextBrush, m_pOutlineBrush, outline_w, DWRITE_TEXT_ALIGNMENT_CENTER);
        } else {
            // Moving value next to marker dot
            float val_x = (m_style.value_offset_x > 0.0f) ? m_style.value_offset_x : (x + dot_radius + 20.0f);
            D2D1_RECT_F valRect = D2D1::RectF(val_x, marker_y - val_fs * 0.5f - 4.0f, val_x + 350.0f, marker_y + val_fs * 0.5f + 40.0f);
            FontCache::DrawTextOutlined(pD2D, fullValText, m_pFmtValue, valRect, m_pTextBrush, m_pOutlineBrush, outline_w, DWRITE_TEXT_ALIGNMENT_LEADING);
        }
    }
}
