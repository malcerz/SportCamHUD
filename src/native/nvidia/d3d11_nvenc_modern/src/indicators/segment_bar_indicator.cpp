#include "hud_profile_counters.h"
#include "segment_bar_indicator.h"
#include "diag_skip.h"
#include "../sc_h_nvenc_env.h"
#include <algorithm>
#include <cmath>

SegmentBarIndicator::SegmentBarIndicator(const ScHIndicatorDesc& desc, FontCache* pFontCache)
    : m_key(desc.key)
    , m_style(desc.style.segment_bar)
    , m_cx(desc.x)
    , m_cy(desc.y)
    , m_width(desc.width)
    , m_height(desc.height)
    , m_rotation(desc.rotation)
    , m_alpha(desc.alpha)
    , m_z_order(desc.z_order)
    , m_pFontCache(pFontCache)
    , m_pActiveBrush(nullptr)
    , m_pInactiveBrush(nullptr)
    , m_numSegBrushes(0)
    , m_pTextBrush(nullptr)
    , m_pDimBrush(nullptr)
    , m_pOutlineBrush(nullptr)
    , m_pFmtLabel(nullptr)
    , m_pFmtValue(nullptr)
    , m_pFmtRange(nullptr)
{
    for (int i = 0; i < 64; ++i) m_pSegBrushes[i] = nullptr;
}

SegmentBarIndicator::~SegmentBarIndicator() {
    DiscardDeviceResources();
}

bool SegmentBarIndicator::CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) {
    DiscardDeviceResources();

    if (!pD2D || !pDWrite || !m_pFontCache) return false;

    // Brushes
    uint32_t actCol = m_style.active_color ? m_style.active_color : 0xFF16A7AF;
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(actCol), &m_pActiveBrush); });

    // Inactive brush: 0x5F3E3E3E (Pillow RGBA: (62, 62, 62, 95))
    uint32_t inactCol = m_style.inactive_color ? m_style.inactive_color : 0x5F3E3E3E;
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(inactCol), &m_pInactiveBrush); });

    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.text_color ? m_style.text_color : 0xFFFFFFFF), &m_pTextBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(ColorFromHex(m_style.dim_color ? m_style.dim_color : 0xFFE0E0E0), &m_pDimBrush); });
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.0f, 0.0f, 1.0f), &m_pOutlineBrush); });

    // Create 30 segment gradient brushes matching Pillow stops ('#16A7AF', '#FF9A2E')
    int num_segs = m_style.segments > 0 ? m_style.segments : 30;
    if (num_segs > 64) num_segs = 64;
    m_numSegBrushes = num_segs;

    uint32_t colStart = m_style.active_color_start ? m_style.active_color_start : 0xFF16A7AF;
    uint32_t colEnd = m_style.active_color_end ? m_style.active_color_end : 0xFFFF9A2E;

    float r0 = (float)((colStart >> 16) & 0xFF) / 255.0f;
    float g0 = (float)((colStart >> 8) & 0xFF) / 255.0f;
    float b0 = (float)(colStart & 0xFF) / 255.0f;

    float r1 = (float)((colEnd >> 16) & 0xFF) / 255.0f;
    float g1 = (float)((colEnd >> 8) & 0xFF) / 255.0f;
    float b1 = (float)(colEnd & 0xFF) / 255.0f;

    for (int i = 0; i < num_segs; ++i) {
        float p = (num_segs > 1) ? ((float)i / (float)(num_segs - 1)) : 0.0f;
        D2D1_COLOR_F segColor = D2D1::ColorF(
            r0 + p * (r1 - r0),
            g0 + p * (g1 - g0),
            b0 + p * (b1 - b0),
            1.0f
        );
        ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(segColor, &m_pSegBrushes[i]); });
    }

    const wchar_t* family = m_style.font_family[0] ? m_style.font_family : L"Arial";

    m_pFmtLabel = m_pFontCache->GetFormat(family, m_style.label_font_size > 0 ? m_style.label_font_size : 36.0f);
    m_pFmtValue = m_pFontCache->GetFormat(family, m_style.value_font_size > 0 ? m_style.value_font_size : 54.0f, DWRITE_FONT_WEIGHT_BOLD);
    m_pFmtRange = m_pFontCache->GetFormat(family, m_style.range_font_size > 0 ? m_style.range_font_size : 30.0f);

    return (m_pActiveBrush && m_pInactiveBrush && m_pTextBrush && m_pOutlineBrush);
}

void SegmentBarIndicator::DiscardDeviceResources() {
    if (m_pActiveBrush) { m_pActiveBrush->Release(); m_pActiveBrush = nullptr; }
    if (m_pInactiveBrush) { m_pInactiveBrush->Release(); m_pInactiveBrush = nullptr; }
    for (int i = 0; i < 64; ++i) {
        if (m_pSegBrushes[i]) {
            m_pSegBrushes[i]->Release();
            m_pSegBrushes[i] = nullptr;
        }
    }
    m_numSegBrushes = 0;
    if (m_pTextBrush) { m_pTextBrush->Release(); m_pTextBrush = nullptr; }
    if (m_pDimBrush) { m_pDimBrush->Release(); m_pDimBrush = nullptr; }
    if (m_pOutlineBrush) { m_pOutlineBrush->Release(); m_pOutlineBrush = nullptr; }
    m_pFmtLabel = nullptr;
    m_pFmtValue = nullptr;
    m_pFmtRange = nullptr;
    m_refLayer.Reset();
}

void SegmentBarIndicator::Render(ID2D1DeviceContext* pD2D, const ScHFrameState& state) {
    if (!pD2D || !m_pActiveBrush || !m_pInactiveBrush) return;
    if (m_style.ref_seg) {
        RenderRef(pD2D, state);
        return;
    }

    float raw_val = state.garmin_battery_pct;
    const char* val_str = state.garmin_battery_str;

    float span = m_style.max_val - m_style.min_val;
    if (span <= 0.001f) span = 100.0f;
    float norm_frac = std::max(0.0f, std::min(1.0f, (raw_val - m_style.min_val) / span));

    int num_segs = m_style.segments > 0 ? m_style.segments : 30;
    int active_segs = (int)std::ceil(norm_frac * num_segs);

    float hw = m_width * 0.5f;
    float x1 = (m_style.seg_canvas_x > 0.0f) ? m_style.seg_canvas_x : (m_cx - hw);
    float y1 = (m_style.seg_canvas_y > 0.0f) ? m_style.seg_canvas_y : (m_cy - 10.0f);
    float seg_w_total = (m_style.seg_width > 0.0f) ? m_style.seg_width : m_width;
    float gap = (m_style.gap > 0.0f) ? m_style.gap : 3.0f;
    float total_gap = gap * (num_segs - 1);
    float seg_w = (seg_w_total - total_gap) / (float)num_segs;
    if (seg_w < 2.0f) seg_w = 2.0f;

    float seg_h = (m_style.seg_height > 0.0f) ? m_style.seg_height : 60.0f;
    float radius = (m_style.radius > 0.0f) ? m_style.radius : 4.0f;
    float outline_w = (m_style.outline_width > 0.0f) ? m_style.outline_width : 6.0f;

    // 1. Draw segments
    for (int i = 0; i < num_segs; ++i) {
        float p = (num_segs > 1) ? ((float)i / (float)(num_segs - 1)) : 0.0f;
        float grow_s = (m_style.grow_start >= 0.0f) ? m_style.grow_start : 0.55f;
        float h_mult = m_style.grow_height ? (grow_s + (1.0f - grow_s) * p) : 1.0f;
        float sh = seg_h * h_mult;
        float sx1 = x1 + i * (seg_w + gap);
        float sx2 = sx1 + seg_w;
        float sy2 = y1 + seg_h;
        float sy1 = sy2 - sh;

        D2D1_ROUNDED_RECT rRect = D2D1::RoundedRect(D2D1::RectF(sx1, sy1, sx2, sy2), radius, radius);

        // Always draw inactive base
        pD2D->FillRoundedRectangle(&rRect, m_pInactiveBrush);

        // If active, draw gradient segment brush on top
        if (i < active_segs && i < m_numSegBrushes && m_pSegBrushes[i]) {
            pD2D->FillRoundedRectangle(&rRect, m_pSegBrushes[i]);
        } else if (i < active_segs) {
            pD2D->FillRoundedRectangle(&rRect, m_pActiveBrush);
        }
    }

    // 2. Value text at top (above segments)
    if (m_style.show_value && m_pFmtValue && val_str && val_str[0]) {
        std::wstring fullValText;
        wchar_t wVal[64] = { 0 };
        MultiByteToWideChar(CP_UTF8, 0, val_str, -1, wVal, 64);
        fullValText = wVal;
        if (strcmp(val_str, "--") != 0 && m_style.unit[0] && fullValText.find(m_style.unit) == std::wstring::npos) {
            fullValText += L" ";
            fullValText += m_style.unit;
        }

        float val_x = (m_style.value_canvas_x > 0.0f) ? m_style.value_canvas_x : x1;
        float val_y = (m_style.value_canvas_y > 0.0f) ? m_style.value_canvas_y : (y1 - (m_style.value_font_size > 0 ? m_style.value_font_size : 65.0f));
        float val_h = (y1 > val_y + 10.0f) ? (y1 - val_y - 2.0f) : ((m_style.value_font_size > 0.0f) ? m_style.value_font_size : 60.0f);
        D2D1_RECT_F valRect = D2D1::RectF(val_x, val_y, val_x + seg_w_total, val_y + val_h);
        FontCache::DrawTextOutlined(pD2D, fullValText.c_str(), m_pFmtValue, valRect, m_pTextBrush, m_pOutlineBrush, outline_w, DWRITE_TEXT_ALIGNMENT_LEADING);
    }

    // 3. Label text and range labels (0 / 100) below segments
    float ly = (m_style.label_canvas_y > 0.0f) ? m_style.label_canvas_y : (y1 + seg_h + 6.0f);
    float label_h = (m_style.label_font_size > 0.0f) ? (m_style.label_font_size * 1.25f) : 40.0f;
    float range_h = (m_style.range_font_size > 0.0f) ? (m_style.range_font_size * 1.25f) : 40.0f;

    if (m_style.show_label && m_pFmtLabel && m_style.label[0]) {
        // Upper label
        std::wstring upperLabel = m_style.label;
        for (auto& c : upperLabel) c = towupper(c);

        float lx = (m_style.label_canvas_x > 0.0f) ? m_style.label_canvas_x : (x1 + seg_w_total * 0.5f);
        D2D1_RECT_F labelRect = D2D1::RectF(lx - 250.0f, ly, lx + 250.0f, ly + label_h);
        FontCache::DrawTextOutlined(pD2D, upperLabel.c_str(), m_pFmtLabel, labelRect, m_pTextBrush, m_pOutlineBrush, outline_w * 0.8f, DWRITE_TEXT_ALIGNMENT_CENTER);
    }

    // Range min/max labels (0 at left, 100 at right)
    IDWriteTextFormat* pFmtR = m_pFmtRange ? m_pFmtRange : m_pFmtLabel;
    if (pFmtR) {
        if (m_style.show_min) {
            D2D1_RECT_F minRect = D2D1::RectF(x1, ly, x1 + 80.0f, ly + range_h);
            FontCache::DrawTextOutlined(pD2D, L"0", pFmtR, minRect, m_pDimBrush, m_pOutlineBrush, outline_w * 0.8f, DWRITE_TEXT_ALIGNMENT_LEADING);
        }
        if (m_style.show_max) {
            D2D1_RECT_F maxRect = D2D1::RectF(x1 + seg_w_total - 100.0f, ly, x1 + seg_w_total, ly + range_h);
            FontCache::DrawTextOutlined(pD2D, L"100", pFmtR, maxRect, m_pDimBrush, m_pOutlineBrush, outline_w * 0.8f, DWRITE_TEXT_ALIGNMENT_TRAILING);
        }
    }
}

// Reference contract (bar.py _render_segments / _build_seg_base_layer, ss=1):
// non-anti-aliased rounded rectangles on integer pixel boxes, a (0,0,0,75)
// shadow offset by 1 px under every inactive segment, gradient colour by scale
// position, value/label/range texts with PIL anchors clamped to the raster.
void SegmentBarIndicator::RenderRef(ID2D1DeviceContext* pD2D, const ScHFrameState& state) {
    const int n = std::max(2, (int)m_style.segments);
    const float span = (m_style.max_val - m_style.min_val) > 1e-6f ? (m_style.max_val - m_style.min_val) : 100.0f;
    const bool has_val = state.garmin_battery_str[0] && strcmp(state.garmin_battery_str, "--") != 0;
    const float frac = std::max(0.0f, std::min(1.0f, (state.garmin_battery_pct - m_style.min_val) / span));
    const int active = has_val ? ((frac <= 0.0f) ? 0 : std::min(n, (int)std::ceil(frac * n - 1e-12f))) : 0;
    // Everything drawn below depends only on the style, `active` and the displayed value text (48 changes in a
    // 4558-frame clip): render it once into a device-space bitmap and copy it in between (static_layer_cache.h).
    wchar_t wVal[64];
    if (has_val) swprintf_s(wVal, L"%.*f%s", std::max(0, (int)m_style.value_decimals), state.garmin_battery_pct, m_style.value_suffix);
    else wcscpy_s(wVal, L"--");
    uint64_t sig = 1469598103934665603ull;
    auto mix = [&](uint64_t v) { sig ^= v; sig *= 1099511628211ull; };
    mix((uint64_t)active); mix(has_val ? 1u : 0u);
    for (const wchar_t* p = wVal; *p; ++p) mix((uint64_t)*p);
    // Production default (approved 2026-11-06): the bar itself is pixel-exact; the changed draw history shifts single
    // anti-aliased pixels (max 1/255) of later rotated widgets (lean). SC_H_NVIDIA_SEGBAR_CACHE=0 draws directly.
    static const std::string seg_mode = sc_h_nvenc_env("SC_H_NVIDIA_SEGBAR_CACHE", "TELEM_NVIDIA_SEGBAR_CACHE").value_or("");
    if ((!seg_mode.empty() && seg_mode[0] == '0') || !DrawCachedStatic(pD2D, m_refLayer, sig, 'S', [&]() { RenderRefBody(pD2D, state, active, has_val); }))
        RenderRefBody(pD2D, state, active, has_val);
}

void SegmentBarIndicator::RenderRefBody(ID2D1DeviceContext* pD2D, const ScHFrameState& state, int active, bool has_val) {
    const int n = std::max(2, (int)m_style.segments);

    const uint32_t c0 = m_style.active_color_start, c1 = m_style.active_color_end;
    auto ch = [](uint32_t c, int sh) { return (float)((c >> sh) & 0xFF); };
    ID2D1SolidColorBrush* pBrush = nullptr;
    ProfileHudResource([&]() { return pD2D->CreateSolidColorBrush(D2D1::ColorF(0, 0, 0, 1.0f), &pBrush); });
    if (!pBrush) return;

    D2D1_ANTIALIAS_MODE oldAa = pD2D->GetAntialiasMode();
    pD2D->SetAntialiasMode(D2D1_ANTIALIAS_MODE_ALIASED);   // PIL rounded_rectangle has no AA
    const float r = m_style.seg_radius;
    auto segRect = [&](int i, float off) {
        const float p = (float)i / (float)std::max(1, n - 1);
        const float h_mult = m_style.grow_height ? (m_style.grow_start + (1.0f - m_style.grow_start) * p) : 1.0f;
        const float sh = std::max(2.0f, std::round(m_style.seg_area_h * h_mult));
        const float x1 = std::round(m_style.seg_x0 + i * (m_style.seg_w_f + m_style.seg_gap));
        const float x2 = std::round(m_style.seg_x0 + i * (m_style.seg_w_f + m_style.seg_gap) + m_style.seg_w_f - 1.0f);
        const float y2 = m_style.seg_bottom, y1 = y2 - sh;
        return D2D1::RoundedRect(D2D1::RectF(x1 + off, y1 + off, x2 + 1.0f + off, y2 + 1.0f + off), r, r);
    };
    const bool diag_seg = !DiagSkip('G');
    // bar.py _build_seg_base_layer: shadow and inactive fills replace the raster pixels (aliased, no blending).
    const D2D1_PRIMITIVE_BLEND oldBlend = pD2D->GetPrimitiveBlend();
    if (m_pil_replace) pD2D->SetPrimitiveBlend(D2D1_PRIMITIVE_BLEND_COPY);
    for (int i = 0; i < n && diag_seg; ++i) {
        D2D1_ROUNDED_RECT sh = segRect(i, m_style.shadow_off);
        pBrush->SetColor(D2D1::ColorF(0, 0, 0, 75.0f / 255.0f));
        pD2D->FillRoundedRectangle(&sh, pBrush);
        D2D1_ROUNDED_RECT rr = segRect(i, 0.0f);
        pD2D->FillRoundedRectangle(&rr, m_pInactiveBrush);
    }
    if (m_pil_replace) pD2D->SetPrimitiveBlend(oldBlend);
    for (int i = 0; i < active && diag_seg; ++i) {
        const float p = (float)i / (float)std::max(1, n - 1);
        auto lerp = [&](int shf) { return std::round(ch(c0, shf) + (ch(c1, shf) - ch(c0, shf)) * p) / 255.0f; };
        pBrush->SetColor(D2D1::ColorF(lerp(16), lerp(8), lerp(0), 1.0f));
        D2D1_ROUNDED_RECT rr = segRect(i, 0.0f);
        pD2D->FillRoundedRectangle(&rr, pBrush);
    }
    pD2D->SetAntialiasMode(oldAa);
    pBrush->Release();

    if (DiagSkip('X')) return;
    const D2D1_RECT_F raster = D2D1::RectF(m_style.raster_x0, m_style.raster_y0, m_style.raster_x1, m_style.raster_y1);
    IDWriteTextFormat* pFmtR = m_pFmtRange ? m_pFmtRange : m_pFmtLabel;
    if (pFmtR && m_style.show_min && m_style.min_text[0])
        FontCache::DrawTextPil(pD2D, m_style.min_text, pFmtR, m_style.range_left_x, m_style.range_y, 'l', 'a', m_pDimBrush, m_pOutlineBrush, m_style.text_stroke, &raster);
    if (pFmtR && m_style.show_max && m_style.max_text[0])
        FontCache::DrawTextPil(pD2D, m_style.max_text, pFmtR, m_style.range_right_x, m_style.range_y, 'r', 'a', m_pDimBrush, m_pOutlineBrush, m_style.text_stroke, &raster);
    if (m_style.show_label && m_style.label[0] && m_pFmtLabel)
        FontCache::DrawTextPil(pD2D, m_style.label, m_pFmtLabel, m_style.label_x, m_style.label_y, (char)m_style.label_anchor_h,
                               (char)m_style.label_anchor_v, m_pTextBrush, m_pOutlineBrush, m_style.text_stroke, &raster);
    if (m_style.show_value && m_pFmtValue) {
        wchar_t wVal[64];
        if (has_val) swprintf_s(wVal, L"%.*f%s", std::max(0, (int)m_style.value_decimals), state.garmin_battery_pct, m_style.value_suffix);
        else wcscpy_s(wVal, L"--");
        FontCache::DrawTextPil(pD2D, wVal, m_pFmtValue, m_style.value_x, m_style.value_y, (char)m_style.value_anchor_h, 'a',
                               m_pTextBrush, m_pOutlineBrush, m_style.text_stroke, &raster);
    }
}
