#include "chart_indicator.h"
#include <algorithm>
#include <cmath>

ChartIndicator::ChartIndicator(const TelemIndicatorDesc& desc, FontCache* pFontCache)
    : m_key(desc.key)
    , m_style(desc.style.chart)
    , m_cx(desc.x)
    , m_cy(desc.y)
    , m_width(desc.width)
    , m_height(desc.height)
    , m_rotation(desc.rotation)
    , m_alpha(desc.alpha)
    , m_z_order(desc.z_order)
    , m_pFontCache(pFontCache)
    , m_pD2DFactory(nullptr)
    , m_pLineBrush(nullptr)
    , m_pFillBrush(nullptr)
    , m_pGridBrush(nullptr)
    , m_pTextBrush(nullptr)
    , m_pDimTextBrush(nullptr)
    , m_pCursorBrush(nullptr)
    , m_pOutlineBrush(nullptr)
    , m_pFmtHeader(nullptr)
    , m_pFmtAxis(nullptr)
    , m_pFmtValue(nullptr)
{
}

ChartIndicator::~ChartIndicator() {
    DiscardDeviceResources();
}

void ChartIndicator::SetSamples(const float* samples, uint32_t count) {
    if (samples && count > 0) {
        m_samples.assign(samples, samples + count);
    } else {
        m_samples.clear();
    }
}

bool ChartIndicator::CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) {
    DiscardDeviceResources();

    if (!pD2D || !pDWrite || !m_pFontCache) return false;

    pD2D->GetFactory(&m_pD2DFactory);

    // Brushes
    uint32_t lineCol = m_style.line_color ? m_style.line_color : 0xFFFF0000;
    pD2D->CreateSolidColorBrush(ColorFromHex(lineCol), &m_pLineBrush);

    uint32_t fillCol = m_style.fill_color ? m_style.fill_color : lineCol;
    D2D1_COLOR_F fc = ColorFromHex(fillCol);
    float fa = m_style.fill_alpha;
    if (fa > 1.0f) fa /= 255.0f;
    if (fa <= 0.0f) fa = 0.35f;
        fc.a = std::max(0.0f, std::min(1.0f, fa));
    pD2D->CreateSolidColorBrush(fc, &m_pFillBrush);

    uint32_t gridCol = m_style.grid_color ? m_style.grid_color : 0xFF444444;
    pD2D->CreateSolidColorBrush(ColorFromHex(gridCol), &m_pGridBrush);
    pD2D->CreateSolidColorBrush(ColorFromHex(m_style.text_color ? m_style.text_color : 0xFFFFFFFF), &m_pTextBrush);
    pD2D->CreateSolidColorBrush(D2D1::ColorF(0.85f, 0.85f, 0.85f, 0.80f), &m_pDimTextBrush);
    pD2D->CreateSolidColorBrush(D2D1::ColorF(1.0f, 1.0f, 1.0f, 0.90f), &m_pCursorBrush);
    pD2D->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.0f, 0.0f, 1.0f), &m_pOutlineBrush);

    const wchar_t* family = m_style.font_family[0] ? m_style.font_family : L"Arial";

    m_pFmtHeader = m_pFontCache->GetFormat(family, m_style.header_font_size > 0 ? m_style.header_font_size : 46.0f, DWRITE_FONT_WEIGHT_SEMI_BOLD);
    m_pFmtAxis = m_pFontCache->GetFormat(family, m_style.axis_font_size > 0 ? m_style.axis_font_size : 32.0f);
    m_pFmtValue = m_pFontCache->GetFormat(family, m_style.value_font_size > 0 ? m_style.value_font_size : 50.0f, DWRITE_FONT_WEIGHT_BOLD);

    return (m_pLineBrush && m_pFillBrush && m_pGridBrush && m_pTextBrush && m_pOutlineBrush);
}

void ChartIndicator::DiscardDeviceResources() {
    if (m_pStaticBmp) { m_pStaticBmp->Release(); m_pStaticBmp = nullptr; }
    if (m_pStaticBmpStraight) { m_pStaticBmpStraight->Release(); m_pStaticBmpStraight = nullptr; }
    if (m_pD2DFactory) { m_pD2DFactory->Release(); m_pD2DFactory = nullptr; }
    if (m_pLineBrush) { m_pLineBrush->Release(); m_pLineBrush = nullptr; }
    if (m_pFillBrush) { m_pFillBrush->Release(); m_pFillBrush = nullptr; }
    if (m_pGridBrush) { m_pGridBrush->Release(); m_pGridBrush = nullptr; }
    if (m_pTextBrush) { m_pTextBrush->Release(); m_pTextBrush = nullptr; }
    if (m_pDimTextBrush) { m_pDimTextBrush->Release(); m_pDimTextBrush = nullptr; }
    if (m_pCursorBrush) { m_pCursorBrush->Release(); m_pCursorBrush = nullptr; }
    if (m_pOutlineBrush) { m_pOutlineBrush->Release(); m_pOutlineBrush = nullptr; }
    m_pFmtHeader = nullptr;
    m_pFmtAxis = nullptr;
    m_pFmtValue = nullptr;
}

void ChartIndicator::Render(ID2D1DeviceContext* pD2D, const TelemFrameState& state) {
    if (!pD2D || !m_pLineBrush || !m_pFillBrush) return;
    if (m_style.ref_chart && m_static_w > 0) {
        RenderRef(pD2D, state);
        return;
    }

    float hw = m_width * 0.5f;
    float hh = m_height * 0.5f;

    float x1 = m_cx - hw;
    float x2 = m_cx + hw;
    float y1 = m_cy - hh;

    float header_h = 55.0f;
    float plot_x1 = (m_style.plot_canvas_x1 > 0.0f) ? m_style.plot_canvas_x1 : (x1 + 75.0f);
    float plot_x2 = (m_style.plot_canvas_x2 > 0.0f) ? m_style.plot_canvas_x2 : (x2 - 25.0f);
    float plot_y1 = (m_style.plot_canvas_y1 > 0.0f) ? m_style.plot_canvas_y1 : (y1 + header_h);
    float plot_y2 = (m_style.plot_canvas_y2 > 0.0f) ? m_style.plot_canvas_y2 : (plot_y1 + 350.0f);

    float outline_w = m_style.outline_width > 0 ? m_style.outline_width : 6.0f;

    // 1. Static: Grid lines & Axis labels
    if (m_style.show_grid) {
        int count = m_style.label_count >= 2 ? m_style.label_count : 4;
        for (int i = 0; i < count; ++i) {
            float frac = (float)i / (float)(count - 1);
            float gy = plot_y2 - frac * (plot_y2 - plot_y1);
            pD2D->DrawLine(D2D1::Point2F(plot_x1, gy), D2D1::Point2F(plot_x2, gy), m_pGridBrush, 2.0f);

            if (m_pFmtAxis) {
                float y_val = m_style.min_val + frac * (m_style.max_val - m_style.min_val);
                wchar_t wAxis[32];
                swprintf_s(wAxis, L"%.0f", (float)std::round(y_val));
                D2D1_RECT_F axisRect = D2D1::RectF(plot_x1 - 120.0f, gy - 16.0f, plot_x1 - 10.0f, gy + 16.0f);
                FontCache::DrawTextOutlined(pD2D, wAxis, m_pFmtAxis, axisRect, m_pDimTextBrush, m_pOutlineBrush, outline_w * 0.7f, DWRITE_TEXT_ALIGNMENT_TRAILING);
            }
        }
    }

    // Time axis labels along bottom (5 ticks)
    if (m_pFmtAxis) {
        float duration_s = (float)(m_samples.size() > 1 ? m_samples.size() : 3600);
        for (int i = 0; i < 5; ++i) {
            float frac_x = (float)i / 4.0f;
            float tx = plot_x1 + frac_x * (plot_x2 - plot_x1);
            float sec = frac_x * duration_s;
            int total_sec = (int)std::round(sec);
            int m = total_sec / 60;
            int s = total_sec % 60;
            wchar_t wTick[32];
            if (duration_s >= 3600.0f) {
                int h = m / 60;
                m = m % 60;
                swprintf_s(wTick, L"%d:%02d", h, m);
            } else {
                swprintf_s(wTick, L"%02d:%02d", m, s);
            }
            D2D1_RECT_F tRect = D2D1::RectF(tx - 40.0f, plot_y2 + 6.0f, tx + 40.0f, plot_y2 + 32.0f);
            FontCache::DrawTextOutlined(pD2D, wTick, m_pFmtAxis, tRect, m_pDimTextBrush, m_pOutlineBrush, outline_w * 0.7f, DWRITE_TEXT_ALIGNMENT_CENTER);
        }
    }

    // 2. Static/Header: Title & Live Value Text
    float hdr_x = (m_style.header_canvas_x > 0.0f) ? m_style.header_canvas_x : plot_x1;
    float hdr_y = (m_style.header_canvas_y > 0.0f) ? m_style.header_canvas_y : (plot_y1 - 65.0f);

    if (m_style.label[0] && m_pFmtHeader) {
        D2D1_RECT_F titleRect = D2D1::RectF(hdr_x, hdr_y, hdr_x + 500.0f, hdr_y + header_h);
        FontCache::DrawTextOutlined(pD2D, m_style.label, m_pFmtHeader, titleRect, m_pTextBrush, m_pOutlineBrush, outline_w, DWRITE_TEXT_ALIGNMENT_LEADING);
    }

    const char* val_str = "";
    if (m_key == "fit_heart_rate_text" || m_style.telemetry_field == TELEM_FIELD_HEART_RATE) {
        val_str = state.hr_str;
    } else if (m_key == "fit_cadence_text" || m_style.telemetry_field == TELEM_FIELD_CADENCE) {
        val_str = state.cad_str;
    }

    float val_x = (m_style.value_canvas_x > 0.0f) ? m_style.value_canvas_x : plot_x2;
    float val_y = (m_style.value_canvas_y > 0.0f) ? m_style.value_canvas_y : hdr_y;

    if (m_pFmtValue) {
        std::wstring fullValText;
        if (val_str && val_str[0]) {
            wchar_t wVal[64] = { 0 };
            MultiByteToWideChar(CP_UTF8, 0, val_str, -1, wVal, 64);
            fullValText = wVal;
        } else {
            fullValText = L"--";
        }
        if (m_style.unit[0]) {
            fullValText += L" ";
            fullValText += m_style.unit;
        }

        D2D1_RECT_F valRect = D2D1::RectF(val_x - 350.0f, val_y, val_x, val_y + header_h);
        FontCache::DrawTextOutlined(pD2D, fullValText.c_str(), m_pFmtValue, valRect, m_pTextBrush, m_pOutlineBrush, outline_w, DWRITE_TEXT_ALIGNMENT_TRAILING);
    }

    // 3. Static/Dynamic: Full History curve & Cursor
    if (m_samples.size() >= 2 && m_pD2DFactory) {
        float span_y = m_style.max_val - m_style.min_val;
        if (span_y <= 0.001f) span_y = 1.0f;

        float first_val = m_samples[0];
        float first_frac_y = std::max(0.0f, std::min(1.0f, (first_val - m_style.min_val) / span_y));
        float first_y = plot_y2 - first_frac_y * (plot_y2 - plot_y1);

        // Fill geometry (closed polygon down to plot_y2)
        ID2D1PathGeometry* pFillPath = nullptr;
        HRESULT hr = m_pD2DFactory->CreatePathGeometry(&pFillPath);
        if (SUCCEEDED(hr) && pFillPath) {
            ID2D1GeometrySink* pSink = nullptr;
            hr = pFillPath->Open(&pSink);
            if (SUCCEEDED(hr) && pSink) {
                pSink->BeginFigure(D2D1::Point2F(plot_x1, plot_y2), D2D1_FIGURE_BEGIN_FILLED);
                pSink->AddLine(D2D1::Point2F(plot_x1, first_y));

                float last_x = plot_x1;
                for (size_t s = 1; s < m_samples.size(); ++s) {
                    float frac_x = (float)s / (float)(m_samples.size() - 1);
                    float sx = plot_x1 + frac_x * (plot_x2 - plot_x1);
                    float val = m_samples[s];
                    float frac_y = std::max(0.0f, std::min(1.0f, (val - m_style.min_val) / span_y));
                    float sy = plot_y2 - frac_y * (plot_y2 - plot_y1);
                    pSink->AddLine(D2D1::Point2F(sx, sy));
                    last_x = sx;
                }
                pSink->AddLine(D2D1::Point2F(last_x, plot_y2));
                pSink->EndFigure(D2D1_FIGURE_END_CLOSED);
                pSink->Close();

                pD2D->FillGeometry(pFillPath, m_pFillBrush);
                pSink->Release();
            }
            pFillPath->Release();
        }

        // Line stroke geometry (open curve along data points only)
        ID2D1PathGeometry* pLinePath = nullptr;
        hr = m_pD2DFactory->CreatePathGeometry(&pLinePath);
        if (SUCCEEDED(hr) && pLinePath) {
            ID2D1GeometrySink* pSink = nullptr;
            hr = pLinePath->Open(&pSink);
            if (SUCCEEDED(hr) && pSink) {
                pSink->BeginFigure(D2D1::Point2F(plot_x1, first_y), D2D1_FIGURE_BEGIN_HOLLOW);
                for (size_t s = 1; s < m_samples.size(); ++s) {
                    float frac_x = (float)s / (float)(m_samples.size() - 1);
                    float sx = plot_x1 + frac_x * (plot_x2 - plot_x1);
                    float val = m_samples[s];
                    float frac_y = std::max(0.0f, std::min(1.0f, (val - m_style.min_val) / span_y));
                    float sy = plot_y2 - frac_y * (plot_y2 - plot_y1);
                    pSink->AddLine(D2D1::Point2F(sx, sy));
                }
                pSink->EndFigure(D2D1_FIGURE_END_OPEN);
                pSink->Close();

                pD2D->DrawGeometry(pLinePath, m_pLineBrush, 2.5f);
                pSink->Release();
            }
            pLinePath->Release();
        }

        // Dynamic Cursor vertical line & dot
        float progress = std::max(0.0f, std::min(1.0f, state.activity_progress));
        float cur_x = plot_x1 + progress * (plot_x2 - plot_x1);
        size_t s_idx = (size_t)std::round(progress * (m_samples.size() - 1));
        if (s_idx >= m_samples.size()) s_idx = m_samples.size() - 1;

        float cur_frac_y = std::max(0.0f, std::min(1.0f, (m_samples[s_idx] - m_style.min_val) / span_y));
        float cur_y = plot_y2 - cur_frac_y * (plot_y2 - plot_y1);

        if (!m_pCursorBrush) {
            pD2D->CreateSolidColorBrush(D2D1::ColorF(1.0f, 1.0f, 1.0f, 0.85f), &m_pCursorBrush);
        }

        if (m_pCursorBrush) {
            pD2D->DrawLine(D2D1::Point2F(cur_x, plot_y1), D2D1::Point2F(cur_x, plot_y2), m_pCursorBrush, 2.0f);

            D2D1_ELLIPSE dot = D2D1::Ellipse(D2D1::Point2F(cur_x, cur_y), 5.0f, 5.0f);
            pD2D->FillEllipse(&dot, m_pCursorBrush);
            pD2D->DrawEllipse(&dot, m_pLineBrush, 1.5f);
        }
    }
}


void ChartIndicator::SetCursorTrack(bool x_axis, const float* values, uint32_t count) {
    (x_axis ? m_track_x : m_track_y).assign(values, values + count);
}

void ChartIndicator::SetStatic(const uint8_t* rgba, uint32_t width, uint32_t height, float x, float y) {
    m_static_w = width; m_static_h = height; m_static_x = x; m_static_y = y;
    m_static_pbgra.resize((size_t)width * height * 4);
    m_static_sbgra.resize((size_t)width * height * 4);
    for (size_t i = 0; i < (size_t)width * height; ++i) {
        const uint32_t a = rgba[i * 4 + 3];
        m_static_pbgra[i * 4 + 0] = (uint8_t)((rgba[i * 4 + 2] * a + 127) / 255);
        m_static_pbgra[i * 4 + 1] = (uint8_t)((rgba[i * 4 + 1] * a + 127) / 255);
        m_static_pbgra[i * 4 + 2] = (uint8_t)((rgba[i * 4 + 0] * a + 127) / 255);
        m_static_pbgra[i * 4 + 3] = (uint8_t)a;
        m_static_sbgra[i * 4 + 0] = a ? rgba[i * 4 + 2] : 0;
        m_static_sbgra[i * 4 + 1] = a ? rgba[i * 4 + 1] : 0;
        m_static_sbgra[i * 4 + 2] = a ? rgba[i * 4 + 0] : 0;
        m_static_sbgra[i * 4 + 3] = (uint8_t)a;
    }
    if (m_pStaticBmp) { m_pStaticBmp->Release(); m_pStaticBmp = nullptr; }
    if (m_pStaticBmpStraight) { m_pStaticBmpStraight->Release(); m_pStaticBmpStraight = nullptr; }
}

// chart.py split contract: static layer 1:1, cursor = _draw_post_paste_cursor()
// (a (200,200,200,157) line that REPLACES pixels, width max(2, thickness), then a
// white dot outlined in the line colour), value text right-aligned on its ink box.
void ChartIndicator::RenderRef(ID2D1DeviceContext* pD2D, const TelemFrameState& state) {
    if (!m_pStaticBmp && !m_static_pbgra.empty()) {
        D2D1_BITMAP_PROPERTIES bp = D2D1::BitmapProperties(D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED));
        pD2D->CreateBitmap(D2D1::SizeU(m_static_w, m_static_h), m_static_pbgra.data(), m_static_w * 4, &bp, &m_pStaticBmp);
    }
    if (g_hud_straight_output && !m_pStaticBmpStraight && !m_static_sbgra.empty()) {
        // Straight colour stored in a "premultiplied" container: drawn 1:1 onto the empty HUD the
        // target receives straight colour, which is what VideoProcessorBlt expects.
        D2D1_BITMAP_PROPERTIES bp = D2D1::BitmapProperties(D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED));
        pD2D->CreateBitmap(D2D1::SizeU(m_static_w, m_static_h), m_static_sbgra.data(), m_static_w * 4, &bp, &m_pStaticBmpStraight);
    }
    ID2D1Bitmap* pLayer = (g_hud_straight_output && m_pStaticBmpStraight) ? m_pStaticBmpStraight : m_pStaticBmp;
    if (pLayer) {
        D2D1_RECT_F dst = D2D1::RectF(m_static_x, m_static_y, m_static_x + m_static_w, m_static_y + m_static_h);
        pD2D->DrawBitmap(pLayer, &dst, 1.0f, D2D1_BITMAP_INTERPOLATION_MODE_NEAREST_NEIGHBOR);
    }

    const uint32_t fi = state.frame_index;
    if (fi < m_track_x.size() && fi < m_track_y.size() && std::isfinite(m_track_x[fi]) && std::isfinite(m_track_y[fi])) {
        const float cx = m_track_x[fi], cy = m_track_y[fi];
        ID2D1SolidColorBrush* pB = nullptr;
        // COPY writes the premultiplied brush colour; in straight mode pre-divide so 200/157 lands as-is.
        const float cc = g_hud_straight_output ? (200.0f / 157.0f) : (200.0f / 255.0f);
        pD2D->CreateSolidColorBrush(D2D1::ColorF(cc, cc, cc, 157 / 255.0f), &pB);
        if (pB) {
            // PIL line(width=w) at x fills columns [round(x) - (w-1)//2, +w), rows plot_top..plot_bottom
            const float w = std::max(2.0f, m_style.cursor_w);
            const float x0 = std::round(cx) - std::floor((w - 1.0f) * 0.5f);
            D2D1_RECT_F r = D2D1::RectF(std::max(x0, m_style.clip_left), std::round(m_style.plot_top),
                                        std::min(x0 + w, m_style.clip_right), std::round(m_style.plot_bottom) + 1.0f);
            D2D1_ANTIALIAS_MODE aa = pD2D->GetAntialiasMode();
            pD2D->SetAntialiasMode(D2D1_ANTIALIAS_MODE_ALIASED);
            pD2D->SetPrimitiveBlend(D2D1_PRIMITIVE_BLEND_COPY);
            pD2D->FillRectangle(&r, pB);
            pD2D->SetPrimitiveBlend(D2D1_PRIMITIVE_BLEND_SOURCE_OVER);
            pD2D->SetAntialiasMode(aa);
            // dot: PIL ellipse (x-r, y-r, x+r, y+r), white fill, 1 px outline in the line colour
            const float dr = m_style.dot_r;
            D2D1_ELLIPSE e = D2D1::Ellipse(D2D1::Point2F(cx + 0.5f, cy + 0.5f), dr + 0.5f, dr + 0.5f);
            D2D1_RECT_F clip = D2D1::RectF(m_style.clip_left, m_style.clip_top, m_style.clip_right, m_style.clip_bottom);
            pD2D->PushAxisAlignedClip(clip, D2D1_ANTIALIAS_MODE_ALIASED);
            pB->SetColor(D2D1::ColorF(1.0f, 1.0f, 1.0f, 1.0f));
            pD2D->FillEllipse(&e, pB);
            pB->SetColor(ColorFromHex(m_style.dot_outline_color | 0xFF000000));
            D2D1_ELLIPSE eo = D2D1::Ellipse(D2D1::Point2F(cx + 0.5f, cy + 0.5f), dr, dr);
            pD2D->DrawEllipse(&eo, pB, 1.0f);
            pD2D->PopAxisAlignedClip();
            pB->Release();
        }
    }

    if (m_pFmtValue) {
        float raw = 0.0f;
        const char* vs = "--";
        if (m_style.telemetry_field == 3) { raw = state.heart_rate_bpm; vs = state.hr_str; }
        else { raw = state.cadence_rpm; vs = state.cad_str; }
        wchar_t wVal[64];
        if (vs && vs[0] && strcmp(vs, "--") != 0)
            swprintf_s(wVal, L"%.*f%s", std::max(0, (int)m_style.value_decimals), raw, m_style.value_suffix);
        else
            swprintf_s(wVal, L"--%s", m_style.value_suffix);
        FontCache::DrawTextPil(pD2D, wVal, m_pFmtValue, m_style.value_right_x, m_style.value_top_y, 'R', 'a',
                               m_pTextBrush, m_pOutlineBrush, m_style.text_stroke, nullptr, 1.0f);
    }
}
