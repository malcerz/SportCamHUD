#ifndef MAP_INDICATOR_H
#define MAP_INDICATOR_H

#include "indicator_base.h"
#include <wincodec.h>
#include <d2d1effects.h>
#include <d2d1_2.h>
#include <vector>
#include <map>
#include <tuple>
#include <memory>
#include <mutex>
#include <cmath>
#include <algorithm>

struct MercatorPoint {
    double x; // world pixel X at current zoom
    double y; // world pixel Y at current zoom
};

inline MercatorPoint LatLonToWorldPixels(double lat, double lon, int zoom) {
    double n = std::pow(2.0, zoom);
    double x_tile = (lon + 180.0) / 360.0 * n;
    double lat_rad = lat * (3.14159265358979323846 / 180.0);
    double y_tile = (1.0 - std::log(std::tan(lat_rad) + 1.0 / std::cos(lat_rad)) / 3.14159265358979323846) / 2.0 * n;
    return { x_tile * 256.0, y_tile * 256.0 };
}

class MapIndicator : public IndicatorBase {
public:
    MapIndicator(const ScHIndicatorDesc& desc);
    virtual ~MapIndicator();

    bool CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) override;
    void DiscardDeviceResources() override;
    void Render(ID2D1DeviceContext* pD2D, const ScHFrameState& state) override;

    const std::string& GetKey() const override { return m_key; }
    ScHIndicatorType GetType() const override { return SC_H_IND_MAP; }
    int32_t GetZOrder() const override { return m_desc.z_order; }
    bool GetStraightBounds(D2D1_RECT_F* rect) const override { return GetFixedBounds(rect); }
    bool GetAlphaScale(D2D1_RECT_F* rect, float* factor) const override {
        float a = m_desc.style.map.alpha;
        if (a > 1.0f) a /= 255.0f;
        if (a >= 0.999f || !GetFixedBounds(rect)) return false;
        *factor = std::max(0.0f, a);
        return true;
    }
    bool GetFixedBounds(D2D1_RECT_F* out) const override {
        const float w = m_desc.style.map.width, h = m_desc.style.map.height;
        *out = D2D1::RectF(m_desc.style.map.canvas_x - w * 0.5f, m_desc.style.map.canvas_y - h * 0.5f,
                           m_desc.style.map.canvas_x + w * 0.5f, m_desc.style.map.canvas_y + h * 0.5f);
        return true;
    }

#ifdef SC_H_GENERIC_ENABLE_GPU_HUD
    // Generic renders a reference HUD while selecting tiles at output resolution.
    void SetWorldScale(float scale) { m_world_scale = scale; }
#endif
    void SetRoute(const double* lats, const double* lons, uint32_t count);
    bool PreloadTile(int32_t z, int32_t x, int32_t y, const void* data, uint32_t size_bytes);
    void GetCacheStats(ScHMapCacheStats& out_stats) const;

private:
    bool DecodeTileToBitmap(int32_t z, int32_t x, int32_t y, const void* data, uint32_t size_bytes);
    void BuildRouteGeometry(ID2D1Factory* pFactory);
#ifdef SC_H_NVENC_ENABLE_ROUTE_CULL
    // P1.3/P1.4: the full route polyline is re-tessellated by Direct2D on every frame (~38 ms at 1.8k points).
    // Only the segments near the visible window can reach the clipped map box, so a geometry restricted
    // to a (cached, enlarged) window around the position is drawn instead. Round joins/caps and no dashes
    // make the visible pixels identical to stroking the whole polyline.
    void UpdateRouteCullGeometry(ID2D1Factory* pFactory, double cpx, double cpy, double need_r);
    // Radius (canvas px, around the map centre) of the source region the pitch homography can sample for the
    // visible box: inverse homography of the box corners. Returns a negative value when it is unbounded.
    double PitchSourceRadius(float cx, float cy, float w, float h) const;
    // Canvas coordinates of the source points the homography maps to the 4 box corners (same maths as
    // PitchSourceRadius). Returns false when the preimage is unbounded.
    bool PitchSourceQuad(float cx, float cy, float w, float h, D2D1_POINT_2F out[4]) const;
    // Tight route windows (SC_H_NV_MAP_ROUTE_CULL = D / Q). Both keep every segment incident to a convex-hull
    // vertex (identical geometry bounds) and every segment that can reach the sampled source region:
    //   D: disc |p - c| <= need_r + slack around a cached centre c (rebuilt when the position moved > slack);
    //   Q: the world-space preimage quad of the box, inflated by `margin`, rebuilt for every new quad.
    void UpdateRouteCullDisc(ID2D1Factory* pFactory, double cpx, double cpy, double need_r);
    void UpdateRouteCullQuad(ID2D1Factory* pFactory, const D2D1_POINT_2F quad[4], double margin);
    template <class Keep> ID2D1PathGeometry* BuildRouteSubset(ID2D1Factory* pFactory, Keep&& keep, size_t& kept) const;
#endif
    void RenderMap(ID2D1DeviceContext* pD2D, const ScHFrameState& state);
    void DrawMapContent(ID2D1DeviceContext* pD2D, const ScHFrameState& state, const D2D1_MATRIX_3X2_F& base,
                        float cx, float cy, float w, float h, bool overscan);

private:
#ifdef SC_H_GENERIC_ENABLE_GPU_HUD
    float m_world_scale = 1.0f;
#endif
    ScHIndicatorDesc m_desc;
    std::string        m_key;

    // Direct2D & WIC resources
    ID2D1DeviceContext*             m_pD2D;
    IWICImagingFactory*             m_pWicFactory;
    ID2D1SolidColorBrush*           m_pTrackBrush;
    ID2D1SolidColorBrush*           m_pMarkerBrush;
    ID2D1SolidColorBrush*           m_pMarkerBorderBrush;
    ID2D1SolidColorBrush*           m_pBorderBrush;
    ID2D1SolidColorBrush*           m_pBgBrush;
    ID2D1StrokeStyle*               m_pTrackStrokeStyle;
    ID2D1Effect*                    m_pPitchFx;   // 3D transform with the pitch homography
    ID2D1Layer*                     m_pLayer;
    ID2D1PathGeometry*              m_pRouteGeometry;
#ifdef SC_H_NVENC_ENABLE_ROUTE_CULL
    ID2D1PathGeometry*              m_pRouteCullGeom = nullptr;
    std::vector<D2D1_POINT_2F>      m_route_pts;          // world-pixel route, the exact floats of m_pRouteGeometry
    std::vector<uint8_t>            m_route_hull_mask;    // 1 for vertices on the 2D convex hull of m_route_pts
    double                          m_cull_cx = 0.0, m_cull_cy = 0.0, m_cull_r = -1.0;
    size_t                          m_cull_kept = 0;
    // Experiments (SC_H_NV_MAP_EXP, diagnostics only): separate recording context, command-list reuse,
    // route geometry realization.
    ID2D1DeviceContext*             m_pRecDC = nullptr;
    ID2D1CommandList*               m_pLastList = nullptr;
    double                          m_last_key[4] = {};
    ID2D1GeometryRealization*       m_pRouteRealization = nullptr;
    char                            m_cull_kind = 0;        // window held by m_pRouteCullGeom: '1', 'D', 'Q'
    D2D1_POINT_2F                   m_cull_quad[4] = {};
    double                          m_cull_margin = -1.0;
#endif
    IDWriteFactory*                 m_pDWriteFactory;
    IDWriteTextFormat*              m_pAttributionFormat;
    ID2D1SolidColorBrush*           m_pAttributionPillBrush;
    ID2D1SolidColorBrush*           m_pAttributionTextBrush;

    // Route points in lat/lon
    std::vector<std::pair<double, double>> m_route_lat_lon;

    // Tile storage: raw buffers kept until D2D context is ready
    std::map<std::tuple<int, int, int>, std::vector<uint8_t>> m_pending_tiles;
    // Decoded D2D bitmap cache
    std::map<std::tuple<int, int, int>, ID2D1Bitmap*>         m_tile_bitmaps;

    // Cache accounting
    mutable uint32_t m_cache_hits;
    mutable uint32_t m_cache_misses;
    uint64_t         m_peak_vram_bytes;
};

#endif // MAP_INDICATOR_H
