#ifndef MAP_INDICATOR_H
#define MAP_INDICATOR_H

#include "indicator_base.h"
#include <wincodec.h>
#include <d2d1_2.h>
#include <d2d1effects.h>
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
    MapIndicator(const TelemIndicatorDesc& desc);
    virtual ~MapIndicator();

    bool CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) override;
    void DiscardDeviceResources() override;
    void Render(ID2D1DeviceContext* pD2D, const TelemFrameState& state) override;

    const std::string& GetKey() const override { return m_key; }
    TelemIndicatorType GetType() const override { return TELEM_IND_MAP; }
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

    void SetRoute(const double* lats, const double* lons, uint32_t count);
    bool PreloadTile(int32_t z, int32_t x, int32_t y, const void* data, uint32_t size_bytes);
    void GetCacheStats(TelemMapCacheStats& out_stats) const;

private:
    bool DecodeTileToBitmap(int32_t z, int32_t x, int32_t y, const void* data, uint32_t size_bytes);
    void BuildRouteGeometry(ID2D1Factory* pFactory);
    // P1.3: the full route polyline is re-tessellated by Direct2D on every frame (~38 ms at 1.8k points).
    // Only the segments near the visible window can reach the clipped map box, so a geometry restricted
    // to a (cached, enlarged) window around the position is drawn instead. Round joins/caps and no dashes
    // make the visible pixels identical to stroking the whole polyline.
    void UpdateRouteCullGeometry(ID2D1Factory* pFactory, double cpx, double cpy, double need_r);
    // Radius (canvas px, around the map centre) of the source region the pitch homography can sample for the
    // visible box: inverse homography of the box corners. Returns a negative value when it is unbounded.
    double PitchSourceRadius(float cx, float cy, float w, float h) const;
    // Route window (cull geometry + cached stroke mesh) for the current position; no drawing. Called before a
    // command-list target is set so that GPU resources are created against the plain HUD target.
    void PrepareRouteWindow(ID2D1DeviceContext* pD2D, const TelemFrameState& state, float cx, float cy, float w, float h, bool overscan);
    void DrawMapContent(ID2D1DeviceContext* pD2D, const TelemFrameState& state, const D2D1_MATRIX_3X2_F& base,
                        float cx, float cy, float w, float h, bool overscan);

private:
    TelemIndicatorDesc m_desc;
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
    ID2D1PathGeometry*              m_pRouteCullGeom = nullptr;
    // Stroked realization of the cull window, tessellated once per window. Its geometry is stored relative to the
    // integer origin (m_real_ox, m_real_oy): world pixels are ~8e6 at zoom 15, where float32 cannot hold a 12 px stroke.
    ID2D1GeometryRealization*       m_pRouteReal = nullptr;
    double                          m_real_ox = 0.0, m_real_oy = 0.0;
    std::vector<D2D1_POINT_2F>      m_route_pts;          // world-pixel route, the exact floats of m_pRouteGeometry
    double                          m_cull_cx = 0.0, m_cull_cy = 0.0, m_cull_r = -1.0;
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
