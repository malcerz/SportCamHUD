#ifndef STATIC_LAYER_CACHE_H
#define STATIC_LAYER_CACHE_H

// Pixel-exact cache of an indicator's unchanged drawing (device space).
//
// The first call records `drawStatic` into a command list only to learn its device-space bounds, renders it ONCE into
// a premultiplied BGRA bitmap under the very same transform the direct path would use, and later frames copy that
// bitmap 1:1 (integer rectangle, nearest neighbour) instead of re-tessellating strokes/glyph outlines. The copy is
// exact when the destination below it is transparent (the HUD surface is cleared every frame).
// Not eligible (returns false -> caller draws directly): non axis-aligned/non integer-translation transforms.
#include "hud_profile_counters.h"
#include "../sc_h_nvenc_env.h"
#include <d2d1_1.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>

struct StaticLayer {
    ID2D1Bitmap1* bmp = nullptr;
    int left = 0, top = 0;
    uint32_t w = 0, h = 0;
    D2D1_MATRIX_3X2_F xf = D2D1::Matrix3x2F::Identity();
    uint64_t sig = 0;
    uint32_t tw = 0, th = 0;  // target pixel size and DPI the layer was rendered for
    float dpix = 0, dpiy = 0;
    bool valid = false;       // `bmp` (or "nothing visible") is current for sig + xf
    bool empty = false;       // static content has no visible pixels
    uint32_t builds = 0;      // diagnostics: how many times the layer was rendered
    void Reset() {
        if (bmp) { bmp->Release(); bmp = nullptr; }
        valid = false; empty = false;
    }
};

inline bool StaticLayerEligible(const D2D1_MATRIX_3X2_F& t) {
    auto near_int = [](float v) { return std::fabs(v - std::round(v)) < 1e-4f; };
    return std::fabs(t.m12) < 1e-6f && std::fabs(t.m21) < 1e-6f &&
           std::fabs(std::fabs(t.m11) - 1.0f) < 1e-6f && std::fabs(std::fabs(t.m22) - 1.0f) < 1e-6f &&
           near_int(t.dx) && near_int(t.dy);
}

inline bool StaticLayerSameXf(const D2D1_MATRIX_3X2_F& a, const D2D1_MATRIX_3X2_F& b) {
    return a.m11 == b.m11 && a.m12 == b.m12 && a.m21 == b.m21 && a.m22 == b.m22 && a.dx == b.dx && a.dy == b.dy;
}

// Returns true when the static content has been drawn (from cache or after (re)building it).
template <class F>
bool DrawCachedStatic(ID2D1DeviceContext* dc, StaticLayer& L, uint64_t sig, char kind, F&& drawStatic) {
    // Diagnostics / A-B benchmarking: SC_H_NVIDIA_STATIC_CACHE (or TELEM_NVIDIA_STATIC_CACHE)=0 draws every frame directly.
    // Value "0" = off, "B" = rulers only, "T" = time display only, unset = all.
    static const std::string mode = sc_h_nvenc_env("SC_H_NVIDIA_STATIC_CACHE", "TELEM_NVIDIA_STATIC_CACHE").value_or("");
    if (!mode.empty() && (mode[0] == '0' || mode[0] != kind)) return false;
    D2D1_MATRIX_3X2_F t;
    dc->GetTransform(&t);
    if (!StaticLayerEligible(t)) return false;

    const D2D1_SIZE_U tsz = dc->GetPixelSize();
    float dpix = 0, dpiy = 0;
    dc->GetDpi(&dpix, &dpiy);
    if (!(L.valid && L.sig == sig && StaticLayerSameXf(L.xf, t) && L.tw == tsz.width && L.th == tsz.height &&
          L.dpix == dpix && L.dpiy == dpiy)) {
        L.Reset();
        ID2D1Image* pTarget = nullptr;
        dc->GetTarget(&pTarget);
        if (!pTarget) return false;
        // Only a real bitmap target can host the cache: while FX probes the widget extent the target is a command
        // list (no pixel size) and the content must be drawn directly, without remembering anything.
        ID2D1Bitmap* pTargetBitmap = nullptr;
        if (FAILED(pTarget->QueryInterface(__uuidof(ID2D1Bitmap), (void**)&pTargetBitmap)) || !pTargetBitmap) {
            pTarget->Release();
            return false;
        }
        pTargetBitmap->Release();
        D2D1_SIZE_U ts = dc->GetPixelSize();
        if (ts.width == 0 || ts.height == 0) { pTarget->Release(); return false; }
        // No extent probe: the bitmap covers the whole target and is copied whole (see below).
        int l = 0, tp = 0, r = (int)ts.width, bt = (int)ts.height;
        L.xf = t; L.sig = sig; L.builds++;
        L.tw = ts.width; L.th = ts.height; L.dpix = dpix; L.dpiy = dpiy;
        L.left = l; L.top = tp; L.w = (uint32_t)(r - l); L.h = (uint32_t)(bt - tp);
        D2D1_BITMAP_PROPERTIES1 bp = D2D1::BitmapProperties1(D2D1_BITMAP_OPTIONS_TARGET,
            D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED));
        NoteHudResource();
        // The bitmap covers the WHOLE target and the content is drawn with the unchanged transform: any origin shift
        // changes float rounding of the glyph/stroke coordinates and flips a few anti-aliased edge pixels.
        if (FAILED(dc->CreateBitmap(ts, nullptr, 0, &bp, &L.bmp))) {
            L.bmp = nullptr; L.valid = false;
            pTarget->Release();
            return false;
        }
        dc->SetTarget(L.bmp);
        dc->SetTransform(D2D1::Matrix3x2F::Identity());
        dc->Clear(D2D1::ColorF(0.0f, 0.0f, 0.0f, 0.0f));
        dc->SetTransform(t);
        drawStatic();
        dc->SetTarget(pTarget);
        dc->SetTransform(t);
        pTarget->Release();
        L.valid = true;
        L.empty = false;
    }
    if (!L.empty && L.bmp) {
        dc->SetTransform(D2D1::Matrix3x2F::Identity());
        D2D1_RECT_F dst = D2D1::RectF((float)L.left, (float)L.top, (float)(L.left + L.w), (float)(L.top + L.h));
        dc->DrawBitmap(L.bmp, &dst, 1.0f, D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR, &dst);
        dc->SetTransform(t);
    }
    return true;
}

#endif // STATIC_LAYER_CACHE_H
