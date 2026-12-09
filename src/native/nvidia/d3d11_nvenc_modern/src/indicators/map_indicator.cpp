#include "hud_profile_counters.h"
#include "map_indicator.h"
#include "diag_skip.h"
#include "map_timing.h"
#include "../sc_h_nvenc_env.h"
#include <cstring>
#include <d2d1_2.h>

// Experiments, diagnostics only (unset = production path): SC_H_NV_MAP_EXP (or TELEM_NV_MAP_EXP)=<letters>
//   C record the pitched source on a separate device context (no SetTarget switch on the HUD context)
//   U reuse the previous command list while the map state is bit-identical
//   K like U and additionally set D2D1_PROPERTY_CACHED on the pitch effect
//   G draw the route through an ID2D1GeometryRealization of the whole route (built once)
static bool MapExp(char c) {
    static const std::string val = sc_h_nvenc_env("SC_H_NV_MAP_EXP", "TELEM_NV_MAP_EXP").value_or("");
    return !val.empty() && val.find(c) != std::string::npos;
}

#ifdef SC_H_NVENC_ENABLE_ROUTE_CULL
// Route window used when SC_H_NV_MAP_ROUTE_CULL is unset: Q (per-frame preimage quad, production since 2026-11-06,
// user-approved track-edge AA differences <= 9/255). SC_H_NV_MAP_ROUTE_CULL=1 restores the legacy square window.
static constexpr char kRouteCullDefault = 'Q';
#endif
#include <iostream>

MapIndicator::MapIndicator(const ScHIndicatorDesc& desc)
    : m_desc(desc)
    , m_key(desc.key)
    , m_pD2D(nullptr)
    , m_pWicFactory(nullptr)
    , m_pTrackBrush(nullptr)
    , m_pMarkerBrush(nullptr)
    , m_pMarkerBorderBrush(nullptr)
    , m_pBorderBrush(nullptr)
    , m_pBgBrush(nullptr)
    , m_pTrackStrokeStyle(nullptr)
    , m_pPitchFx(nullptr)
    , m_pLayer(nullptr)
    , m_pRouteGeometry(nullptr)
    , m_pDWriteFactory(nullptr)
    , m_pAttributionFormat(nullptr)
    , m_pAttributionPillBrush(nullptr)
    , m_pAttributionTextBrush(nullptr)
    , m_cache_hits(0)
    , m_cache_misses(0)
    , m_peak_vram_bytes(0)
{
}

MapIndicator::~MapIndicator() {
    DiscardDeviceResources();
    if (m_pWicFactory) {
        m_pWicFactory->Release();
        m_pWicFactory = nullptr;
    }
}

void MapIndicator::SetRoute(const double* lats, const double* lons, uint32_t count) {
    m_route_lat_lon.clear();
    if (lats && lons && count > 0) {
        m_route_lat_lon.reserve(count);
        for (uint32_t i = 0; i < count; ++i) {
            m_route_lat_lon.push_back({ lats[i], lons[i] });
        }
    }

    if (m_pD2D) {
        ID2D1Factory* pFactory = nullptr;
        m_pD2D->GetFactory(&pFactory);
        if (pFactory) {
            BuildRouteGeometry(pFactory);
            pFactory->Release();
        }
    }
}

bool MapIndicator::PreloadTile(int32_t z, int32_t x, int32_t y, const void* data, uint32_t size_bytes) {
    if (!data || size_bytes == 0) return false;

    if (m_pD2D) {
        return DecodeTileToBitmap(z, x, y, data, size_bytes);
    } else {
        auto key = std::make_tuple(z, x, y);
        const uint8_t* bytePtr = static_cast<const uint8_t*>(data);
        m_pending_tiles[key] = std::vector<uint8_t>(bytePtr, bytePtr + size_bytes);
        return true;
    }
}

void MapIndicator::GetCacheStats(ScHMapCacheStats& out_stats) const {
    out_stats.total_tiles = (uint32_t)(m_tile_bitmaps.size() + m_pending_tiles.size());
    out_stats.decoded_tiles = (uint32_t)m_tile_bitmaps.size();
    out_stats.cache_hits = m_cache_hits;
    out_stats.cache_misses = m_cache_misses;
    out_stats.vram_bytes = (uint64_t)m_tile_bitmaps.size() * 256 * 256 * 4;
    out_stats.peak_vram_bytes = m_peak_vram_bytes;
}

bool MapIndicator::CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) {
    (void)pDWrite;
    DiscardDeviceResources();
    if (!pD2D) return false;
    m_pD2D = pD2D;

    ProfileHudResource([&]() { return m_pD2D->CreateSolidColorBrush(ColorFromHex(m_desc.style.map.track_color), &m_pTrackBrush); });
    ProfileHudResource([&]() { return m_pD2D->CreateSolidColorBrush(ColorFromHex(m_desc.style.map.marker_color), &m_pMarkerBrush); });
    
    uint32_t markerBorderColor = m_desc.style.map.marker_border_color;
    if ((markerBorderColor & 0xFF000000) == 0) markerBorderColor = 0xDC000000;
    ProfileHudResource([&]() { return m_pD2D->CreateSolidColorBrush(ColorFromHex(markerBorderColor), &m_pMarkerBorderBrush); });

    uint32_t borderColor = m_desc.style.map.border_color;
    if ((borderColor & 0xFF000000) == 0) borderColor = 0xFF333333;
    ProfileHudResource([&]() { return m_pD2D->CreateSolidColorBrush(ColorFromHex(borderColor), &m_pBorderBrush); });

    ProfileHudResource([&]() { return m_pD2D->CreateSolidColorBrush(D2D1::ColorF(0.1176f, 0.1176f, 0.1176f, 1.0f), &m_pBgBrush); });

    ProfileHudResource([&]() { return m_pD2D->CreateLayer(nullptr, &m_pLayer); });

    // Statutory map attribution pill brushes & format
    ProfileHudResource([&]() { return m_pD2D->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.0f, 0.0f, 0.50f), &m_pAttributionPillBrush); });
    ProfileHudResource([&]() { return m_pD2D->CreateSolidColorBrush(D2D1::ColorF(0.941f, 0.941f, 0.941f, 1.0f), &m_pAttributionTextBrush); });
    m_pDWriteFactory = pDWrite;
    if (m_pDWriteFactory) {
        m_pDWriteFactory->AddRef();
        float factor = std::min(m_desc.style.map.width, m_desc.style.map.height) / 240.0f;
        float base_fs = std::max(9.0f, 8.5f * (factor > 0.0f ? factor : 1.0f));
        if (base_fs > 20.0f) base_fs = 20.0f;
        ProfileHudResource([&]() { return m_pDWriteFactory->CreateTextFormat(
            L"Arial",
            NULL,
            DWRITE_FONT_WEIGHT_NORMAL,
            DWRITE_FONT_STYLE_NORMAL,
            DWRITE_FONT_STRETCH_NORMAL,
            base_fs,
            L"en-us",
            &m_pAttributionFormat
        ); });
    }

    ID2D1Factory* pFactory = nullptr;
    m_pD2D->GetFactory(&pFactory);
    if (pFactory) {
        D2D1_STROKE_STYLE_PROPERTIES strokeProps = D2D1::StrokeStyleProperties(
            D2D1_CAP_STYLE_ROUND,
            D2D1_CAP_STYLE_ROUND,
            D2D1_CAP_STYLE_ROUND,
            D2D1_LINE_JOIN_ROUND
        );
        ProfileHudResource([&]() { return pFactory->CreateStrokeStyle(&strokeProps, nullptr, 0, &m_pTrackStrokeStyle); });

        BuildRouteGeometry(pFactory);
        pFactory->Release();
    }

    if (m_desc.style.map.has_pitch && SUCCEEDED(ProfileHudResource([&]() { return m_pD2D->CreateEffect(CLSID_D2D13DTransform, &m_pPitchFx); }))) {
        const float* hm = m_desc.style.map.pitch_h;
        // Row-vector 4x4 form of the 3x3 homography (x' = (a x + b y + c) / (g x + h y + i)).
        // D2D1_3DTRANSFORM_PROP_* (missing from the MinGW d2d1effects.h):
        // INTERPOLATION_MODE = 0, BORDER_MODE = 1, TRANSFORM_MATRIX = 2; INTERPOLATION_MODE_LINEAR = 1.
        const float m4[16] = {
            hm[0], hm[3], 0.0f, hm[6],
            hm[1], hm[4], 0.0f, hm[7],
            0.0f,  0.0f,  1.0f, 0.0f,
            hm[2], hm[5], 0.0f, hm[8] };
        m_pPitchFx->SetValue(2, D2D1_PROPERTY_TYPE_MATRIX_4X4, (const BYTE*)m4, sizeof(m4));
        m_pPitchFx->SetValue(0, (UINT32)1);
        m_pPitchFx->SetValue(1, (UINT32)D2D1_BORDER_MODE_HARD);
    }

    // Decode any preloaded pending tiles
    if (!m_pending_tiles.empty()) {
        for (const auto& kv : m_pending_tiles) {
            int32_t z = std::get<0>(kv.first);
            int32_t x = std::get<1>(kv.first);
            int32_t y = std::get<2>(kv.first);
            DecodeTileToBitmap(z, x, y, kv.second.data(), (uint32_t)kv.second.size());
        }
        m_pending_tiles.clear();
    }

    return true;
}

void MapIndicator::DiscardDeviceResources() {
    MapT().Report();
    if (m_pRecDC) { m_pRecDC->Release(); m_pRecDC = nullptr; }
    if (m_pLastList) { m_pLastList->Release(); m_pLastList = nullptr; }
    if (m_pRouteRealization) { m_pRouteRealization->Release(); m_pRouteRealization = nullptr; }
    if (m_pPitchFx) { m_pPitchFx->Release(); m_pPitchFx = nullptr; }
    if (m_pTrackBrush) { m_pTrackBrush->Release(); m_pTrackBrush = nullptr; }
    if (m_pMarkerBrush) { m_pMarkerBrush->Release(); m_pMarkerBrush = nullptr; }
    if (m_pMarkerBorderBrush) { m_pMarkerBorderBrush->Release(); m_pMarkerBorderBrush = nullptr; }
    if (m_pBorderBrush) { m_pBorderBrush->Release(); m_pBorderBrush = nullptr; }
    if (m_pBgBrush) { m_pBgBrush->Release(); m_pBgBrush = nullptr; }
    if (m_pTrackStrokeStyle) { m_pTrackStrokeStyle->Release(); m_pTrackStrokeStyle = nullptr; }
    if (m_pLayer) { m_pLayer->Release(); m_pLayer = nullptr; }
    if (m_pRouteGeometry) { m_pRouteGeometry->Release(); m_pRouteGeometry = nullptr; }
#ifdef SC_H_NVENC_ENABLE_ROUTE_CULL
    if (m_pRouteCullGeom) { m_pRouteCullGeom->Release(); m_pRouteCullGeom = nullptr; }
    m_route_pts.clear();
    m_route_hull_mask.clear();
    m_cull_r = -1.0;
#endif
    if (m_pDWriteFactory) { m_pDWriteFactory->Release(); m_pDWriteFactory = nullptr; }
    if (m_pAttributionFormat) { m_pAttributionFormat->Release(); m_pAttributionFormat = nullptr; }
    if (m_pAttributionPillBrush) { m_pAttributionPillBrush->Release(); m_pAttributionPillBrush = nullptr; }
    if (m_pAttributionTextBrush) { m_pAttributionTextBrush->Release(); m_pAttributionTextBrush = nullptr; }

    for (auto& pair : m_tile_bitmaps) {
        if (pair.second) {
            pair.second->Release();
        }
    }
    m_tile_bitmaps.clear();
    m_pD2D = nullptr;
}

bool MapIndicator::DecodeTileToBitmap(int32_t z, int32_t x, int32_t y, const void* data, uint32_t size_bytes) {
    if (!m_pD2D || !data || size_bytes == 0) return false;

    if (!m_pWicFactory) {
        HRESULT hr = CoCreateInstance(
            CLSID_WICImagingFactory,
            NULL,
            CLSCTX_INPROC_SERVER,
            IID_PPV_ARGS(&m_pWicFactory)
        );
        if (FAILED(hr) || !m_pWicFactory) return false;
    }

    IWICStream* pStream = nullptr;
    HRESULT hr = ProfileHudResource([&]() { return m_pWicFactory->CreateStream(&pStream); });
    if (FAILED(hr) || !pStream) return false;

    hr = pStream->InitializeFromMemory(reinterpret_cast<BYTE*>(const_cast<void*>(data)), size_bytes);
    if (FAILED(hr)) {
        pStream->Release();
        return false;
    }

    IWICBitmapDecoder* pDecoder = nullptr;
    hr = ProfileHudResource([&]() { return m_pWicFactory->CreateDecoderFromStream(pStream, NULL, WICDecodeMetadataCacheOnDemand, &pDecoder); });
    pStream->Release();
    if (FAILED(hr) || !pDecoder) return false;

    IWICBitmapFrameDecode* pFrame = nullptr;
    hr = pDecoder->GetFrame(0, &pFrame);
    if (FAILED(hr) || !pFrame) {
        pDecoder->Release();
        return false;
    }

    IWICFormatConverter* pConverter = nullptr;
    hr = ProfileHudResource([&]() { return m_pWicFactory->CreateFormatConverter(&pConverter); });
    if (FAILED(hr) || !pConverter) {
        pFrame->Release();
        pDecoder->Release();
        return false;
    }

    hr = pConverter->Initialize(
        pFrame,
        GUID_WICPixelFormat32bppPBGRA,
        WICBitmapDitherTypeNone,
        NULL,
        0.0,
        WICBitmapPaletteTypeCustom
    );

    ID2D1Bitmap* pBitmap = nullptr;
    if (SUCCEEDED(hr)) {
        hr = ProfileHudResource([&]() { return m_pD2D->CreateBitmapFromWicBitmap(pConverter, NULL, &pBitmap); });
    }

    pConverter->Release();
    pFrame->Release();
    pDecoder->Release();

    if (SUCCEEDED(hr) && pBitmap) {
        auto key = std::make_tuple(z, x, y);
        auto it = m_tile_bitmaps.find(key);
        if (it != m_tile_bitmaps.end() && it->second) {
            it->second->Release();
        }
        m_tile_bitmaps[key] = pBitmap;
        if (m_pLastList) { m_pLastList->Release(); m_pLastList = nullptr; }
        uint64_t current_vram = (uint64_t)m_tile_bitmaps.size() * 256 * 256 * 4;
        if (current_vram > m_peak_vram_bytes) {
            m_peak_vram_bytes = current_vram;
        }
        return true;
    }
    return false;
}

void MapIndicator::BuildRouteGeometry(ID2D1Factory* pFactory) {
    if (m_pLastList) { m_pLastList->Release(); m_pLastList = nullptr; }
    if (m_pRouteRealization) { m_pRouteRealization->Release(); m_pRouteRealization = nullptr; }
    if (!pFactory || m_route_lat_lon.size() < 2) return;
    if (m_pRouteGeometry) {
        m_pRouteGeometry->Release();
        m_pRouteGeometry = nullptr;
    }

    int zoom = m_desc.style.map.zoom;
#ifdef SC_H_NVENC_ENABLE_ROUTE_CULL
    if (m_pRouteCullGeom) { m_pRouteCullGeom->Release(); m_pRouteCullGeom = nullptr; }
    m_cull_r = -1.0;
    m_route_pts.clear();
    m_route_pts.reserve(m_route_lat_lon.size());
#endif
    HRESULT hr = ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&m_pRouteGeometry); });
    if (FAILED(hr) || !m_pRouteGeometry) return;

    ID2D1GeometrySink* pSink = nullptr;
    hr = m_pRouteGeometry->Open(&pSink);
    if (FAILED(hr) || !pSink) {
        m_pRouteGeometry->Release();
        m_pRouteGeometry = nullptr;
        return;
    }

    pSink->SetFillMode(D2D1_FILL_MODE_WINDING);
    MercatorPoint p0 = LatLonToWorldPixels(m_route_lat_lon[0].first, m_route_lat_lon[0].second, zoom);
#ifdef SC_H_NVENC_ENABLE_ROUTE_CULL
    m_route_pts.push_back(D2D1::Point2F((float)p0.x, (float)p0.y));
#endif
    pSink->BeginFigure(D2D1::Point2F((float)p0.x, (float)p0.y), D2D1_FIGURE_BEGIN_HOLLOW);

    std::vector<D2D1_POINT_2F> points(m_route_lat_lon.size() - 1);
    for (size_t i = 1; i < m_route_lat_lon.size(); ++i) {
        MercatorPoint pt = LatLonToWorldPixels(m_route_lat_lon[i].first, m_route_lat_lon[i].second, zoom);
        points[i - 1] = D2D1::Point2F((float)pt.x, (float)pt.y);
#ifdef SC_H_NVENC_ENABLE_ROUTE_CULL
        m_route_pts.push_back(points[i - 1]);
#endif
    }
    pSink->AddLines(points.data(), (UINT32)points.size());
    pSink->EndFigure(D2D1_FIGURE_END_OPEN);
    pSink->Close();
    pSink->Release();

#ifdef SC_H_NVENC_ENABLE_ROUTE_CULL
    // Precompute the 2D convex hull vertices of m_route_pts. Preserving segments incident to
    // the hull vertices guarantees that the rotated widened bounding box of m_pRouteCullGeom
    // inside ID2D1CommandList (pPitchSource -> CLSID_D2D13DTransform) is 100% identical to
    // m_pRouteGeometry at every map rotation angle and translation, eliminating 1-LSB texel drift.
    m_route_hull_mask.assign(m_route_pts.size(), 0);
    if (m_route_pts.size() >= 3) {
        std::vector<size_t> order(m_route_pts.size());
        for (size_t i = 0; i < m_route_pts.size(); ++i) order[i] = i;
        std::sort(order.begin(), order.end(), [&](size_t a, size_t b) {
            const auto& pa = m_route_pts[a];
            const auto& pb = m_route_pts[b];
            return (pa.x < pb.x) || (pa.x == pb.x && pa.y < pb.y);
        });
        auto cross = [&](size_t o, size_t a, size_t b) -> double {
            const auto& O = m_route_pts[o];
            const auto& A = m_route_pts[a];
            const auto& B = m_route_pts[b];
            return (double)(A.x - O.x) * (double)(B.y - O.y) - (double)(A.y - O.y) * (double)(B.x - O.x);
        };
        std::vector<size_t> H;
        H.reserve(order.size() * 2);
        for (size_t idx : order) {
            while (H.size() >= 2 && cross(H[H.size() - 2], H.back(), idx) <= 0.0) H.pop_back();
            H.push_back(idx);
        }
        for (size_t i = order.size() - 1, t = H.size() + 1; i > 0; --i) {
            size_t idx = order[i - 1];
            while (H.size() >= t && cross(H[H.size() - 2], H.back(), idx) <= 0.0) H.pop_back();
            H.push_back(idx);
        }
        for (size_t idx : H) m_route_hull_mask[idx] = 1;
    }
#endif
}

#ifdef SC_H_NVENC_ENABLE_ROUTE_CULL
double MapIndicator::PitchSourceRadius(float cx, float cy, float w, float h) const {
    const float* m = m_desc.style.map.pitch_h;
    const double a = m[0], b = m[1], c = m[2], d = m[3], e = m[4], f = m[5], g = m[6], hh = m[7], i = m[8];
    // Inverse of the 3x3 homography via the adjugate (projective scale is irrelevant).
    const double A = e * i - f * hh, B = c * hh - b * i, C = b * f - c * e;
    const double D = f * g - d * i, E = a * i - c * g, F = c * d - a * f;
    const double G = d * hh - e * g, H = b * g - a * hh, I = a * e - b * d;
    const double det = a * A + b * D + c * G;
    if (!(std::fabs(det) > 1e-12)) return -1.0;
    const double left = (double)cx - (double)w * 0.5, top = (double)cy - (double)h * 0.5;
    const double xs[4] = {0.0, (double)w, (double)w, 0.0};
    const double ys[4] = {0.0, 0.0, (double)h, (double)h};
    double rho = 0.0;
    for (int k = 0; k < 4; ++k) {
        const double X = A * xs[k] + B * ys[k] + C;
        const double Y = D * xs[k] + E * ys[k] + F;
        const double Z = G * xs[k] + H * ys[k] + I;
        // Z must keep the sign of det/the box centre side, otherwise the preimage is unbounded.
        if (!(std::fabs(Z) > 1e-9) || (Z * det) < 0.0) return -1.0;
        const double sx = X / Z + left, sy = Y / Z + top;
        rho = std::max(rho, std::hypot(sx - (double)cx, sy - (double)cy));
    }
    return rho;
}

void MapIndicator::UpdateRouteCullGeometry(ID2D1Factory* pFactory, double cpx, double cpy, double need_r) {
    // Reuse the cached window while the needed square [cp +- need_r] stays inside the cached [c +- R].
    if (m_pRouteCullGeom && m_cull_r >= need_r &&
        std::max(std::fabs(cpx - m_cull_cx), std::fabs(cpy - m_cull_cy)) + need_r <= m_cull_r) {
        return;
    }
    if (m_pRouteCullGeom) { m_pRouteCullGeom->Release(); m_pRouteCullGeom = nullptr; }
    m_cull_r = -1.0;
    if (!pFactory || m_route_pts.size() < 2) return;

    const double R = need_r + std::max(64.0, need_r * 0.5);
    const double x0 = cpx - R, x1 = cpx + R, y0 = cpy - R, y1 = cpy + R;

    ID2D1PathGeometry* geom = nullptr;
    if (FAILED(ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&geom); })) || !geom) return;
    ID2D1GeometrySink* sink = nullptr;
    if (FAILED(geom->Open(&sink)) || !sink) { geom->Release(); return; }
    sink->SetFillMode(D2D1_FILL_MODE_WINDING);

    std::vector<D2D1_POINT_2F> run;
    bool in_figure = false;
    auto flush = [&]() {
        if (!in_figure) return;
        if (!run.empty()) sink->AddLines(run.data(), (UINT32)run.size());
        sink->EndFigure(D2D1_FIGURE_END_OPEN);
        run.clear();
        in_figure = false;
    };
    size_t kept = 0;
    const bool has_hull_mask = (m_route_hull_mask.size() == m_route_pts.size());
    for (size_t i = 0; i + 1 < m_route_pts.size(); ++i) {
        const D2D1_POINT_2F& p = m_route_pts[i];
        const D2D1_POINT_2F& q = m_route_pts[i + 1];
        const bool on_hull_seg = has_hull_mask && ((m_route_hull_mask[i] != 0) || (m_route_hull_mask[i + 1] != 0));
        const bool outside = !on_hull_seg &&
                             ((std::max(p.x, q.x) < x0) || (std::min(p.x, q.x) > x1) ||
                              (std::max(p.y, q.y) < y0) || (std::min(p.y, q.y) > y1));
        if (outside) { flush(); continue; }
        if (!in_figure) { sink->BeginFigure(p, D2D1_FIGURE_BEGIN_HOLLOW); in_figure = true; }
        run.push_back(q);
        ++kept;
    }
    flush();
    if (auto prof = sc_h_nvenc_env("SC_H_NV_PROFILE", "TELEM_NV_PROFILE"); prof && !prof->empty()) {   // opt-in diagnostics
        printf("[NV MAP CULL] rebuild: route_pts=%zu kept_segments=%zu need_r=%.1f R=%.1f track_width=%.2f box=%.0fx%.0f pitch=%d rotate=%d zoom=%d\n",
               m_route_pts.size(), kept, need_r, R, (double)m_desc.style.map.track_width, (double)m_desc.style.map.width,
               (double)m_desc.style.map.height, (int)m_desc.style.map.has_pitch, (int)m_desc.style.map.rotate_map,
               (int)m_desc.style.map.zoom);
        fflush(stdout);
    }
    const HRESULT hr = sink->Close();
    sink->Release();
    if (FAILED(hr)) { geom->Release(); return; }
    m_pRouteCullGeom = geom;
    m_cull_kept = kept;
    m_cull_kind = '1';
    if (MapT().mode) ++MapT().cull_rebuilds;
    m_cull_cx = cpx; m_cull_cy = cpy; m_cull_r = R;
}

bool MapIndicator::PitchSourceQuad(float cx, float cy, float w, float h, D2D1_POINT_2F out[4]) const {
    const float* m = m_desc.style.map.pitch_h;
    const double a = m[0], b = m[1], c = m[2], d = m[3], e = m[4], f = m[5], g = m[6], hh = m[7], i = m[8];
    const double A = e * i - f * hh, B = c * hh - b * i, C = b * f - c * e;
    const double D = f * g - d * i, E = a * i - c * g, F = c * d - a * f;
    const double G = d * hh - e * g, H = b * g - a * hh, I = a * e - b * d;
    const double det = a * A + b * D + c * G;
    if (!(std::fabs(det) > 1e-12)) return false;
    const double left = (double)cx - (double)w * 0.5, top = (double)cy - (double)h * 0.5;
    const double xs[4] = {0.0, (double)w, (double)w, 0.0};
    const double ys[4] = {0.0, 0.0, (double)h, (double)h};
    for (int k = 0; k < 4; ++k) {
        const double X = A * xs[k] + B * ys[k] + C;
        const double Y = D * xs[k] + E * ys[k] + F;
        const double Z = G * xs[k] + H * ys[k] + I;
        if (!(std::fabs(Z) > 1e-9) || (Z * det) < 0.0) return false;
        out[k] = D2D1::Point2F((float)(X / Z + left), (float)(Y / Z + top));
    }
    return true;
}

template <class Keep>
ID2D1PathGeometry* MapIndicator::BuildRouteSubset(ID2D1Factory* pFactory, Keep&& keep, size_t& kept) const {
    kept = 0;
    if (!pFactory || m_route_pts.size() < 2) return nullptr;
    ID2D1PathGeometry* geom = nullptr;
    if (FAILED(ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&geom); })) || !geom) return nullptr;
    ID2D1GeometrySink* sink = nullptr;
    if (FAILED(geom->Open(&sink)) || !sink) { geom->Release(); return nullptr; }
    sink->SetFillMode(D2D1_FILL_MODE_WINDING);
    // Same figure structure as UpdateRouteCullGeometry: consecutive kept segments share one open figure.
    std::vector<D2D1_POINT_2F> run;
    bool in_figure = false;
    auto flush = [&]() {
        if (!in_figure) return;
        if (!run.empty()) sink->AddLines(run.data(), (UINT32)run.size());
        sink->EndFigure(D2D1_FIGURE_END_OPEN);
        run.clear();
        in_figure = false;
    };
    const bool has_hull_mask = (m_route_hull_mask.size() == m_route_pts.size());
    for (size_t i = 0; i + 1 < m_route_pts.size(); ++i) {
        const D2D1_POINT_2F& p = m_route_pts[i];
        const D2D1_POINT_2F& q = m_route_pts[i + 1];
        const bool on_hull_seg = has_hull_mask && ((m_route_hull_mask[i] != 0) || (m_route_hull_mask[i + 1] != 0));
        if (!on_hull_seg && !keep(p, q)) { flush(); continue; }
        if (!in_figure) { sink->BeginFigure(p, D2D1_FIGURE_BEGIN_HOLLOW); in_figure = true; }
        run.push_back(q);
        ++kept;
    }
    flush();
    const HRESULT hr = sink->Close();
    sink->Release();
    if (FAILED(hr)) { geom->Release(); return nullptr; }
    return geom;
}

namespace {
double PointSegDist2(double px, double py, double ax, double ay, double bx, double by) {
    const double dx = bx - ax, dy = by - ay;
    const double l2 = dx * dx + dy * dy;
    double t = l2 > 0.0 ? ((px - ax) * dx + (py - ay) * dy) / l2 : 0.0;
    t = std::max(0.0, std::min(1.0, t));
    const double ex = ax + t * dx - px, ey = ay + t * dy - py;
    return ex * ex + ey * ey;
}
double Cross3(double ax, double ay, double bx, double by, double cx, double cy) {
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
}
bool SegmentsIntersect(double ax, double ay, double bx, double by, double cx, double cy, double dx, double dy) {
    const double d1 = Cross3(cx, cy, dx, dy, ax, ay), d2 = Cross3(cx, cy, dx, dy, bx, by);
    const double d3 = Cross3(ax, ay, bx, by, cx, cy), d4 = Cross3(ax, ay, bx, by, dx, dy);
    return ((d1 > 0) != (d2 > 0)) && ((d3 > 0) != (d4 > 0));
}
// Conservative: true when segment pq comes within `margin` of the convex quad (any winding).
bool SegmentNearQuad(const D2D1_POINT_2F& p, const D2D1_POINT_2F& q, const D2D1_POINT_2F quad[4], double margin,
                     const double bb[4]) {
    const double px = p.x, py = p.y, qx = q.x, qy = q.y;
    if (std::max(px, qx) < bb[0] || std::min(px, qx) > bb[2] || std::max(py, qy) < bb[1] || std::min(py, qy) > bb[3])
        return false;
    auto inside = [&](double x, double y) {
        int pos = 0, neg = 0;
        for (int k = 0; k < 4; ++k) {
            const D2D1_POINT_2F& a = quad[k];
            const D2D1_POINT_2F& b = quad[(k + 1) & 3];
            const double c = Cross3(a.x, a.y, b.x, b.y, x, y);
            pos += c > 0; neg += c < 0;
        }
        return pos == 0 || neg == 0;
    };
    if (inside(px, py) || inside(qx, qy)) return true;
    const double m2 = margin * margin;
    for (int k = 0; k < 4; ++k) {
        const D2D1_POINT_2F& a = quad[k];
        const D2D1_POINT_2F& b = quad[(k + 1) & 3];
        if (SegmentsIntersect(px, py, qx, qy, a.x, a.y, b.x, b.y)) return true;
        if (PointSegDist2(px, py, a.x, a.y, b.x, b.y) <= m2 || PointSegDist2(qx, qy, a.x, a.y, b.x, b.y) <= m2 ||
            PointSegDist2(a.x, a.y, px, py, qx, qy) <= m2 || PointSegDist2(b.x, b.y, px, py, qx, qy) <= m2)
            return true;
    }
    return false;
}
}  // namespace

void MapIndicator::UpdateRouteCullDisc(ID2D1Factory* pFactory, double cpx, double cpy, double need_r) {
    const double slack = 32.0;
    if (m_pRouteCullGeom && m_cull_kind == 'D' && m_cull_r >= need_r &&
        std::hypot(cpx - m_cull_cx, cpy - m_cull_cy) + need_r <= m_cull_r) {
        return;
    }
    if (m_pRouteCullGeom) { m_pRouteCullGeom->Release(); m_pRouteCullGeom = nullptr; }
    m_cull_r = -1.0; m_cull_kind = 0;
    const double R = need_r + slack, R2 = R * R;
    size_t kept = 0;
    ID2D1PathGeometry* geom = BuildRouteSubset(pFactory, [&](const D2D1_POINT_2F& p, const D2D1_POINT_2F& q) {
        return PointSegDist2(cpx, cpy, p.x, p.y, q.x, q.y) <= R2;
    }, kept);
    if (!geom) return;
    m_pRouteCullGeom = geom; m_cull_kept = kept; m_cull_kind = 'D';
    if (MapT().mode) ++MapT().cull_rebuilds;
    m_cull_cx = cpx; m_cull_cy = cpy; m_cull_r = R;
}

void MapIndicator::UpdateRouteCullQuad(ID2D1Factory* pFactory, const D2D1_POINT_2F quad[4], double margin) {
    if (m_pRouteCullGeom && m_cull_kind == 'Q' && m_cull_margin == margin &&
        std::memcmp(quad, m_cull_quad, sizeof(m_cull_quad)) == 0) {
        return;
    }
    if (m_pRouteCullGeom) { m_pRouteCullGeom->Release(); m_pRouteCullGeom = nullptr; }
    m_cull_r = -1.0; m_cull_kind = 0;
    double bb[4] = {1e300, 1e300, -1e300, -1e300};
    for (int k = 0; k < 4; ++k) {
        bb[0] = std::min(bb[0], (double)quad[k].x); bb[1] = std::min(bb[1], (double)quad[k].y);
        bb[2] = std::max(bb[2], (double)quad[k].x); bb[3] = std::max(bb[3], (double)quad[k].y);
    }
    bb[0] -= margin; bb[1] -= margin; bb[2] += margin; bb[3] += margin;
    size_t kept = 0;
    ID2D1PathGeometry* geom = BuildRouteSubset(pFactory, [&](const D2D1_POINT_2F& p, const D2D1_POINT_2F& q) {
        return SegmentNearQuad(p, q, quad, margin, bb);
    }, kept);
    if (!geom) return;
    m_pRouteCullGeom = geom; m_cull_kept = kept; m_cull_kind = 'Q';
    std::memcpy(m_cull_quad, quad, sizeof(m_cull_quad)); m_cull_margin = margin;
    if (MapT().mode) ++MapT().cull_rebuilds;
}
#endif

// Map tiles + route + position marker. `base` maps canvas coordinates to the current
// target (identity for direct drawing, a translation when recording the pitched source).
void MapIndicator::DrawMapContent(ID2D1DeviceContext* pD2D, const ScHFrameState& state, const D2D1_MATRIX_3X2_F& base,
                                  float cx, float cy, float w, float h, bool overscan) {
    ID2D1Factory* pFactory = nullptr;
    pD2D->GetFactory(&pFactory);

    // 1. Background fill (moving_map.py pads missing tiles with (30, 30, 30))
    MapSections sec(MT_REC_BG);
    if (m_pBgBrush && !DiagSkip('T')) {
        pD2D->SetTransform(base);
        float ox = overscan ? w : 0.0f, oy = overscan ? h : 0.0f;
        D2D1_RECT_F bg = D2D1::RectF(cx - w * 0.5f - ox, cy - h * 0.5f - oy, cx + w * 0.5f + ox, cy + h * 0.5f + oy);
        pD2D->FillRectangle(&bg, m_pBgBrush);
    }

    // 2. World position & transform
    sec.Next(MT_REC_TILES);
    int zoom = m_desc.style.map.zoom;
    MercatorPoint curPos = LatLonToWorldPixels(state.map_latitude, state.map_longitude, zoom);
    double cpx = curPos.x;
    double cpy = curPos.y;

    float heading = 0.0f;
    if (m_desc.style.map.rotate_map && state.has_map_heading) {
        heading = state.map_heading_deg;
    }

    float world_scale = 1.0f;
#ifdef SC_H_GENERIC_ENABLE_GPU_HUD
    world_scale = m_world_scale;
#endif
    D2D1_MATRIX_3X2_F mapTransform =
        D2D1::Matrix3x2F::Translation((float)-cpx, (float)-cpy) *
        D2D1::Matrix3x2F::Scale(world_scale, world_scale) *
        D2D1::Matrix3x2F::Rotation(-heading) *
        D2D1::Matrix3x2F::Translation(cx, cy);
    pD2D->SetTransform(mapTransform * base);

#if defined(TG_ENABLE_GPU_HUD) && defined(SC_H_NVENC_ENABLE_ROUTE_CULL)
    // Generic D3D11 only (TG_ENABLE_GPU_HUD is not defined by the NVIDIA build, whose output stays unchanged).
    // The culled route keeps the segments at the convex-hull vertices, so the recorded command list spans the
    // whole route (e.g. 8k x 15k px at zoom 18). Direct2D then rasterises an intermediate of that extent for the
    // 3D-transform effect on every frame: ~2 GB and ~150 ms per frame on an AMD APU, D2DERR_INTERMEDIATE_TOO_LARGE
    // at some headings. The homography samples only the preimage of the box (disc of PitchSourceRadius around the
    // position), so clip the recorded tiles/route to a fixed pixel-aligned rect that contains that disc and the
    // overscan background: constant extent on every frame. Measured: tile pixels are then bit-identical to a
    // recording without a far-reaching route (the oversized intermediate itself shifted them).
    bool pitch_src_clip = false;
    if (overscan && m_desc.style.map.has_pitch) {
        const double pr = PitchSourceRadius(cx, cy, w, h);
        if (pr > 0.0) {
            const float box_left = cx - w * 0.5f, box_top = cy - h * 0.5f;
            const float ex = std::max(1.5f * w, (float)pr + 64.0f);
            const float ey = std::max(1.5f * h, (float)pr + 64.0f);
            const D2D1_RECT_F clip = D2D1::RectF(
                box_left + std::floor(w * 0.5f - ex), box_top + std::floor(h * 0.5f - ey),
                box_left + std::ceil(w * 0.5f + ex), box_top + std::ceil(h * 0.5f + ey));
            pD2D->SetTransform(base);
            pD2D->PushAxisAlignedClip(clip, D2D1_ANTIALIAS_MODE_ALIASED);
            pD2D->SetTransform(mapTransform * base);
            pitch_src_clip = true;
        }
    }
#endif

    // 3. Tile selection & drawing (overscan covers the pitched source beyond the box)
    float span = overscan ? 3.0f : 1.0f;
    float render_w = (m_desc.style.map.rotate_map ? (float)std::ceil(w * 1.41421356f) : w) * span;
    float render_h = (m_desc.style.map.rotate_map ? (float)std::ceil(h * 1.41421356f) : h) * span;

    int center_tile_x = (int)std::floor(cpx / 256.0);
    int center_tile_y = (int)std::floor(cpy / 256.0);
    int half_w = (int)std::ceil(render_w / world_scale / 2.0f / 256.0f) + 1;
    int half_h = (int)std::ceil(render_h / world_scale / 2.0f / 256.0f) + 1;
    // Pitched map: the homography samples only the preimage of the box, which lies inside the disc of radius
    // PitchSourceRadius() around the current position (rotation/translation keep world-pixel distances). Tiles
    // completely outside that disc (+32 px: linear taps, AA) are never sampled; the overscan background above still
    // defines the recorded extent. SC_H_NV_MAP_TILE_CULL=0 draws every overscan tile (A/B diagnostics).
    double tile_cull_r = -1.0;
#ifdef SC_H_NVENC_ENABLE_ROUTE_CULL
    if (overscan && m_desc.style.map.has_pitch) {
        auto tc_env = sc_h_nvenc_env("SC_H_NV_MAP_TILE_CULL", "TELEM_NV_MAP_TILE_CULL");
        if (!(tc_env && !tc_env->empty() && (*tc_env)[0] == '0')) {
            const double pr = PitchSourceRadius(cx, cy, w, h);
            if (pr > 0.0) tile_cull_r = (pr + 32.0) / world_scale;
        }
    }
#endif
    for (int ty = center_tile_y - half_h; ty < center_tile_y + half_h + 1; ++ty) {
        for (int tx = center_tile_x - half_w; tx < center_tile_x + half_w + 1; ++tx) {
            if (tile_cull_r > 0.0) {
                const double ddx = std::max({(double)tx * 256.0 - cpx, 0.0, cpx - (double)(tx + 1) * 256.0});
                const double ddy = std::max({(double)ty * 256.0 - cpy, 0.0, cpy - (double)(ty + 1) * 256.0});
                if (ddx * ddx + ddy * ddy > tile_cull_r * tile_cull_r) continue;
            }
            auto it = m_tile_bitmaps.find(std::make_tuple(zoom, tx, ty));
            if (it != m_tile_bitmaps.end() && it->second != nullptr && !DiagSkip('T')) {
                m_cache_hits++;
                D2D1_RECT_F tileRect = D2D1::RectF((float)(tx * 256.0), (float)(ty * 256.0),
                                                   (float)((tx + 1) * 256.0), (float)((ty + 1) * 256.0));
                pD2D->DrawBitmap(it->second, &tileRect);
                if (MapT().mode) ++MapT().tiles_drawn;
            } else {
                m_cache_misses++;
            }
        }
    }

    // 4. Track vector route
#ifdef SC_H_NVENC_ENABLE_ROUTE_CULL
    // SC_H_NV_MAP_ROUTE_CULL: 0 = whole route, 1 = legacy square window, D = disc window, Q = per-frame preimage quad.
    auto cull_env = sc_h_nvenc_env("SC_H_NV_MAP_ROUTE_CULL", "TELEM_NV_MAP_ROUTE_CULL");
    const char cull_kind = (cull_env && !cull_env->empty()) ? (*cull_env)[0] : kRouteCullDefault;
    const bool s_route_cull = cull_kind != '0';
    ID2D1PathGeometry* routeToDraw = m_pRouteGeometry;
    if (s_route_cull && pFactory && m_route_pts.size() >= 2) {
        const float span2 = overscan ? 3.0f : 1.0f;
        double geo_r = 0.5 * std::hypot((double)w * span2, (double)h * span2);
        if (overscan && m_desc.style.map.has_pitch) {
            const double pr = PitchSourceRadius(cx, cy, w, h);
            if (pr > 0.0) geo_r = pr + 24.0;   // exact visible source region (+24 px: bilinear taps, AA, stroke overhang)
        }
        const double need_r = geo_r / world_scale + (double)m_desc.style.map.track_width + 4.0;
        sec.Next(MT_REC_CULL_UPDATE);
        D2D1_POINT_2F quad[4];
        D2D1_MATRIX_3X2_F inv = mapTransform;
        if (cull_kind == 'Q' && overscan && m_desc.style.map.has_pitch && PitchSourceQuad(cx, cy, w, h, quad) &&
            D2D1InvertMatrix(&inv)) {
            // canvas -> world (mapTransform maps world pixels to canvas coordinates; rotation keeps distances)
            for (auto& pt : quad) pt = D2D1::Point2F(pt.x * inv.m11 + pt.y * inv.m21 + inv.dx, pt.x * inv.m12 + pt.y * inv.m22 + inv.dy);
            UpdateRouteCullQuad(pFactory, quad, 24.0 / world_scale + (double)m_desc.style.map.track_width + 4.0);
        } else if (cull_kind == 'D' || cull_kind == 'Q') {
            UpdateRouteCullDisc(pFactory, cpx, cpy, need_r);
        } else {
            UpdateRouteCullGeometry(pFactory, cpx, cpy, need_r);
        }
        if (m_pRouteCullGeom) routeToDraw = m_pRouteCullGeom;
    }
    sec.Next(MT_REC_ROUTE);
    ID2D1DeviceContext1* dc1 = nullptr;
    if (MapExp('G') && m_pRouteGeometry && m_pTrackBrush && !DiagSkip('R') &&
        SUCCEEDED(pD2D->QueryInterface(__uuidof(ID2D1DeviceContext1), (void**)&dc1)) && dc1) {
        if (!m_pRouteRealization) {
            dc1->CreateStrokedGeometryRealization(m_pRouteGeometry, D2D1_DEFAULT_FLATTENING_TOLERANCE,
                                                  m_desc.style.map.track_width, m_pTrackStrokeStyle, &m_pRouteRealization);
        }
        if (m_pRouteRealization) dc1->DrawGeometryRealization(m_pRouteRealization, m_pTrackBrush);
        dc1->Release();
    } else if (routeToDraw && m_pTrackBrush && !DiagSkip('R')) {
        pD2D->DrawGeometry(routeToDraw, m_pTrackBrush, m_desc.style.map.track_width, m_pTrackStrokeStyle);
        if (MapT().mode) MapT().route_segments += routeToDraw == m_pRouteCullGeom ? m_cull_kept : m_route_lat_lon.size();
    }
#else
    if (m_pRouteGeometry && m_pTrackBrush) {
        pD2D->DrawGeometry(m_pRouteGeometry, m_pTrackBrush, m_desc.style.map.track_width, m_pTrackStrokeStyle);
    }
#endif

#if defined(TG_ENABLE_GPU_HUD) && defined(SC_H_NVENC_ENABLE_ROUTE_CULL)
    if (pitch_src_clip) pD2D->PopAxisAlignedClip();
#endif

    // 5. Current position marker at widget centre (screen space)
    sec.Next(MT_REC_MARKER);
    pD2D->SetTransform(base);
    if (DiagSkip('M')) {
    } else if (m_desc.style.map.marker_style == 1) { // Directional
        float r = m_desc.style.map.marker_radius;
        D2D1_POINT_2F tip = D2D1::Point2F(cx, cy - r * 1.8f);
        D2D1_POINT_2F pLeft = D2D1::Point2F(cx - r * 0.65f, cy + r * 0.75f);
        D2D1_POINT_2F pRight = D2D1::Point2F(cx + r * 0.65f, cy + r * 0.75f);

        ID2D1PathGeometry* pArrowGeom = nullptr;
        if (pFactory && SUCCEEDED(ProfileHudResource([&]() { return pFactory->CreatePathGeometry(&pArrowGeom); }))) {
            ID2D1GeometrySink* pSink = nullptr;
            if (SUCCEEDED(pArrowGeom->Open(&pSink))) {
                pSink->BeginFigure(tip, D2D1_FIGURE_BEGIN_FILLED);
                pSink->AddLine(pLeft);
                pSink->AddLine(pRight);
                pSink->EndFigure(D2D1_FIGURE_END_CLOSED);
                pSink->Close();
                pSink->Release();

                if (m_pMarkerBrush) pD2D->FillGeometry(pArrowGeom, m_pMarkerBrush);
                if (m_pMarkerBorderBrush) pD2D->DrawGeometry(pArrowGeom, m_pMarkerBorderBrush, 2.0f);
            }
            pArrowGeom->Release();
        }
    } else { // Dot: PIL ellipse((c-r, c+r), outline width 2) -> disc r+0.5, 2 px border inside
        float r = m_desc.style.map.marker_radius + 0.5f;
        D2D1_ELLIPSE el = D2D1::Ellipse(D2D1::Point2F(cx, cy), r, r);
        if (m_pMarkerBrush) pD2D->FillEllipse(&el, m_pMarkerBrush);
        D2D1_ELLIPSE edge = D2D1::Ellipse(D2D1::Point2F(cx, cy), r - 1.0f, r - 1.0f);
        if (m_pMarkerBorderBrush) pD2D->DrawEllipse(&edge, m_pMarkerBorderBrush, 2.0f);
    }
    if (pFactory) pFactory->Release();
}

void MapIndicator::Render(ID2D1DeviceContext* pD2D, const ScHFrameState& state) {
    if (!pD2D || !m_pLayer) return;
    if (MapT().mode >= 2) { MapTimer t(MT_FLUSH_PRE); pD2D->Flush(); }
    if (MapT().mode) ++MapT().frames;
    {
        MapTimer total(MT_RENDER_TOTAL);
        RenderMap(pD2D, state);
    }
    if (MapT().mode >= 2) { MapTimer t(MT_FLUSH_MAP); pD2D->Flush(); }
}

void MapIndicator::RenderMap(ID2D1DeviceContext* pD2D, const ScHFrameState& state) {

    float cx = m_desc.style.map.canvas_x;
    float cy = m_desc.style.map.canvas_y;
    float w = m_desc.style.map.width;
    float h = m_desc.style.map.height;
    float left = cx - w * 0.5f;
    float top = cy - h * 0.5f;
    D2D1_RECT_F dstRect = D2D1::RectF(left, top, left + w, top + h);
    float radius = m_desc.style.map.corner_radius;

    ID2D1Factory* pFactory = nullptr;
    pD2D->GetFactory(&pFactory);
    if (!pFactory) return;

    D2D1_MATRIX_3X2_F priorTransform;
    pD2D->GetTransform(&priorTransform);

    // Pitched map: record the flat map (box-local coordinates, with overscan) before any
    // layer is pushed, then warp it with the reference homography.
    ID2D1CommandList* pPitchSource = nullptr;
    HRESULT hr_list = E_FAIL;
    const bool reuse = MapExp('U') || MapExp('K');
    const double key[4] = {state.map_latitude, state.map_longitude, (double)state.has_map_heading, (double)state.map_heading_deg};
    if (m_desc.style.map.has_pitch && m_pPitchFx && !DiagSkip('P') && reuse && m_pLastList &&
        std::memcmp(key, m_last_key, sizeof(key)) == 0) {
        pPitchSource = m_pLastList;
        pPitchSource->AddRef();
        if (MapExp('K')) {
            static bool cached_set = false;
            if (!cached_set) { m_pPitchFx->SetValue(D2D1_PROPERTY_CACHED, TRUE); cached_set = true; }
        }
        ID2D1Image* cur = nullptr;
        m_pPitchFx->GetInput(0, &cur);
        if (cur != pPitchSource) m_pPitchFx->SetInput(0, pPitchSource);
        if (cur) cur->Release();
    } else if (m_desc.style.map.has_pitch && m_pPitchFx && !DiagSkip('P')) {
        MapTimer t(MT_CREATE_LIST);
        hr_list = ProfileHudResource([&]() { return pD2D->CreateCommandList(&pPitchSource); });
    }
    if (SUCCEEDED(hr_list) && pPitchSource) {
        ID2D1DeviceContext* rec = pD2D;
        if (MapExp('C')) {
            if (!m_pRecDC) {
                ID2D1Device* dev = nullptr;
                pD2D->GetDevice(&dev);
                if (dev) { dev->CreateDeviceContext(D2D1_DEVICE_CONTEXT_OPTIONS_NONE, &m_pRecDC); dev->Release(); }
            }
            if (m_pRecDC) {
                float dx = 96.0f, dy = 96.0f;
                pD2D->GetDpi(&dx, &dy);
                m_pRecDC->SetDpi(dx, dy);
                m_pRecDC->SetUnitMode(pD2D->GetUnitMode());
                m_pRecDC->SetAntialiasMode(pD2D->GetAntialiasMode());
                m_pRecDC->SetTextAntialiasMode(pD2D->GetTextAntialiasMode());
                m_pRecDC->SetPrimitiveBlend(pD2D->GetPrimitiveBlend());
                rec = m_pRecDC;
            }
        }
        ID2D1Image* pOldTarget = nullptr;
        if (rec == pD2D) {
            pD2D->GetTarget(&pOldTarget);
            pD2D->SetTarget(pPitchSource);
        } else {
            rec->SetTarget(pPitchSource);
            rec->BeginDraw();
        }
        DrawMapContent(rec, state, D2D1::Matrix3x2F::Translation(-left, -top), cx, cy, w, h, true);
        if (rec == pD2D) {
            pD2D->SetTarget(pOldTarget);
            if (pOldTarget) pOldTarget->Release();
        } else {
            rec->EndDraw();
            rec->SetTarget(nullptr);
        }
        pD2D->SetTransform(priorTransform);
        MapTimer t(MT_LIST_CLOSE);
        if (SUCCEEDED(pPitchSource->Close())) {
            m_pPitchFx->SetInput(0, pPitchSource);
            if (reuse) {
                if (m_pLastList) m_pLastList->Release();
                m_pLastList = pPitchSource;
                m_pLastList->AddRef();
                std::memcpy(m_last_key, key, sizeof(key));
            }
        } else {
            pPitchSource->Release();
            pPitchSource = nullptr;
        }
    }

    D2D1_ROUNDED_RECT roundedRect = D2D1::RoundedRect(dstRect, radius, radius);
    ID2D1RoundedRectangleGeometry* pRoundedGeom = nullptr;
    {
        MapTimer t(MT_ROUNDED_GEOM);
        ProfileHudResource([&]() { return pFactory->CreateRoundedRectangleGeometry(&roundedRect, &pRoundedGeom); });
    }

    float alpha = m_desc.style.map.alpha;
    if (alpha > 1.0f) alpha /= 255.0f;
    alpha = std::max(0.0f, std::min(1.0f, alpha));

    D2D1_LAYER_PARAMETERS layerParams = D2D1::LayerParameters(
        dstRect,  // bounded: an infinite layer allocates a full-frame intermediate
        pRoundedGeom,
        D2D1_ANTIALIAS_MODE_PER_PRIMITIVE,
        D2D1::Matrix3x2F::Identity(),
        alpha,
        nullptr,
        D2D1_LAYER_OPTIONS_NONE
    );

    // The production HUD target uses premultiplied alpha; keep the layer opacity.
    const bool diag_layer = !DiagSkip('L');
    if (diag_layer) { MapTimer t(MT_PUSH_LAYER); pD2D->PushLayer(&layerParams, m_pLayer); }

    MapSections sec(MT_DRAW_FX);
    if (pPitchSource) {
        pD2D->SetTransform(priorTransform);
        pD2D->DrawImage(m_pPitchFx, D2D1::Point2F(left, top));
        if (!reuse) m_pPitchFx->SetInput(0, nullptr);
        pPitchSource->Release();
    } else {
        DrawMapContent(pD2D, state, priorTransform, cx, cy, w, h, false);
    }
    pD2D->SetTransform(priorTransform);

    // Provider attribution: exact CPU overlay when uploaded, otherwise the native pill.
    sec.Next(MT_ATTRIBUTION);
    auto overlay = m_tile_bitmaps.find(std::make_tuple((int32_t)SC_H_MAP_OVERLAY_Z, 0, 0));
    if (DiagSkip('A')) {
    } else if (overlay != m_tile_bitmaps.end() && overlay->second) {
        D2D1_SIZE_F os = overlay->second->GetSize();
        D2D1_RECT_F r = D2D1::RectF(left, top, left + os.width, top + os.height);
        pD2D->DrawBitmap(overlay->second, &r, 1.0f, D2D1_BITMAP_INTERPOLATION_MODE_NEAREST_NEIGHBOR);
    } else if (m_pAttributionFormat && m_pAttributionPillBrush && m_pAttributionTextBrush && m_desc.style.map.attribution_text[0] != L'\0') {
        float map_x1 = cx - w * 0.5f;
        float map_y2 = cy + h * 0.5f;

        IDWriteTextLayout* pLayout = nullptr;
        UINT32 textLen = (UINT32)wcslen(m_desc.style.map.attribution_text);
        if (m_pDWriteFactory && SUCCEEDED(ProfileHudResource([&]() { return m_pDWriteFactory->CreateTextLayout(
                m_desc.style.map.attribution_text, textLen, m_pAttributionFormat,
                std::max(50.0f, w - 16.0f), 100.0f, &pLayout); }))) {
            DWRITE_TEXT_METRICS tm;
            pLayout->GetMetrics(&tm);

            float pad_x = 6.0f;
            float pad_y = 3.0f;
            float margin_x = 4.0f;
            float margin_y = 4.0f;

            float pill_w = tm.width + pad_x * 2.0f;
            float pill_h = tm.height + pad_y * 2.0f;
            if (pill_w > w - margin_x * 2.0f) pill_w = w - margin_x * 2.0f;

            float pill_x0 = map_x1 + margin_x;
            float pill_y1 = map_y2 - margin_y;
            float pill_y0 = pill_y1 - pill_h;
            float pill_x1 = pill_x0 + pill_w;

            D2D1_ROUNDED_RECT pillRect = D2D1::RoundedRect(D2D1::RectF(pill_x0, pill_y0, pill_x1, pill_y1), 3.0f, 3.0f);
            pD2D->FillRoundedRectangle(&pillRect, m_pAttributionPillBrush);

            pD2D->DrawTextLayout(D2D1::Point2F(pill_x0 + pad_x, pill_y0 + pad_y), pLayout, m_pAttributionTextBrush);
            pLayout->Release();
        }
    }

    // Pop layer
    sec.Next(MT_POP_LAYER);
    if (diag_layer) pD2D->PopLayer();
    sec.Next(MT_BORDER);

    if (pRoundedGeom) pRoundedGeom->Release();
    pFactory->Release();

    // 7. Outer border
    if (m_desc.style.map.border_width > 0.0f && m_pBorderBrush && !DiagSkip('B')) {
        pD2D->DrawRoundedRectangle(&roundedRect, m_pBorderBrush, m_desc.style.map.border_width);
    }
}
