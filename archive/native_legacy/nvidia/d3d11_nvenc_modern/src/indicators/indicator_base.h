#ifndef INDICATOR_BASE_H
#define INDICATOR_BASE_H

#include <d2d1_1.h>
#include <dwrite.h>
#include <string>
#include <memory>
#include "telem_nvenc_api.h"

// Helper to convert 0xAARRGGBB to D2D1_COLOR_F
inline D2D1_COLOR_F ColorFromHex(uint32_t c) {
    float a = ((c >> 24) & 0xFF) / 255.0f;
    float r = ((c >> 16) & 0xFF) / 255.0f;
    float g = ((c >> 8) & 0xFF) / 255.0f;
    float b = (c & 0xFF) / 255.0f;
    return D2D1::ColorF(r, g, b, a);
}

// Export composite: ID3D11VideoContext::VideoProcessorBlt blends the HUD stream as STRAIGHT alpha.
// When true (set by the export loop for its own thread), widgets with large translucent colour
// areas (reference chart layer, map) write straight colour into the D2D target instead of
// premultiplied colour. The GUI preview reads the target as premultiplied and keeps this false.
inline thread_local bool g_hud_straight_output = false;

class IndicatorBase {
public:
    virtual ~IndicatorBase() = default;

    virtual bool CreateDeviceResources(ID2D1DeviceContext* pD2D, IDWriteFactory* pDWrite) = 0;
    virtual void DiscardDeviceResources() = 0;
    virtual void Render(ID2D1DeviceContext* pD2D, const TelemFrameState& state) = 0;

    virtual const std::string& GetKey() const = 0;
    virtual TelemIndicatorType GetType() const = 0;
    virtual int32_t GetZOrder() const = 0;
    // Canvas-space extent when it is known without rendering (e.g. the map box).
    virtual bool GetFixedBounds(D2D1_RECT_F* /*out*/) const { return false; }
    // Straight-output export: canvas rect whose alpha must be multiplied by factor after D2D
    // (widget drawn opaque, translucency applied to alpha only).
    virtual bool GetAlphaScale(D2D1_RECT_F* /*rect*/, float* /*factor*/) const { return false; }
    // Straight-output export: canvas rect this widget already fills with straight colour
    // (must not be unpremultiplied again).
    virtual bool GetStraightBounds(D2D1_RECT_F* /*rect*/) const { return false; }
};

#endif // INDICATOR_BASE_H
