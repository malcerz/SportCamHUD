#include "map_indicator.h"
#include <iostream>
#include <cstdio>
#include <cstdlib>
#include <cstring>

// Opt-in diagnostics (TELEM_NV_PROFILE=1): CPU wall time of the map command recording per stage, geometry
// statistics. TELEM_NV_MAP_SKIP=tiles,route,marker,pitch removes a stage (cost attribution only - the image
// changes). Both are inert when the variables are unset.
namespace {
struct MapProf {
    bool on = false;
    unsigned skip = 0;   // 1 tiles, 2 route, 4 marker, 8 pitch effect
    double t_total = 0, t_tiles = 0, t_route = 0, t_cull = 0, t_marker = 0, t_pitch_draw = 0, t_layer = 0;
    uint64_t frames = 0, rebuilds = 0, kept_total = 0, tiles_drawn = 0, draw_geom = 0, realization_draws = 0;
    double t_realize = 0; uint64_t realize_fail = 0;
    double rebuild_kept_sum = 0;
    bool realize = true;      // cached stroke mesh (default, FPS); TELEM_NV_MAP_ROUTE_REALIZE=0 -> plain DrawGeometry
    float realize_tol = 0.1f; // TELEM_NV_MAP_REAL_TOL: flattening tolerance of the stroked realization
    MapProf() {
        if (const char* r = getenv("TELEM_NV_MAP_ROUTE_REALIZE")) realize = !(r[0] == '0');
        if (const char* t = getenv("TELEM_NV_MAP_REAL_TOL")) { float v = (float)atof(t); if (v > 0.0f) realize_tol = v; }
        const char* p = getenv("TELEM_NV_PROFILE");
        on = (p && p[0] == '1');
        if (const char* k = getenv("TELEM_NV_MAP_SKIP")) {
            if (strstr(k, "tiles")) skip |= 1;
            if (strstr(k, "route")) skip |= 2;
            if (strstr(k, "marker")) skip |= 4;
            if (strstr(k, "pitch")) skip |= 8;
        }
    }
};
MapProf g_mp;
double MapQpc() {
    static LARGE_INTEGER f = {};
    if (!f.QuadPart) QueryPerformanceFrequency(&f);
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    return (double)c.QuadPart / (double)f.QuadPart * 1000.0;   // ms
}
}  // namespace

MapIndicator::MapIndicator(const TelemIndicatorDesc& desc)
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
    if (g_mp.on && g_mp.frames) {
        const double n = (double)g_mp.frames;
        printf("[NV MAP PROF] frames=%llu record ms/frame: total=%.3f tiles=%.3f route(DrawGeometry)=%.3f cull_rebuild=%.3f "
               "marker=%.3f pitch_drawimage=%.3f layer=%.3f | rebuilds=%llu (avg kept_segments=%.0f) tiles_drawn/frame=%.1f "
               "draw_geometry/frame=%.2f realization_draws/frame=%.2f skip=%u realize_build_ms_total=%.2f realize_fail=%llu\n",
               (unsigned long long)g_mp.frames, g_mp.t_total / n, g_mp.t_tiles / n, g_mp.t_route / n, g_mp.t_cull / n,
               g_mp.t_marker / n, g_mp.t_pitch_draw / n, g_mp.t_layer / n, (unsigned long long)g_mp.rebuilds,
               g_mp.rebuilds ? g_mp.rebuild_kept_sum / (double)g_mp.rebuilds : 0.0, (double)g_mp.tiles_drawn / n,
               (double)g_mp.draw_geom / n, (double)g_mp.realization_draws / n, g_mp.skip, g_mp.t_realize,
               (unsigned long long)g_mp.realize_fail);
        fflush(stdout);
        g_mp = MapProf();
    }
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

void MapIndicator::GetCacheStats(TelemMapCacheStats& out_stats) const {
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

    m_pD2D->CreateSolidColorBrush(ColorFromHex(m_desc.style.map.track_color), &m_pTrackBrush);
    m_pD2D->CreateSolidColorBrush(ColorFromHex(m_desc.style.map.marker_color), &m_pMarkerBrush);
    
    uint32_t markerBorderColor = m_desc.style.map.marker_border_color;
    if ((markerBorderColor & 0xFF000000) == 0) markerBorderColor = 0xDC000000;
    m_pD2D->CreateSolidColorBrush(ColorFromHex(markerBorderColor), &m_pMarkerBorderBrush);

    uint32_t borderColor = m_desc.style.map.border_color;
    if ((borderColor & 0xFF000000) == 0) borderColor = 0xFF333333;
    m_pD2D->CreateSolidColorBrush(ColorFromHex(borderColor), &m_pBorderBrush);

    m_pD2D->CreateSolidColorBrush(D2D1::ColorF(0.1176f, 0.1176f, 0.1176f, 1.0f), &m_pBgBrush);

    m_pD2D->CreateLayer(nullptr, &m_pLayer);

    // Statutory map attribution pill brushes & format
    m_pD2D->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.0f, 0.0f, 0.50f), &m_pAttributionPillBrush);
    m_pD2D->CreateSolidColorBrush(D2D1::ColorF(0.941f, 0.941f, 0.941f, 1.0f), &m_pAttributionTextBrush);
    m_pDWriteFactory = pDWrite;
    if (m_pDWriteFactory) {
        m_pDWriteFactory->AddRef();
        float factor = std::min(m_desc.style.map.width, m_desc.style.map.height) / 240.0f;
        float base_fs = std::max(9.0f, 8.5f * (factor > 0.0f ? factor : 1.0f));
        if (base_fs > 20.0f) base_fs = 20.0f;
        m_pDWriteFactory->CreateTextFormat(
            L"Arial",
            NULL,
            DWRITE_FONT_WEIGHT_NORMAL,
            DWRITE_FONT_STYLE_NORMAL,
            DWRITE_FONT_STRETCH_NORMAL,
            base_fs,
            L"en-us",
            &m_pAttributionFormat
        );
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
        pFactory->CreateStrokeStyle(&strokeProps, nullptr, 0, &m_pTrackStrokeStyle);

        BuildRouteGeometry(pFactory);
        pFactory->Release();
    }

    if (m_desc.style.map.has_pitch && SUCCEEDED(m_pD2D->CreateEffect(CLSID_D2D13DTransform, &m_pPitchFx))) {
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
    if (m_pPitchFx) { m_pPitchFx->Release(); m_pPitchFx = nullptr; }
    if (m_pTrackBrush) { m_pTrackBrush->Release(); m_pTrackBrush = nullptr; }
    if (m_pMarkerBrush) { m_pMarkerBrush->Release(); m_pMarkerBrush = nullptr; }
    if (m_pMarkerBorderBrush) { m_pMarkerBorderBrush->Release(); m_pMarkerBorderBrush = nullptr; }
    if (m_pBorderBrush) { m_pBorderBrush->Release(); m_pBorderBrush = nullptr; }
    if (m_pBgBrush) { m_pBgBrush->Release(); m_pBgBrush = nullptr; }
    if (m_pTrackStrokeStyle) { m_pTrackStrokeStyle->Release(); m_pTrackStrokeStyle = nullptr; }
    if (m_pLayer) { m_pLayer->Release(); m_pLayer = nullptr; }
    if (m_pRouteGeometry) { m_pRouteGeometry->Release(); m_pRouteGeometry = nullptr; }
    if (m_pRouteReal) { m_pRouteReal->Release(); m_pRouteReal = nullptr; }
    if (m_pRouteCullGeom) { m_pRouteCullGeom->Release(); m_pRouteCullGeom = nullptr; }
    m_route_pts.clear();
    m_cull_r = -1.0;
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
    HRESULT hr = m_pWicFactory->CreateStream(&pStream);
    if (FAILED(hr) || !pStream) return false;

    hr = pStream->InitializeFromMemory(reinterpret_cast<BYTE*>(const_cast<void*>(data)), size_bytes);
    if (FAILED(hr)) {
        pStream->Release();
        return false;
    }

    IWICBitmapDecoder* pDecoder = nullptr;
    hr = m_pWicFactory->CreateDecoderFromStream(pStream, NULL, WICDecodeMetadataCacheOnDemand, &pDecoder);
    pStream->Release();
    if (FAILED(hr) || !pDecoder) return false;

    IWICBitmapFrameDecode* pFrame = nullptr;
    hr = pDecoder->GetFrame(0, &pFrame);
    if (FAILED(hr) || !pFrame) {
        pDecoder->Release();
        return false;
    }

    IWICFormatConverter* pConverter = nullptr;
    hr = m_pWicFactory->CreateFormatConverter(&pConverter);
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
        hr = m_pD2D->CreateBitmapFromWicBitmap(pConverter, NULL, &pBitmap);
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
        uint64_t current_vram = (uint64_t)m_tile_bitmaps.size() * 256 * 256 * 4;
        if (current_vram > m_peak_vram_bytes) {
            m_peak_vram_bytes = current_vram;
        }
        return true;
    }
    return false;
}

void MapIndicator::BuildRouteGeometry(ID2D1Factory* pFactory) {
    if (!pFactory || m_route_lat_lon.size() < 2) return;
    if (m_pRouteGeometry) {
        m_pRouteGeometry->Release();
        m_pRouteGeometry = nullptr;
    }

    int zoom = m_desc.style.map.zoom;
    if (m_pRouteReal) { m_pRouteReal->Release(); m_pRouteReal = nullptr; }
    if (m_pRouteCullGeom) { m_pRouteCullGeom->Release(); m_pRouteCullGeom = nullptr; }
    m_cull_r = -1.0;
    m_route_pts.clear();
    m_route_pts.reserve(m_route_lat_lon.size());
    HRESULT hr = pFactory->CreatePathGeometry(&m_pRouteGeometry);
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
    m_route_pts.push_back(D2D1::Point2F((float)p0.x, (float)p0.y));
    pSink->BeginFigure(D2D1::Point2F((float)p0.x, (float)p0.y), D2D1_FIGURE_BEGIN_HOLLOW);

    std::vector<D2D1_POINT_2F> points(m_route_lat_lon.size() - 1);
    for (size_t i = 1; i < m_route_lat_lon.size(); ++i) {
        MercatorPoint pt = LatLonToWorldPixels(m_route_lat_lon[i].first, m_route_lat_lon[i].second, zoom);
        points[i - 1] = D2D1::Point2F((float)pt.x, (float)pt.y);
        m_route_pts.push_back(points[i - 1]);
    }
    pSink->AddLines(points.data(), (UINT32)points.size());
    pSink->EndFigure(D2D1_FIGURE_END_OPEN);
    pSink->Close();
    pSink->Release();
}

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
    if (m_pRouteReal) { m_pRouteReal->Release(); m_pRouteReal = nullptr; }
    if (m_pRouteCullGeom) { m_pRouteCullGeom->Release(); m_pRouteCullGeom = nullptr; }
    m_cull_r = -1.0;
    if (!pFactory || m_route_pts.size() < 2) return;
    const double prof_t0 = g_mp.on ? MapQpc() : 0.0;

    const double R = need_r + std::max(64.0, need_r * 0.5);
    const double x0 = cpx - R, x1 = cpx + R, y0 = cpy - R, y1 = cpy + R;

    ID2D1PathGeometry* geom = nullptr;
    if (FAILED(pFactory->CreatePathGeometry(&geom)) || !geom) return;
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
    for (size_t i = 0; i + 1 < m_route_pts.size(); ++i) {
        const D2D1_POINT_2F& p = m_route_pts[i];
        const D2D1_POINT_2F& q = m_route_pts[i + 1];
        const bool outside = (std::max(p.x, q.x) < x0) || (std::min(p.x, q.x) > x1) ||
                             (std::max(p.y, q.y) < y0) || (std::min(p.y, q.y) > y1);
        if (outside) { flush(); continue; }
        if (!in_figure) { sink->BeginFigure(p, D2D1_FIGURE_BEGIN_HOLLOW); in_figure = true; }
        run.push_back(q);
        ++kept;
    }
    flush();
    if (getenv("TELEM_NV_PROFILE")) {   // opt-in diagnostics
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
    m_cull_cx = cpx; m_cull_cy = cpy; m_cull_r = R;
    if (g_mp.realize && m_pD2D && m_pTrackStrokeStyle) {
        // One tessellation per cached window instead of one per frame: Direct2D re-tessellates a stroked path
        // geometry on every Flush when the transform (map rotation/translation) changes.
        const double pt_real0 = MapQpc();
        m_real_ox = std::floor(cpx);
        m_real_oy = std::floor(cpy);
        ID2D1PathGeometry* lg = nullptr;
        ID2D1GeometrySink* lsink = nullptr;
        if (SUCCEEDED(pFactory->CreatePathGeometry(&lg)) && SUCCEEDED(lg->Open(&lsink))) {
            lsink->SetFillMode(D2D1_FILL_MODE_WINDING);
            auto local = [&](const D2D1_POINT_2F& p) {
                return D2D1::Point2F((float)((double)p.x - m_real_ox), (float)((double)p.y - m_real_oy));
            };
            std::vector<D2D1_POINT_2F> lrun;
            bool lin = false;
            for (size_t i = 0; i + 1 < m_route_pts.size(); ++i) {
                const D2D1_POINT_2F& p = m_route_pts[i];
                const D2D1_POINT_2F& q = m_route_pts[i + 1];
                const bool outside = (std::max(p.x, q.x) < x0) || (std::min(p.x, q.x) > x1) ||
                                     (std::max(p.y, q.y) < y0) || (std::min(p.y, q.y) > y1);
                if (outside) {
                    if (lin) { if (!lrun.empty()) lsink->AddLines(lrun.data(), (UINT32)lrun.size()); lsink->EndFigure(D2D1_FIGURE_END_OPEN); lrun.clear(); lin = false; }
                    continue;
                }
                if (!lin) { lsink->BeginFigure(local(p), D2D1_FIGURE_BEGIN_HOLLOW); lin = true; }
                lrun.push_back(local(q));
            }
            if (lin) { if (!lrun.empty()) lsink->AddLines(lrun.data(), (UINT32)lrun.size()); lsink->EndFigure(D2D1_FIGURE_END_OPEN); }
            const HRESULT lhr = lsink->Close();
            lsink->Release();
            ID2D1DeviceContext1* ctx1 = nullptr;
            if (SUCCEEDED(lhr) && SUCCEEDED(m_pD2D->QueryInterface(__uuidof(ID2D1DeviceContext1), (void**)&ctx1)) && ctx1) {
                if (FAILED(ctx1->CreateStrokedGeometryRealization(lg, g_mp.realize_tol, m_desc.style.map.track_width,
                                                                  m_pTrackStrokeStyle, &m_pRouteReal))) {
                    m_pRouteReal = nullptr;
                    g_mp.realize_fail++;
                }
                ctx1->Release();
            } else {
                g_mp.realize_fail++;
            }
        } else {
            g_mp.realize_fail++;
        }
        if (lg) lg->Release();
        g_mp.t_realize += MapQpc() - pt_real0;
    }
    if (g_mp.on) { g_mp.t_cull += MapQpc() - prof_t0; g_mp.rebuilds++; g_mp.rebuild_kept_sum += (double)kept; }
}

void MapIndicator::PrepareRouteWindow(ID2D1DeviceContext* pD2D, const TelemFrameState& state, float cx, float cy, float w, float h, bool overscan) {
    ID2D1Factory* pFactory = nullptr;
    pD2D->GetFactory(&pFactory);
    if (!pFactory) return;
    const MercatorPoint curPos = LatLonToWorldPixels(state.map_latitude, state.map_longitude, m_desc.style.map.zoom);
    const float span2 = overscan ? 3.0f : 1.0f;
    double geo_r = 0.5 * std::hypot((double)w * span2, (double)h * span2);
    if (overscan && m_desc.style.map.has_pitch) {
        const double pr = PitchSourceRadius(cx, cy, w, h);
        if (pr > 0.0) geo_r = pr + 24.0;   // exact visible source region (+24 px: bilinear taps, AA, stroke overhang)
    }
    const double need_r = geo_r + (double)m_desc.style.map.track_width + 4.0;
    UpdateRouteCullGeometry(pFactory, curPos.x, curPos.y, need_r);
    pFactory->Release();
}

// Map tiles + route + position marker. `base` maps canvas coordinates to the current
// target (identity for direct drawing, a translation when recording the pitched source).
void MapIndicator::DrawMapContent(ID2D1DeviceContext* pD2D, const TelemFrameState& state, const D2D1_MATRIX_3X2_F& base,
                                  float cx, float cy, float w, float h, bool overscan) {
    ID2D1Factory* pFactory = nullptr;
    pD2D->GetFactory(&pFactory);

    // 1. Background fill (moving_map.py pads missing tiles with (30, 30, 30))
    if (m_pBgBrush) {
        pD2D->SetTransform(base);
        float ox = overscan ? w : 0.0f, oy = overscan ? h : 0.0f;
        D2D1_RECT_F bg = D2D1::RectF(cx - w * 0.5f - ox, cy - h * 0.5f - oy, cx + w * 0.5f + ox, cy + h * 0.5f + oy);
        pD2D->FillRectangle(&bg, m_pBgBrush);
    }

    // 2. World position & transform
    int zoom = m_desc.style.map.zoom;
    MercatorPoint curPos = LatLonToWorldPixels(state.map_latitude, state.map_longitude, zoom);
    double cpx = curPos.x;
    double cpy = curPos.y;

    float heading = 0.0f;
    if (m_desc.style.map.rotate_map && state.has_map_heading) {
        heading = state.map_heading_deg;
    }

    D2D1_MATRIX_3X2_F mapTransform =
        D2D1::Matrix3x2F::Translation((float)-cpx, (float)-cpy) *
        D2D1::Matrix3x2F::Rotation(-heading) *
        D2D1::Matrix3x2F::Translation(cx, cy);
    pD2D->SetTransform(mapTransform * base);

    // 3. Tile selection & drawing (overscan covers the pitched source beyond the box)
    float span = overscan ? 3.0f : 1.0f;
    float render_w = (m_desc.style.map.rotate_map ? (float)std::ceil(w * 1.41421356f) : w) * span;
    float render_h = (m_desc.style.map.rotate_map ? (float)std::ceil(h * 1.41421356f) : h) * span;

    int center_tile_x = (int)std::floor(cpx / 256.0);
    int center_tile_y = (int)std::floor(cpy / 256.0);
    int half_w = (int)std::ceil(render_w / 2.0f / 256.0f) + 1;
    int half_h = (int)std::ceil(render_h / 2.0f / 256.0f) + 1;
    const double pt_tiles0 = g_mp.on ? MapQpc() : 0.0;
    for (int ty = center_tile_y - half_h; ty < center_tile_y + half_h + 1 && !(g_mp.skip & 1); ++ty) {
        for (int tx = center_tile_x - half_w; tx < center_tile_x + half_w + 1; ++tx) {
            auto it = m_tile_bitmaps.find(std::make_tuple(zoom, tx, ty));
            if (it != m_tile_bitmaps.end() && it->second != nullptr) {
                m_cache_hits++;
                D2D1_RECT_F tileRect = D2D1::RectF((float)(tx * 256.0), (float)(ty * 256.0),
                                                   (float)((tx + 1) * 256.0), (float)((ty + 1) * 256.0));
                pD2D->DrawBitmap(it->second, &tileRect);
                g_mp.tiles_drawn++;
            } else {
                m_cache_misses++;
            }
        }
    }

    const double pt_route0 = g_mp.on ? MapQpc() : 0.0;
    if (g_mp.on) g_mp.t_tiles += pt_route0 - pt_tiles0;
    // 4. Track vector route
    static const bool s_route_cull = [] { const char* e = getenv("TELEM_NV_MAP_ROUTE_CULL"); return !(e && e[0] == '0'); }();
    ID2D1PathGeometry* routeToDraw = m_pRouteGeometry;
    if (s_route_cull && pFactory && m_route_pts.size() >= 2) {
        PrepareRouteWindow(pD2D, state, cx, cy, w, h, overscan);
        if (m_pRouteCullGeom) routeToDraw = m_pRouteCullGeom;
    }
    const double pt_draw0 = g_mp.on ? MapQpc() : 0.0;
    if (routeToDraw && m_pTrackBrush && !(g_mp.skip & 2)) {
        ID2D1DeviceContext1* ctx1 = nullptr;
        if (m_pRouteReal && routeToDraw == m_pRouteCullGeom &&
            SUCCEEDED(pD2D->QueryInterface(__uuidof(ID2D1DeviceContext1), (void**)&ctx1)) && ctx1) {
            // Exactly the mapping `mapTransform` applies to the world point p = q + origin: its float entries are
            // reused and the origin is folded into the translation in double precision (small result).
            D2D1_MATRIX_3X2_F lm = mapTransform;
            lm.m[2][0] = (float)((double)mapTransform.m[2][0] + m_real_ox * (double)mapTransform.m[0][0] + m_real_oy * (double)mapTransform.m[1][0]);
            lm.m[2][1] = (float)((double)mapTransform.m[2][1] + m_real_ox * (double)mapTransform.m[0][1] + m_real_oy * (double)mapTransform.m[1][1]);
            pD2D->SetTransform(lm * base);
            ctx1->DrawGeometryRealization(m_pRouteReal, m_pTrackBrush);
            ctx1->Release();
            g_mp.realization_draws++;
        } else {
            pD2D->DrawGeometry(routeToDraw, m_pTrackBrush, m_desc.style.map.track_width, m_pTrackStrokeStyle);
            g_mp.draw_geom++;
        }
    }
    const double pt_marker0 = g_mp.on ? MapQpc() : 0.0;
    if (g_mp.on) g_mp.t_route += pt_marker0 - pt_draw0;

    // 5. Current position marker at widget centre (screen space)
    pD2D->SetTransform(base);
    if (g_mp.skip & 4) {
        if (pFactory) pFactory->Release();
        return;
    }
    if (m_desc.style.map.marker_style == 1) { // Directional
        float r = m_desc.style.map.marker_radius;
        D2D1_POINT_2F tip = D2D1::Point2F(cx, cy - r * 1.8f);
        D2D1_POINT_2F pLeft = D2D1::Point2F(cx - r * 0.65f, cy + r * 0.75f);
        D2D1_POINT_2F pRight = D2D1::Point2F(cx + r * 0.65f, cy + r * 0.75f);

        ID2D1PathGeometry* pArrowGeom = nullptr;
        if (pFactory && SUCCEEDED(pFactory->CreatePathGeometry(&pArrowGeom))) {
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
    if (g_mp.on) g_mp.t_marker += MapQpc() - pt_marker0;
    if (pFactory) pFactory->Release();
}

void MapIndicator::Render(ID2D1DeviceContext* pD2D, const TelemFrameState& state) {
    if (!pD2D || !m_pLayer) return;
    const double prof_r0 = g_mp.on ? MapQpc() : 0.0;
    struct ProfEnd { double t0; ~ProfEnd() { if (g_mp.on) { g_mp.t_total += MapQpc() - t0; g_mp.frames++; } } } prof_end{prof_r0};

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
    if (m_desc.style.map.has_pitch && m_pPitchFx && SUCCEEDED(pD2D->CreateCommandList(&pPitchSource))) {
        ID2D1Image* pOldTarget = nullptr;
        pD2D->GetTarget(&pOldTarget);
        pD2D->SetTarget(pPitchSource);
        DrawMapContent(pD2D, state, D2D1::Matrix3x2F::Translation(-left, -top), cx, cy, w, h, true);
        pD2D->SetTarget(pOldTarget);
        if (pOldTarget) pOldTarget->Release();
        pD2D->SetTransform(priorTransform);
        if (SUCCEEDED(pPitchSource->Close())) {
            m_pPitchFx->SetInput(0, pPitchSource);
        } else {
            pPitchSource->Release();
            pPitchSource = nullptr;
        }
    }

    D2D1_ROUNDED_RECT roundedRect = D2D1::RoundedRect(dstRect, radius, radius);
    ID2D1RoundedRectangleGeometry* pRoundedGeom = nullptr;
    pFactory->CreateRoundedRectangleGeometry(&roundedRect, &pRoundedGeom);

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

    // Straight output (export composite): the map content is opaque (tiles, background, track,
    // marker, attribution over them). It is drawn at full opacity; the pipeline then scales ONLY
    // the alpha channel of the map box by the opacity (GetAlphaScale), which leaves straight colour.
    if (g_hud_straight_output && alpha < 0.999f) layerParams.opacity = 1.0f;

    pD2D->PushLayer(&layerParams, m_pLayer);

    if (pPitchSource) {
        pD2D->SetTransform(priorTransform);
        const double pt_img0 = g_mp.on ? MapQpc() : 0.0;
        if (!(g_mp.skip & 8)) pD2D->DrawImage(m_pPitchFx, D2D1::Point2F(left, top));
        if (g_mp.on) g_mp.t_pitch_draw += MapQpc() - pt_img0;
        m_pPitchFx->SetInput(0, nullptr);
        pPitchSource->Release();
    } else {
        DrawMapContent(pD2D, state, priorTransform, cx, cy, w, h, false);
    }
    pD2D->SetTransform(priorTransform);

    // Provider attribution: exact CPU overlay when uploaded, otherwise the native pill.
    auto overlay = m_tile_bitmaps.find(std::make_tuple((int32_t)TELEM_MAP_OVERLAY_Z, 0, 0));
    if (overlay != m_tile_bitmaps.end() && overlay->second) {
        D2D1_SIZE_F os = overlay->second->GetSize();
        D2D1_RECT_F r = D2D1::RectF(left, top, left + os.width, top + os.height);
        pD2D->DrawBitmap(overlay->second, &r, 1.0f, D2D1_BITMAP_INTERPOLATION_MODE_NEAREST_NEIGHBOR);
    } else if (m_pAttributionFormat && m_pAttributionPillBrush && m_pAttributionTextBrush && m_desc.style.map.attribution_text[0] != L'\0') {
        float map_x1 = cx - w * 0.5f;
        float map_y2 = cy + h * 0.5f;

        IDWriteTextLayout* pLayout = nullptr;
        UINT32 textLen = (UINT32)wcslen(m_desc.style.map.attribution_text);
        if (m_pDWriteFactory && SUCCEEDED(m_pDWriteFactory->CreateTextLayout(
                m_desc.style.map.attribution_text, textLen, m_pAttributionFormat,
                std::max(50.0f, w - 16.0f), 100.0f, &pLayout))) {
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
    pD2D->PopLayer();

    if (pRoundedGeom) pRoundedGeom->Release();
    pFactory->Release();

    // 7. Outer border
    if (m_desc.style.map.border_width > 0.0f && m_pBorderBrush) {
        pD2D->DrawRoundedRectangle(&roundedRect, m_pBorderBrush, m_desc.style.map.border_width);
    }
}
