// Exact re-implementation of Pillow's AFFINE + BICUBIC transform for an "RGBa" (premultiplied, 4 x 8 bit) image,
// restricted to a destination sub-rectangle.  Same floating-point expressions and evaluation order as
// Pillow libImaging/Geometry.c (affine_transform, bicubic_filter32RGB), so results are bit-identical.
#include <cmath>
#include <cstdint>
#include <cstring>

#define FLOOR_(v) ((v) < 0.0 ? ((int)floor(v)) : ((int)(v)))
static inline int xclip(int x, int n) { return x < 0 ? 0 : (x < n ? x : n - 1); }

static inline void bicubic(double& v, double v1, double v2, double v3, double v4, double d) {
    double p1 = v2;
    double p2 = -v1 + v3;
    double p3 = 2 * (v1 - v2) + v3 - v4;
    double p4 = -v1 + v2 - v3 + v4;
    v = p1 + (d) * (p2 + (d) * (p3 + (d) * p4));
}

static int rotate_scalar(
    const uint8_t* src, int sw, int sh, const double* a,
    int dx0, int dy0, int dw, int dh, const uint8_t* fill, uint8_t* out)
{
    if (!src || !a || !out || sw <= 0 || sh <= 0 || dw <= 0 || dh <= 0) return -1;
    const double a0 = a[0], a1 = a[1], a2 = a[2], a3 = a[3], a4 = a[4], a5 = a[5];
    for (int oy = 0; oy < dh; ++oy) {
        uint8_t* o = out + (size_t)oy * dw * 4;
        const double yin0 = (dy0 + oy) + 0.5;
        for (int ox = 0; ox < dw; ++ox, o += 4) {
            const double xin0 = (dx0 + ox) + 0.5;
            double xin = a0 * xin0 + a1 * yin0 + a2;
            double yin = a3 * xin0 + a4 * yin0 + a5;
            if (xin < 0.0 || xin >= sw || yin < 0.0 || yin >= sh) {
                o[0] = fill[0]; o[1] = fill[1]; o[2] = fill[2]; o[3] = fill[3];
                continue;
            }
            xin -= 0.5; yin -= 0.5;
            int x = FLOOR_(xin), y = FLOOR_(yin);
            const double dx = xin - x, dy = yin - y;
            x--; y--;
            const int x0 = xclip(x + 0, sw) * 4, x1 = xclip(x + 1, sw) * 4, x2 = xclip(x + 2, sw) * 4, x3 = xclip(x + 3, sw) * 4;
            const uint8_t* r0 = src + (size_t)xclip(y, sh) * sw * 4;      // YCLIP(y)
            const uint8_t* r1 = (y + 1 >= 0 && y + 1 < sh) ? src + (size_t)(y + 1) * sw * 4 : nullptr;
            const uint8_t* r2 = (y + 2 >= 0 && y + 2 < sh) ? src + (size_t)(y + 2) * sw * 4 : nullptr;
            const uint8_t* r3 = (y + 3 >= 0 && y + 3 < sh) ? src + (size_t)(y + 3) * sw * 4 : nullptr;
            for (int b = 0; b < 4; ++b) {
                double v1, v2, v3, v4, v;
                bicubic(v1, r0[x0 + b], r0[x1 + b], r0[x2 + b], r0[x3 + b], dx);
                if (r1) bicubic(v2, r1[x0 + b], r1[x1 + b], r1[x2 + b], r1[x3 + b], dx); else v2 = v1;
                if (r2) bicubic(v3, r2[x0 + b], r2[x1 + b], r2[x2 + b], r2[x3 + b], dx); else v3 = v2;
                if (r3) bicubic(v4, r3[x0 + b], r3[x1 + b], r3[x2 + b], r3[x3 + b], dx); else v4 = v3;
                bicubic(v, v1, v2, v3, v4, dy);
                o[b] = v <= 0.0 ? 0 : (v >= 255.0 ? 255 : (uint8_t)v);
            }
        }
    }
    return 0;
}

extern "C" int sc_h_trackup_rotate_avx2(const uint8_t*, int, int, const double*, int, int, int, int, const uint8_t*, uint8_t*);
#include <intrin.h>
static bool has_avx2() {
    int r[4]; __cpuid(r, 0); if (r[0] < 7) return false;
    __cpuid(r, 1); bool osx = (r[2] & (1 << 27)) != 0, avx = (r[2] & (1 << 28)) != 0;
    if (!osx || !avx) return false;
    if ((_xgetbv(0) & 6) != 6) return false;
    __cpuidex(r, 7, 0); return (r[1] & (1 << 5)) != 0;
}
extern "C" __declspec(dllexport) int sc_h_trackup_rotate_bicubic_rgba(
    const uint8_t* src, int sw, int sh, const double* a, int dx0, int dy0, int dw, int dh, const uint8_t* fill, uint8_t* out)
{
    static const int mode = []() { return has_avx2() ? 1 : 0; }();
    if (!src || !a || !out || sw <= 0 || sh <= 0 || dw <= 0 || dh <= 0) return -1;
    if (mode == 1) return sc_h_trackup_rotate_avx2(src, sw, sh, a, dx0, dy0, dw, dh, fill, out);
    return rotate_scalar(src, sw, sh, a, dx0, dy0, dw, dh, fill, out);
}
extern "C" __declspec(dllexport) int sc_h_trackup_rotate_mode() { return has_avx2() ? 1 : 0; }
extern "C" __declspec(dllexport) int sc_h_trackup_rotate_scalar(
    const uint8_t* src, int sw, int sh, const double* a, int dx0, int dy0, int dw, int dh, const uint8_t* fill, uint8_t* out)
{ return rotate_scalar(src, sw, sh, a, dx0, dy0, dw, dh, fill, out); }
