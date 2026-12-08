// AVX2 kernel: the 4 colour bands of a pixel are the 4 double lanes; every lane performs exactly the scalar
// operation sequence of Pillow's BICUBIC macro (no FMA, no reassociation), so results are bit-identical.
#include <immintrin.h>
#include <cmath>
#include <cstdint>
#define FLOOR_(v) ((v) < 0.0 ? ((int)floor(v)) : ((int)(v)))
static inline int clip_(int x, int n) { return x < 0 ? 0 : (x < n ? x : n - 1); }

static inline __m256d load4(const uint8_t* p) {
    return _mm256_cvtepi32_pd(_mm_cvtepu8_epi32(_mm_cvtsi32_si128(*(const int*)p)));
}
// BICUBIC(v, v1, v2, v3, v4, d)
static inline __m256d cubic(__m256d v1, __m256d v2, __m256d v3, __m256d v4, __m256d d) {
    const __m256d two = _mm256_set1_pd(2.0);
    __m256d p1 = v2;
    __m256d p2 = _mm256_add_pd(_mm256_sub_pd(_mm256_setzero_pd(), v1), v3);                       // -v1 + v3
    __m256d p3 = _mm256_sub_pd(_mm256_add_pd(_mm256_mul_pd(two, _mm256_sub_pd(v1, v2)), v3), v4); // 2*(v1-v2)+v3-v4
    __m256d p4 = _mm256_add_pd(_mm256_sub_pd(_mm256_add_pd(_mm256_sub_pd(_mm256_setzero_pd(), v1), v2), v3), v4); // -v1+v2-v3+v4
    return _mm256_add_pd(p1, _mm256_mul_pd(d, _mm256_add_pd(p2, _mm256_mul_pd(d, _mm256_add_pd(p3, _mm256_mul_pd(d, p4))))));
}

extern "C" int sc_h_trackup_rotate_avx2(const uint8_t* src, int sw, int sh, const double* a,
                                      int dx0, int dy0, int dw, int dh, const uint8_t* fill, uint8_t* out)
{
    const double a0 = a[0], a1 = a[1], a2 = a[2], a3 = a[3], a4 = a[4], a5 = a[5];
    const size_t stride = (size_t)sw * 4;
    const __m256d zero = _mm256_setzero_pd(), c255 = _mm256_set1_pd(255.0);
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
            const double dxs = xin - x, dys = yin - y;
            x--; y--;
            const int x0 = clip_(x, sw) * 4, x1 = clip_(x + 1, sw) * 4, x2 = clip_(x + 2, sw) * 4, x3 = clip_(x + 3, sw) * 4;
            const uint8_t* rp[4];
            rp[0] = src + (size_t)clip_(y, sh) * stride;
            for (int k = 1; k < 4; ++k) rp[k] = (y + k >= 0 && y + k < sh) ? src + (size_t)(y + k) * stride : rp[k - 1];
            const __m256d dx = _mm256_set1_pd(dxs), dy = _mm256_set1_pd(dys);
            __m256d v[4];
            for (int k = 0; k < 4; ++k) {
                if (k > 0 && rp[k] == rp[k - 1]) { v[k] = v[k - 1]; continue; }   // v_k = v_{k-1} when the row is outside
                v[k] = cubic(load4(rp[k] + x0), load4(rp[k] + x1), load4(rp[k] + x2), load4(rp[k] + x3), dx);
            }
            __m256d r = cubic(v[0], v[1], v[2], v[3], dy);
            // clamp then truncate toward zero ((UINT8)v): v<=0 -> 0, v>=255 -> 255
            r = _mm256_min_pd(_mm256_max_pd(r, zero), c255);
            __m128i i32 = _mm256_cvttpd_epi32(r);
            __m128i i16 = _mm_packus_epi32(i32, i32);
            __m128i i8 = _mm_packus_epi16(i16, i16);
            *(int*)o = _mm_cvtsi128_si32(i8);
        }
    }
    return 0;
}
