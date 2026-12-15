// sc_h_d3d11_generic.cpp - vendor-neutral Generic D3D11 export pipeline.
//
// One code path for every D3D11 GPU:
//   libavformat demux -> libavcodec decode (D3D11VA on the selected adapter,
//   software fallback) -> D3D11 pixel-shader compositor (CPU-prepared RGBA HUD
//   onto the P010/NV12 frame) -> libavcodec encoder on the SAME device
//   (hevc_nvenc / hevc_amf / hevc_qsv / hevc_mf) -> Annex-B bitstream written to
//   a caller-owned handle (the project's live A/V mux reads it).
//
// The compositor reproduces the CPU reference (FFmpeg overlay=format=yuv420p10):
// luma per pixel, chroma from a 2-tap horizontal box + 8-tap vertical filter of
// 4:4:4 chroma, alpha box-averaged per 2x2 block.  No vendor SDK is needed for
// rendering; vendor encoders are reached only through libavcodec.

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d11_1.h>
#include <dxgi1_4.h>
#include <d3dcompiler.h>
#include <d2d1_1.h>
#include <d2d1effects.h>
#include <dwrite.h>
#include <dwrite_3.h>
#include <wincodec.h>
#include <objbase.h>
#include <stdio.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

extern "C" {
#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libavutil/hwcontext.h>
#include <libavutil/hwcontext_d3d11va.h>
#include <libavutil/opt.h>
#include <libavutil/pixdesc.h>
}

#include "sc_h_d3d11_generic.h"
#include "sc_h_generic_env.h"

static_assert(sizeof(ScHGenericSourceSegment) == 32, "ScHGenericSourceSegment must be 32 bytes");
static_assert(sizeof(ScHGenericPipelineConfig) == 200, "ScHGenericPipelineConfig must be 200 bytes");
#ifdef SC_H_GENERIC_ENABLE_GPU_HUD
#include "sc_h_generic_gpu_hud.h"
#endif

// AMF SDK headers (header-only; the runtime is the display driver's
// amfrt64.dll).  Used only by the explicit "amf_native" encoder (P2.A).
#include "AMF/core/Factory.h"
#include "AMF/components/VideoEncoderHEVC.h"

// Render-target surfaces the pipeline owns for the native AMF encoder.  The
// encoder holds an input surface until its packet is returned (no B-frames:
// output order = input order), so a slot is reused only when the frame that
// last used it has come back; one extra slot keeps a margin.
#define AMF_RING 8

// Preview tap: staging slots read back asynchronously (see sc_h_generic_preview_*).
#define PV_RING 3

#define SC_H_GENERIC_EXPORT extern "C" __declspec(dllexport)
#define SAFE_RELEASE(p) do { if (p) { (p)->Release(); (p) = nullptr; } } while (0)

// ---------------------------------------------------------------------------
// Logging / timing
// ---------------------------------------------------------------------------

static char g_last_error[512];

static void sc_h_generic_log(const char* fmt, ...) {
    char buf[1024];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    fprintf(stderr, "[GENERIC D3D11] %s\n", buf);
    fflush(stderr);
}

static int sc_h_generic_fail(int code, const char* fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_last_error, sizeof(g_last_error), fmt, ap);
    va_end(ap);
    sc_h_generic_log("ERROR %d: %s", code, g_last_error);
    return code;
}

static double qpc_ms(void) {
    static LARGE_INTEGER freq;
    LARGE_INTEGER t;
    if (!freq.QuadPart) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t);
    return (double)t.QuadPart * 1000.0 / (double)freq.QuadPart;
}

static void utf8_from_wide(const wchar_t* w, char* out, int n) {
    if (!WideCharToMultiByte(CP_UTF8, 0, w, -1, out, n, nullptr, nullptr)) out[0] = 0;
}

// ---------------------------------------------------------------------------
// Device creation
// ---------------------------------------------------------------------------

static const D3D_FEATURE_LEVEL kLevels[] = {
    D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0, D3D_FEATURE_LEVEL_10_1, D3D_FEATURE_LEVEL_10_0,
};

static HRESULT get_adapter(int index, uint32_t luid_low, int32_t luid_high, IDXGIAdapter1** out) {
    IDXGIFactory1* factory = nullptr;
    HRESULT hr = CreateDXGIFactory1(__uuidof(IDXGIFactory1), (void**)&factory);
    if (FAILED(hr)) return hr;
    hr = DXGI_ERROR_NOT_FOUND;
    IDXGIAdapter1* adapter = nullptr;
    for (UINT i = 0; factory->EnumAdapters1(i, &adapter) != DXGI_ERROR_NOT_FOUND; ++i) {
        DXGI_ADAPTER_DESC1 d;
        adapter->GetDesc1(&d);
        bool match = index >= 0 ? (int)i == index
                                : (d.AdapterLuid.LowPart == luid_low && d.AdapterLuid.HighPart == luid_high);
        if (match) { *out = adapter; hr = S_OK; break; }
        adapter->Release();
    }
    factory->Release();
    return hr;
}

static HRESULT create_device(IDXGIAdapter1* adapter, bool video, ID3D11Device** dev, ID3D11DeviceContext** ctx,
                             D3D_FEATURE_LEVEL* fl) {
    UINT flags = D3D11_CREATE_DEVICE_BGRA_SUPPORT | (video ? D3D11_CREATE_DEVICE_VIDEO_SUPPORT : 0);
    HRESULT hr = D3D11CreateDevice(adapter, D3D_DRIVER_TYPE_UNKNOWN, nullptr, flags, kLevels,
                                   ARRAYSIZE(kLevels), D3D11_SDK_VERSION, dev, fl, ctx);
    if (hr == E_INVALIDARG) {  // pre-11.1 runtimes reject the 11_1 entry
        hr = D3D11CreateDevice(adapter, D3D_DRIVER_TYPE_UNKNOWN, nullptr, flags, kLevels + 1,
                               ARRAYSIZE(kLevels) - 1, D3D11_SDK_VERSION, dev, fl, ctx);
    }
    return hr;
}

// Creates RTV + SRV on both planes of a small planar texture: the compositor
// needs exactly this, so a format-support bit alone is not taken as proof.
static int test_planar_views(ID3D11Device* dev, DXGI_FORMAT fmt) {
    bool ten = fmt == DXGI_FORMAT_P010;
    D3D11_TEXTURE2D_DESC td = {};
    td.Width = 64; td.Height = 64; td.MipLevels = 1; td.ArraySize = 1; td.Format = fmt;
    td.SampleDesc.Count = 1; td.Usage = D3D11_USAGE_DEFAULT;
    td.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    ID3D11Texture2D* tex = nullptr;
    if (FAILED(dev->CreateTexture2D(&td, nullptr, &tex))) return 0;
    int ok = 1;
    DXGI_FORMAT pf[2] = { ten ? DXGI_FORMAT_R16_UNORM : DXGI_FORMAT_R8_UNORM,
                          ten ? DXGI_FORMAT_R16G16_UNORM : DXGI_FORMAT_R8G8_UNORM };
    for (int p = 0; p < 2 && ok; ++p) {
        D3D11_RENDER_TARGET_VIEW_DESC rd = {};
        rd.Format = pf[p]; rd.ViewDimension = D3D11_RTV_DIMENSION_TEXTURE2D;
        ID3D11RenderTargetView* rtv = nullptr;
        D3D11_SHADER_RESOURCE_VIEW_DESC sd = {};
        sd.Format = pf[p]; sd.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2D; sd.Texture2D.MipLevels = 1;
        ID3D11ShaderResourceView* srv = nullptr;
        if (FAILED(dev->CreateRenderTargetView(tex, &rd, &rtv))) ok = 0;
        if (ok && FAILED(dev->CreateShaderResourceView(tex, &sd, &srv))) ok = 0;
        SAFE_RELEASE(rtv);
        SAFE_RELEASE(srv);
    }
    tex->Release();
    return ok;
}

static void probe_d2d_capabilities(ID3D11Device* dev, ScHGenericAdapterInfo* info) {
    if (!dev || !info) return;
    uint32_t caps = 0;

    D3D11_TEXTURE2D_DESC td = {};
    td.Width = 64; td.Height = 64; td.MipLevels = 1; td.ArraySize = 1; td.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    td.SampleDesc.Count = 1; td.Usage = D3D11_USAGE_DEFAULT;
    td.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    ID3D11Texture2D* tex = nullptr;
    IDXGISurface1* surf = nullptr;
    if ((dev->GetCreationFlags() & D3D11_CREATE_DEVICE_BGRA_SUPPORT) != 0 &&
        SUCCEEDED(dev->CreateTexture2D(&td, nullptr, &tex)) &&
        SUCCEEDED(tex->QueryInterface(__uuidof(IDXGISurface1), (void**)&surf))) {
        caps |= SC_H_GENERIC_HUD_CAP_D3D11_BGRA;
    }

    // 1) Basic Direct2D 1.0 (DXGI surface render target)
    if (surf) {
        ID2D1Factory* factory = nullptr;
        ID2D1RenderTarget* rt = nullptr;
        if (SUCCEEDED(D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED, __uuidof(ID2D1Factory), nullptr,
                                        (void**)&factory))) {
            D2D1_RENDER_TARGET_PROPERTIES props = D2D1::RenderTargetProperties(
                D2D1_RENDER_TARGET_TYPE_HARDWARE,
                D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED));
            info->d2d_ok = SUCCEEDED(factory->CreateDxgiSurfaceRenderTarget(surf, &props, &rt)) ? 1 : 0;
        }
        SAFE_RELEASE(rt);
        SAFE_RELEASE(factory);
    }

    // Explicit diagnostic fault injection for D2D 1.1 / GPU HUD probe tests.
    auto fail_probe = sc_h_generic_env("SC_H_GENERIC_TEST_D2D_FAIL", "TELEM_GENERIC_TEST_D2D_FAIL");
    const bool inject_fail = fail_probe && !fail_probe->empty() && fail_probe->c_str()[0] == '1';

    // 2) Direct2D 1.1 (IDXGIDevice -> D2D1CreateDevice -> ID2D1DeviceContext -> BGRA premultiplied target -> Effects)
    IDXGIDevice* dxgi_dev = nullptr;
    if (!inject_fail && SUCCEEDED(dev->QueryInterface(__uuidof(IDXGIDevice), (void**)&dxgi_dev))) {
        caps |= SC_H_GENERIC_HUD_CAP_DXGI_DEVICE;
    }

    typedef HRESULT(WINAPI* PFN_D2D1CreateDevice)(IDXGIDevice*, const D2D1_CREATION_PROPERTIES*, ID2D1Device**);
    HMODULE hD2D = LoadLibraryW(L"d2d1.dll");
    PFN_D2D1CreateDevice pfnCreateDevice =
        hD2D ? (PFN_D2D1CreateDevice)GetProcAddress(hD2D, "D2D1CreateDevice") : nullptr;
    ID2D1Device* d2d_dev = nullptr;
    ID2D1DeviceContext* d2d_ctx = nullptr;
    ID2D1Bitmap1* d2d_target = nullptr;
    if (!inject_fail && dxgi_dev && pfnCreateDevice &&
        SUCCEEDED(pfnCreateDevice(dxgi_dev, nullptr, &d2d_dev)) && d2d_dev) {
        caps |= SC_H_GENERIC_HUD_CAP_D2D1_DEVICE;
        if (SUCCEEDED(d2d_dev->CreateDeviceContext(D2D1_DEVICE_CONTEXT_OPTIONS_NONE, &d2d_ctx)) && d2d_ctx) {
            caps |= SC_H_GENERIC_HUD_CAP_D2D1_CONTEXT;
            if (surf) {
                D2D1_BITMAP_PROPERTIES1 bp = {};
                bp.pixelFormat.format = DXGI_FORMAT_B8G8R8A8_UNORM;
                bp.pixelFormat.alphaMode = D2D1_ALPHA_MODE_PREMULTIPLIED;
                bp.dpiX = 96.0f;
                bp.dpiY = 96.0f;
                bp.bitmapOptions = D2D1_BITMAP_OPTIONS_TARGET | D2D1_BITMAP_OPTIONS_CANNOT_DRAW;
                if (SUCCEEDED(d2d_ctx->CreateBitmapFromDxgiSurface(surf, &bp, &d2d_target)) && d2d_target) {
                    d2d_ctx->SetTarget(d2d_target);
                    d2d_ctx->SetTarget(nullptr);
                    caps |= SC_H_GENERIC_HUD_CAP_D2D1_TARGET;
                }
            }
            const IID req_fx[] = {
                CLSID_D2D1Shadow,
                CLSID_D2D12DAffineTransform,
                CLSID_D2D1ColorMatrix,
                CLSID_D2D13DTransform,
            };
            bool fx_ok = true;
            for (const IID& clsid : req_fx) {
                ID2D1Effect* fx = nullptr;
                if (FAILED(d2d_ctx->CreateEffect(clsid, &fx)) || !fx) {
                    fx_ok = false;
                }
                SAFE_RELEASE(fx);
            }
            if (fx_ok) caps |= SC_H_GENERIC_HUD_CAP_D2D1_EFFECTS;
        }
    }
    if (d2d_ctx) d2d_ctx->SetTarget(nullptr);
    SAFE_RELEASE(d2d_target);
    SAFE_RELEASE(d2d_ctx);
    SAFE_RELEASE(d2d_dev);
    SAFE_RELEASE(dxgi_dev);
    if (hD2D) FreeLibrary(hD2D);

    // 3) DirectWrite (isolated factory + IDWriteFactory3 for FontCache)
    typedef HRESULT(WINAPI* PFN_DWriteCreateFactory)(DWRITE_FACTORY_TYPE, REFIID, IUnknown**);
    HMODULE hDWrite = LoadLibraryW(L"dwrite.dll");
    PFN_DWriteCreateFactory pfnDW =
        hDWrite ? (PFN_DWriteCreateFactory)GetProcAddress(hDWrite, "DWriteCreateFactory") : nullptr;
    IDWriteFactory* dw_factory = nullptr;
    IDWriteFactory3* dw_factory3 = nullptr;
    if (pfnDW &&
        SUCCEEDED(pfnDW(DWRITE_FACTORY_TYPE_ISOLATED, __uuidof(IDWriteFactory), (IUnknown**)&dw_factory)) &&
        dw_factory &&
        SUCCEEDED(dw_factory->QueryInterface(__uuidof(IDWriteFactory3), (void**)&dw_factory3)) &&
        dw_factory3) {
        caps |= SC_H_GENERIC_HUD_CAP_DWRITE;
    }
    SAFE_RELEASE(dw_factory3);
    SAFE_RELEASE(dw_factory);
    if (hDWrite) FreeLibrary(hDWrite);

    // 4) WIC (CLSID_WICImagingFactory + IWICFormatConverter under MTA)
    typedef HRESULT(WINAPI* PFN_CoIncrementMTAUsage)(void**);
    typedef HRESULT(WINAPI* PFN_CoDecrementMTAUsage)(void*);
    HMODULE hOle32 = LoadLibraryW(L"ole32.dll");
    PFN_CoIncrementMTAUsage pfnIncMTA =
        hOle32 ? (PFN_CoIncrementMTAUsage)GetProcAddress(hOle32, "CoIncrementMTAUsage") : nullptr;
    PFN_CoDecrementMTAUsage pfnDecMTA =
        hOle32 ? (PFN_CoDecrementMTAUsage)GetProcAddress(hOle32, "CoDecrementMTAUsage") : nullptr;
    void* mta_cookie = nullptr;
    bool com_mta_ok = false;
    bool com_inited = false;
    if (pfnIncMTA && pfnDecMTA && SUCCEEDED(pfnIncMTA(&mta_cookie))) {
        com_mta_ok = true;
    } else {
        const HRESULT com_hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        com_inited = SUCCEEDED(com_hr);
        // RPC_E_CHANGED_MODE means the caller already owns an STA. Do not
        // initialize it a second time: that would add an unbalanced COM ref.
        com_mta_ok = com_inited || com_hr == RPC_E_CHANGED_MODE;
    }
    if (com_mta_ok) {
        static const GUID kClsidWicImagingFactory = {
            0xcacaf262, 0x9370, 0x4615, { 0xa1, 0x3b, 0x9f, 0x55, 0x39, 0xda, 0x4c, 0x0a }
        };
        IWICImagingFactory* wic = nullptr;
        IWICFormatConverter* conv = nullptr;
        if (SUCCEEDED(CoCreateInstance(kClsidWicImagingFactory, nullptr, CLSCTX_INPROC_SERVER,
                                       __uuidof(IWICImagingFactory), (void**)&wic)) &&
            wic && SUCCEEDED(wic->CreateFormatConverter(&conv)) && conv) {
            caps |= SC_H_GENERIC_HUD_CAP_WIC;
        }
        SAFE_RELEASE(conv);
        SAFE_RELEASE(wic);
        if (mta_cookie && pfnDecMTA) pfnDecMTA(mta_cookie);
        if (com_inited) CoUninitialize();
    }
    if (hOle32) FreeLibrary(hOle32);

#ifdef SC_H_GENERIC_ENABLE_GPU_HUD
    caps |= SC_H_GENERIC_HUD_CAP_COMPILED_IN;
#endif

    const uint32_t d2d11_req = SC_H_GENERIC_HUD_CAP_D3D11_BGRA | SC_H_GENERIC_HUD_CAP_DXGI_DEVICE | SC_H_GENERIC_HUD_CAP_D2D1_DEVICE |
                               SC_H_GENERIC_HUD_CAP_D2D1_CONTEXT | SC_H_GENERIC_HUD_CAP_D2D1_TARGET;
    const uint32_t hud_req = d2d11_req | SC_H_GENERIC_HUD_CAP_D2D1_EFFECTS | SC_H_GENERIC_HUD_CAP_DWRITE |
                             SC_H_GENERIC_HUD_CAP_WIC | SC_H_GENERIC_HUD_CAP_COMPILED_IN;
    info->d2d11_ok = ((caps & d2d11_req) == d2d11_req) ? 1 : 0;
    info->gpu_hud_caps = caps;
    info->gpu_hud_ok = ((caps & hud_req) == hud_req) ? 1 : 0;

    SAFE_RELEASE(surf);
    SAFE_RELEASE(tex);
}

static void probe_video(ID3D11Device* dev, ScHGenericAdapterInfo* info) {
    ID3D11VideoDevice* vd = nullptr;
    if (FAILED(dev->QueryInterface(__uuidof(ID3D11VideoDevice), (void**)&vd))) return;
    info->video_device_ok = 1;
    UINT n = vd->GetVideoDecoderProfileCount();
    for (UINT i = 0; i < n; ++i) {
        GUID g;
        if (FAILED(vd->GetVideoDecoderProfile(i, &g))) continue;
        BOOL ok = FALSE;
        if (IsEqualGUID(g, D3D11_DECODER_PROFILE_HEVC_VLD_MAIN) &&
            SUCCEEDED(vd->CheckVideoDecoderFormat(&g, DXGI_FORMAT_NV12, &ok)) && ok) info->dec_hevc_main = 1;
        if (IsEqualGUID(g, D3D11_DECODER_PROFILE_HEVC_VLD_MAIN10) &&
            SUCCEEDED(vd->CheckVideoDecoderFormat(&g, DXGI_FORMAT_P010, &ok)) && ok) {
            info->dec_hevc_main10 = 1;
            D3D11_VIDEO_DECODER_DESC dd = { g, 3840, 2160, DXGI_FORMAT_P010 };
            UINT cfg = 0;
            if (SUCCEEDED(vd->GetVideoDecoderConfigCount(&dd, &cfg)) && cfg > 0) info->dec_hevc_main10_4k = 1;
        }
        if (IsEqualGUID(g, D3D11_DECODER_PROFILE_H264_VLD_NOFGT) &&
            SUCCEEDED(vd->CheckVideoDecoderFormat(&g, DXGI_FORMAT_NV12, &ok)) && ok) info->dec_h264 = 1;
    }
    D3D11_VIDEO_PROCESSOR_CONTENT_DESC cd = {};
    cd.InputFrameFormat = D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
    cd.InputWidth = 3840; cd.InputHeight = 2160; cd.OutputWidth = 3840; cd.OutputHeight = 2160;
    cd.InputFrameRate = { 30000, 1001 }; cd.OutputFrameRate = { 30000, 1001 };
    cd.Usage = D3D11_VIDEO_USAGE_OPTIMAL_SPEED;
    ID3D11VideoProcessorEnumerator* en = nullptr;
    if (SUCCEEDED(vd->CreateVideoProcessorEnumerator(&cd, &en))) {
        info->vp_ok = 1;
        UINT f = 0;
        if (SUCCEEDED(en->CheckVideoProcessorFormat(DXGI_FORMAT_P010, &f))) {
            info->vp_p010_in = (f & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_INPUT) ? 1 : 0;
            info->vp_p010_out = (f & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_OUTPUT) ? 1 : 0;
        }
        if (SUCCEEDED(en->CheckVideoProcessorFormat(DXGI_FORMAT_NV12, &f))) {
            info->vp_nv12_in = (f & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_INPUT) ? 1 : 0;
            info->vp_nv12_out = (f & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_OUTPUT) ? 1 : 0;
        }
        if (SUCCEEDED(en->CheckVideoProcessorFormat(DXGI_FORMAT_B8G8R8A8_UNORM, &f)))
            info->vp_bgra_in = (f & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_INPUT) ? 1 : 0;
        en->Release();
    }
    vd->Release();
}

// ---------------------------------------------------------------------------
// libav ABI verification.  The headers in third_party/ffmpeg-headers are newer
// minors of the same majors as the shipped 9.0.1 runtime; FFmpeg only appends
// public fields within a major.  This proves it for every field this DLL uses:
// majors are compared, option-backed AVCodecContext offsets are read back from
// the runtime's AVOption table, and the remaining structs are exercised.
// ---------------------------------------------------------------------------

static int g_abi_state;  // 0 = not checked, 1 = ok, <0 = failed
static char g_abi_report[1024];

static int abi_offset(const char* opt, size_t expected, char* msg, size_t n) {
    const AVClass* cls = avcodec_get_class();
    const AVOption* o = av_opt_find((void*)&cls, opt, nullptr, 0, AV_OPT_SEARCH_FAKE_OBJ);
    if (!o) { snprintf(msg, n, "option %s missing", opt); return -1; }
    if ((size_t)o->offset != expected) {
        snprintf(msg, n, "AVCodecContext.%s offset runtime=%d header=%zu", opt, o->offset, expected);
        return -1;
    }
    return 0;
}

static int verify_libav_abi(void) {
    if (g_abi_state) return g_abi_state;
    char m[256] = "";
    int ok = 1;
    unsigned cv = avcodec_version(), fv = avformat_version(), uv = avutil_version();
    if ((cv >> 16) != LIBAVCODEC_VERSION_MAJOR || (fv >> 16) != LIBAVFORMAT_VERSION_MAJOR ||
        (uv >> 16) != LIBAVUTIL_VERSION_MAJOR) {
        snprintf(m, sizeof(m), "major mismatch runtime %u/%u/%u headers %d/%d/%d", cv >> 16, fv >> 16, uv >> 16,
                 LIBAVCODEC_VERSION_MAJOR, LIBAVFORMAT_VERSION_MAJOR, LIBAVUTIL_VERSION_MAJOR);
        ok = 0;
    }
    struct { const char* opt; size_t off; } fields[] = {
        { "b", offsetof(AVCodecContext, bit_rate) },
        { "maxrate", offsetof(AVCodecContext, rc_max_rate) },
        { "bufsize", offsetof(AVCodecContext, rc_buffer_size) },
        { "g", offsetof(AVCodecContext, gop_size) },
        { "bf", offsetof(AVCodecContext, max_b_frames) },
        { "profile", offsetof(AVCodecContext, profile) },
        { "color_range", offsetof(AVCodecContext, color_range) },
        { "color_primaries", offsetof(AVCodecContext, color_primaries) },
        { "color_trc", offsetof(AVCodecContext, color_trc) },
        { "colorspace", offsetof(AVCodecContext, colorspace) },
        { "threads", offsetof(AVCodecContext, thread_count) },
        { "extra_hw_frames", offsetof(AVCodecContext, extra_hw_frames) },
        { "pixel_format", offsetof(AVCodecContext, pix_fmt) },
        { "video_size", offsetof(AVCodecContext, width) },
    };
    for (size_t i = 0; ok && i < ARRAYSIZE(fields); ++i)
        if (abi_offset(fields[i].opt, fields[i].off, m, sizeof(m)) < 0) ok = 0;
    if (ok) {  // AVCodecContext -> AVCodecParameters: width/height/format round trip
        AVCodecContext* c = avcodec_alloc_context3(nullptr);
        AVCodecParameters* par = avcodec_parameters_alloc();
        c->codec_type = AVMEDIA_TYPE_VIDEO;  // video fields are copied only for video contexts
        av_opt_set(c, "video_size", "640x360", 0);
        av_opt_set(c, "pixel_format", "p010le", 0);
        avcodec_parameters_from_context(par, c);
        if (c->width != 640 || c->height != 360 || par->width != 640 || par->height != 360 ||
            par->format != AV_PIX_FMT_P010) {
            snprintf(m, sizeof(m), "AVCodecParameters round trip %dx%d fmt %d", par->width, par->height, par->format);
            ok = 0;
        }
        avcodec_parameters_free(&par);
        avcodec_free_context(&c);
    }
    if (ok) {  // AVFrame / AVPacket fields
        AVFrame* f = av_frame_alloc();
        f->format = AV_PIX_FMT_NV12; f->width = 64; f->height = 32;
        if (av_frame_get_buffer(f, 0) < 0 || !f->data[0] || !f->data[1] || f->linesize[0] < 64 ||
            av_frame_get_plane_buffer(f, 1) == nullptr) {
            snprintf(m, sizeof(m), "AVFrame layout check failed");
            ok = 0;
        }
        av_frame_free(&f);
        AVPacket* pk = av_packet_alloc();
        if (av_new_packet(pk, 100) < 0 || pk->size != 100 || !pk->data) {
            snprintf(m, sizeof(m), "AVPacket layout check failed");
            ok = 0;
        }
        av_packet_free(&pk);
    }
    const AVPixFmtDescriptor* d = av_pix_fmt_desc_get(AV_PIX_FMT_P010);
    if (ok && (!d || d->comp[0].depth != 10 || d->log2_chroma_w != 1)) {
        snprintf(m, sizeof(m), "AVPixFmtDescriptor layout check failed");
        ok = 0;
    }
    if (ok) {  // AVHWDeviceContext / AVHWFramesContext / AVD3D11VA* on a private device
        AVBufferRef* dev = nullptr;
        AVBufferRef* frames = nullptr;
        AVFrame* f = av_frame_alloc();
        if (av_hwdevice_ctx_create(&dev, AV_HWDEVICE_TYPE_D3D11VA, nullptr, nullptr, 0) >= 0) {
            AVHWDeviceContext* hd = (AVHWDeviceContext*)dev->data;
            AVD3D11VADeviceContext* d3d = (AVD3D11VADeviceContext*)hd->hwctx;
            frames = av_hwframe_ctx_alloc(dev);
            AVHWFramesContext* fc = (AVHWFramesContext*)frames->data;
            fc->format = AV_PIX_FMT_D3D11; fc->sw_format = AV_PIX_FMT_NV12; fc->width = 64; fc->height = 32;
            fc->initial_pool_size = 0;
            ((AVD3D11VAFramesContext*)fc->hwctx)->BindFlags = D3D11_BIND_RENDER_TARGET;
            D3D11_TEXTURE2D_DESC td = {};
            if (hd->type != AV_HWDEVICE_TYPE_D3D11VA || !d3d->device || !d3d->device_context ||
                av_hwframe_ctx_init(frames) < 0 || av_hwframe_get_buffer(frames, f, 0) < 0 ||
                f->format != AV_PIX_FMT_D3D11) {
                snprintf(m, sizeof(m), "AVHWDeviceContext/AVHWFramesContext layout check failed");
                ok = 0;
            } else {
                ((ID3D11Texture2D*)f->data[0])->GetDesc(&td);
                if (td.Width != 64 || td.Height != 32 || td.Format != DXGI_FORMAT_NV12 ||
                    !(td.BindFlags & D3D11_BIND_RENDER_TARGET)) {
                    snprintf(m, sizeof(m), "D3D11 frame %ux%u fmt %d bind %u", td.Width, td.Height, (int)td.Format,
                             td.BindFlags);
                    ok = 0;
                }
            }
        } else {
            snprintf(m, sizeof(m), "D3D11VA check device unavailable (struct check skipped)");
        }
        av_frame_free(&f);
        av_buffer_unref(&frames);
        av_buffer_unref(&dev);
    }
    snprintf(g_abi_report, sizeof(g_abi_report),
             "%s runtime avcodec %u.%u.%u avformat %u.%u.%u avutil %u.%u.%u (%s) headers %d.%d/%d.%d/%d.%d %s",
             ok ? "ABI_OK" : "ABI_FAIL", cv >> 16, (cv >> 8) & 255, cv & 255, fv >> 16, (fv >> 8) & 255, fv & 255,
             uv >> 16, (uv >> 8) & 255, uv & 255, av_version_info(), LIBAVCODEC_VERSION_MAJOR,
             LIBAVCODEC_VERSION_MINOR, LIBAVFORMAT_VERSION_MAJOR, LIBAVFORMAT_VERSION_MINOR,
             LIBAVUTIL_VERSION_MAJOR, LIBAVUTIL_VERSION_MINOR, m);
    g_abi_state = ok ? 1 : -1;
    return g_abi_state;
}

SC_H_GENERIC_EXPORT int sc_h_generic_verify_libav_abi(char* report, int size) {
    int r = verify_libav_abi();
    if (report && size > 0) snprintf(report, (size_t)size, "%s", g_abi_report);
    return r == 1 ? SC_H_GENERIC_OK : SC_H_GENERIC_ERR_ABI;
}

SC_H_GENERIC_EXPORT int sc_h_generic_get_abi_version(void) { return SC_H_GENERIC_ABI_VERSION; }

// P10.53E: which output colour signals this build honours (SC_H_GENERIC_COLOR_CAP_*).
// Absent in older DLLs, which only know the legacy main10 => HLG coupling.
SC_H_GENERIC_EXPORT int sc_h_generic_get_color_caps(void) {
    return (int)(SC_H_GENERIC_COLOR_CAP_SDR8_BT709 | SC_H_GENERIC_COLOR_CAP_HLG10_BT2020 | SC_H_GENERIC_COLOR_CAP_SDR10_BT709 |
                 SC_H_GENERIC_COLOR_CAP_SIGNAL_FIELD);
}

SC_H_GENERIC_EXPORT const char* sc_h_generic_get_last_error(void) { return g_last_error; }

SC_H_GENERIC_EXPORT const char* sc_h_generic_get_libav_version(void) { return av_version_info(); }

SC_H_GENERIC_EXPORT int sc_h_generic_enumerate_adapters(ScHGenericAdapterInfo* out, int max_count) {
    if (!out || max_count <= 0 || out[0].struct_size < (int)sizeof(ScHGenericAdapterInfo)) return SC_H_GENERIC_ERR_ABI;
    IDXGIFactory1* factory = nullptr;
    if (FAILED(CreateDXGIFactory1(__uuidof(IDXGIFactory1), (void**)&factory))) return SC_H_GENERIC_ERR_ADAPTER;
    int count = 0;
    IDXGIAdapter1* adapter = nullptr;
    for (UINT i = 0; count < max_count && factory->EnumAdapters1(i, &adapter) != DXGI_ERROR_NOT_FOUND; ++i) {
        ScHGenericAdapterInfo* info = &out[count];
        memset(info, 0, sizeof(*info));
        info->struct_size = sizeof(ScHGenericAdapterInfo);
        info->index = (int)i;
        DXGI_ADAPTER_DESC1 d;
        adapter->GetDesc1(&d);
        utf8_from_wide(d.Description, info->name, sizeof(info->name));
        info->vendor_id = d.VendorId; info->device_id = d.DeviceId;
        info->subsys_id = d.SubSysId; info->revision = d.Revision;
        info->luid_low = d.AdapterLuid.LowPart; info->luid_high = d.AdapterLuid.HighPart;
        info->dedicated_video_memory = d.DedicatedVideoMemory;
        info->dedicated_system_memory = d.DedicatedSystemMemory;
        info->shared_system_memory = d.SharedSystemMemory;
        info->is_software = (d.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) ? 1 : 0;
        LARGE_INTEGER umd = {};
        if (SUCCEEDED(adapter->CheckInterfaceSupport(__uuidof(IDXGIDevice), &umd)))
            info->driver_version = (uint64_t)umd.QuadPart;

        ID3D11Device* dev = nullptr;
        ID3D11DeviceContext* ctx = nullptr;
        D3D_FEATURE_LEVEL fl = (D3D_FEATURE_LEVEL)0;
        HRESULT hr = create_device(adapter, true, &dev, &ctx, &fl);
        if (FAILED(hr)) hr = create_device(adapter, false, &dev, &ctx, &fl);
        if (SUCCEEDED(hr)) {
            info->d3d11_ok = 1;
            info->feature_level = (int)fl;
            UINT s = 0;
            if (SUCCEEDED(dev->CheckFormatSupport(DXGI_FORMAT_B8G8R8A8_UNORM, &s))) info->fmt_bgra8 = s;
            if (SUCCEEDED(dev->CheckFormatSupport(DXGI_FORMAT_R8G8B8A8_UNORM, &s))) info->fmt_rgba8 = s;
            if (SUCCEEDED(dev->CheckFormatSupport(DXGI_FORMAT_NV12, &s))) info->fmt_nv12 = s;
            if (SUCCEEDED(dev->CheckFormatSupport(DXGI_FORMAT_P010, &s))) info->fmt_p010 = s;
            info->nv12_planar_views = test_planar_views(dev, DXGI_FORMAT_NV12);
            info->p010_planar_views = test_planar_views(dev, DXGI_FORMAT_P010);
            probe_video(dev, info);
            probe_d2d_capabilities(dev, info);
            ctx->ClearState();
            ctx->Flush();
            ctx->Release();
            dev->Release();
        }
        adapter->Release();
        ++count;
    }
    factory->Release();
    return count;
}

// ---------------------------------------------------------------------------
// Compositor shaders
// ---------------------------------------------------------------------------

static const char* kShaderSrc = R"HLSL(
cbuffer Params : register(b0) {
    float4 k;       // Kr, Kg, Kb, maxv (1023 / 255)
    float4 rng;     // y_off, y_scale, c_off, c_scale (code units)
    float4 store;   // unorm_max (65535 / 255), shift (64 / 1), hud_scaled, 0
    float4 sizes;   // out_w, out_h, hud_w, hud_h
    float4 base;    // base_w, base_h, base_scaled, lanczos
    float4 pre;     // pre_w, pre_h, pre_uv_w, pre_uv_h
};
// SC_H_GENERIC_BASE_ARRAY (P2.B O1, SC_H_GENERIC_DECODE_SRV=1): the base planes are
// one-slice views of a texture array - the D3D11VA decoder surface itself, or
// the one-slice base texture of the copy fallback.  Same texels either way.
#ifndef SC_H_GENERIC_BASE_ARRAY
#define SC_H_GENERIC_BASE_ARRAY 0
#endif
#if SC_H_GENERIC_BASE_ARRAY
Texture2DArray<float>  BaseY  : register(t0);
Texture2DArray<float2> BaseUV : register(t1);
#define BASEY_LOAD(q) BaseY.Load(int4((q), 0, 0))
#define BASEUV_LOAD(q) BaseUV.Load(int4((q), 0, 0))
#define BASEY_SAMPLE(uv) BaseY.SampleLevel(Lin, float3((uv), 0), 0)
#define BASEUV_SAMPLE(uv) BaseUV.SampleLevel(Lin, float3((uv), 0), 0)
#else
Texture2D<float>  BaseY  : register(t0);
Texture2D<float2> BaseUV : register(t1);
#define BASEY_LOAD(q) BaseY.Load(int3((q), 0))
#define BASEUV_LOAD(q) BaseUV.Load(int3((q), 0))
#define BASEY_SAMPLE(uv) BaseY.SampleLevel(Lin, (uv), 0)
#define BASEUV_SAMPLE(uv) BaseUV.SampleLevel(Lin, (uv), 0)
#endif
Texture2D<float4> Hud    : register(t2);
Texture2D<float>  TmpY   : register(t3);   // horizontally filtered luma codes (lanczos path)
Texture2D<float2> TmpUV  : register(t4);   // horizontally filtered chroma codes
SamplerState Lin : register(s0);

// Lanczos-3, the CPU reference path's scaler (FFmpeg scale flags=lanczos).
// Uses sin(3t) = sin(t)*(3 - 4*sin^2(t)) with t = pi*x/3 for one sin() per tap.
float lanczos3(float x) {
    x = abs(x);
    if (x < 1e-5) return 1.0;
    if (x >= 3.0) return 0.0;
    float t = 1.04719755 * x;
    float s = sin(t);
    float s2 = s * s;
    return (s2 * (3.0 - 4.0 * s2)) / (3.0 * t * t);
}

struct VSOut { float4 pos : SV_Position; float2 uv : TEXCOORD0; };
VSOut VS(uint id : SV_VertexID) {
    VSOut o;
    float2 uv = float2((id << 1) & 2, id & 2);
    o.uv = uv;
    o.pos = float4(uv * float2(2, -2) + float2(-1, 1), 0, 1);
    return o;
}

float to_code(float s) { return floor(round(s * store.x) / store.y); }
float from_code(float c) { return c * store.y / store.x; }

// HUD texel at output pixel p (integer), as 0..255 bytes.
float4 hud_at(int2 p) {
    int2 c = clamp(p, int2(0, 0), int2(sizes.x, sizes.y) - 1);
    float4 v;
    if (store.z > 0.5) {
        float2 uv = (float2(c) + 0.5) / sizes.xy;
        v = Hud.SampleLevel(Lin, uv, 0);
    } else {
        v = Hud.Load(int3(c, 0));
    }
#if SC_H_GENERIC_HUD_PREMUL
    if (v.a > (0.5 / 255.0)) v.rgb = saturate(v.rgb / v.a);
    else v.rgb = float3(0.0, 0.0, 0.0);
#endif
    return round(v * 255.0);
}

float alpha_code(float a8) {
    // 8 -> 10 bit by bit replication, as swscale expands the HUD alpha.
    return k.w > 300.0 ? a8 * 4.0 + floor(a8 / 64.0) : a8;
}

// Separable resampling: source position of destination index d along an axis.
float src_pos(int d, float src_len, float dst_len) { return (d + 0.5) * src_len / dst_len - 0.5; }

// SC_H_GENERIC_LANCZOS is a compile-time permutation: the unscaled path must not carry
// the lanczos loops (register pressure measurably slowed 4K, P1.D bisect).
#ifndef SC_H_GENERIC_LANCZOS
#define SC_H_GENERIC_LANCZOS 0
#endif
// SC_H_GENERIC_BOX_PREFILTER: 2x hardware box prefilter stage before Lanczos-3.
#ifndef SC_H_GENERIC_BOX_PREFILTER
#define SC_H_GENERIC_BOX_PREFILTER 0
#endif
// SC_H_GENERIC_NO_HUD: diagnostic permutation (SC_H_GENERIC_HUD_MODE=none) - the video
// conversion passes without any HUD sampling or blending.
#ifndef SC_H_GENERIC_NO_HUD
#define SC_H_GENERIC_NO_HUD 0
#endif
#ifndef SC_H_GENERIC_HUD_PREMUL
#define SC_H_GENERIC_HUD_PREMUL 0
#endif

float base_y(int2 p, float2 uv) {
#if SC_H_GENERIC_LANCZOS
    {  // vertical lanczos over the horizontal pass
#if SC_H_GENERIC_BOX_PREFILTER
        float src_len = base.y * 0.5;
        int max_y = (int)pre.y - 1;
#else
        float src_len = base.y;
        int max_y = (int)base.y - 1;
#endif
        float scale = max(1.0, src_len / sizes.y);
        float sy = src_pos(p.y, src_len, sizes.y);
        int r = (int)ceil(3.0 * scale);
        float acc = 0.0, wsum = 0.0;
        for (int i = (int)floor(sy) - r + 1; i <= (int)floor(sy) + r; ++i) {
            float w = lanczos3((i - sy) / scale);
            acc += w * TmpY.Load(int3(p.x, clamp(i, 0, max_y), 0));
            wsum += w;
        }
        return clamp(round(acc / wsum), 0.0, k.w);
    }
#else
    if (base.z > 0.5) return to_code(BASEY_SAMPLE(uv));
    return to_code(BASEY_LOAD(p));
#endif
}

float2 base_uv(int2 p, float2 uv) {
#if SC_H_GENERIC_LANCZOS
    {
#if SC_H_GENERIC_BOX_PREFILTER
        float src_len = floor(base.y * 0.5) * 0.5;
        int max_y = (int)pre.w - 1;
#else
        float src_len = base.y * 0.5;
        int max_y = (int)(base.y * 0.5) - 1;
#endif
        float scale = max(1.0, src_len / (sizes.y * 0.5));
        float sy = src_pos(p.y, src_len, sizes.y * 0.5);
        int r = (int)ceil(3.0 * scale);
        float2 acc = 0.0;
        float wsum = 0.0;
        for (int i = (int)floor(sy) - r + 1; i <= (int)floor(sy) + r; ++i) {
            float w = lanczos3((i - sy) / scale);
            acc += w * TmpUV.Load(int3(p.x, clamp(i, 0, max_y), 0));
            wsum += w;
        }
        return clamp(round(acc / wsum), 0.0, k.w);
    }
#else
    if (base.z > 0.5) {
        float2 s = BASEUV_SAMPLE(uv);
        return float2(to_code(s.x), to_code(s.y));
    }
    float2 s = BASEUV_LOAD(p);
    return float2(to_code(s.x), to_code(s.y));
#endif
}

// Horizontal lanczos passes (scaled outputs): output = float codes.
// When SC_H_GENERIC_BOX_PREFILTER=1, each tap uses hardware bilinear sampling
// at the exact 2x2 block midpoint (2*jj + 1, 2*p.y + 1) in BaseY/BaseUV,
// eliminating intermediate prefilter render targets while preserving float code precision.
float PS_HY(VSOut i) : SV_Target {
    int2 p = int2(i.pos.xy);
#if SC_H_GENERIC_BOX_PREFILTER
    float src_len = base.x * 0.5;
    int max_x = (int)pre.x - 1;
    float scale = max(1.0, src_len / sizes.x);
    float sx = src_pos(p.x, src_len, sizes.x);
    int r = (int)ceil(3.0 * scale);
    float acc = 0.0, wsum = 0.0;
    float v = (2.0 * p.y + 1.0) / base.y;
    float cscale = store.x / store.y;
    for (int j = (int)floor(sx) - r + 1; j <= (int)floor(sx) + r; ++j) {
        float w = lanczos3((j - sx) / scale);
        int jj = clamp(j, 0, max_x);
        float u = (2.0 * jj + 1.0) / base.x;
        acc += w * (BASEY_SAMPLE(float2(u, v)) * cscale);
        wsum += w;
    }
    return acc / wsum;
#else
    float scale = max(1.0, base.x / sizes.x);
    float sx = src_pos(p.x, base.x, sizes.x);
    int r = (int)ceil(3.0 * scale);
    float acc = 0.0, wsum = 0.0;
    for (int j = (int)floor(sx) - r + 1; j <= (int)floor(sx) + r; ++j) {
        float w = lanczos3((j - sx) / scale);
        acc += w * to_code(BASEY_LOAD(int2(clamp(j, 0, (int)base.x - 1), p.y)));
        wsum += w;
    }
    return acc / wsum;
#endif
}

float2 PS_HUV(VSOut i) : SV_Target {
    int2 p = int2(i.pos.xy);
#if SC_H_GENERIC_BOX_PREFILTER
    float2 uv_src = floor(base.xy * 0.5);
    float src_len = uv_src.x * 0.5;
    int max_x = (int)pre.z - 1;
    float scale = max(1.0, src_len / (sizes.x * 0.5));
    float sx = src_pos(p.x, src_len, sizes.x * 0.5);
    int r = (int)ceil(3.0 * scale);
    float2 acc = 0.0;
    float wsum = 0.0;
    float v = (2.0 * p.y + 1.0) / uv_src.y;
    float cscale = store.x / store.y;
    for (int j = (int)floor(sx) - r + 1; j <= (int)floor(sx) + r; ++j) {
        float w = lanczos3((j - sx) / scale);
        int jj = clamp(j, 0, max_x);
        float u = (2.0 * jj + 1.0) / uv_src.x;
        acc += w * (BASEUV_SAMPLE(float2(u, v)) * cscale);
        wsum += w;
    }
    return acc / wsum;
#else
    float scale = max(1.0, base.x / sizes.x);
    float sx = src_pos(p.x, base.x * 0.5, sizes.x * 0.5);
    int r = (int)ceil(3.0 * scale);
    float2 acc = 0.0;
    float wsum = 0.0;
    for (int j = (int)floor(sx) - r + 1; j <= (int)floor(sx) + r; ++j) {
        float w = lanczos3((j - sx) / scale);
        float2 s = BASEUV_LOAD(int2(clamp(j, 0, (int)(base.x * 0.5) - 1), p.y));
        acc += w * float2(to_code(s.x), to_code(s.y));
        wsum += w;
    }
    return acc / wsum;
#endif
}

float PS_Y(VSOut i) : SV_Target {
    int2 p = int2(i.pos.xy);
    float yb = base_y(p, i.uv);
#if SC_H_GENERIC_NO_HUD
    return from_code(yb);
#else
    float4 h = hud_at(p);
    float a = alpha_code(h.a);
    if (a <= 0.0) return from_code(yb);
    float3 rgb = h.rgb / 255.0;
    float yh = round(rng.x + rng.y * dot(k.xyz, rgb));
    float y = floor((yh * a + yb * (k.w - a)) / k.w);
    return from_code(y);
#endif
}

// Vertical 4:2:0 chroma filter of the CPU reference, least-squares fit
// (P1.C, 512x256 random image): normalised to sum 1; scale is rng.w.
static const float taps[8] = { -0.0141703, -0.0419944, 0.1201205, 0.4360334,
                               0.4360334, 0.1201205, -0.0419944, -0.0141703 };

float2 PS_UV(VSOut i) : SV_Target {
    int2 c = int2(i.pos.xy);
    float2 b = base_uv(c, i.uv);
#if SC_H_GENERIC_NO_HUD
    return float2(from_code(b.x), from_code(b.y));
#else
    int2 p0 = c * 2;
    float a = floor((alpha_code(hud_at(p0).a) + alpha_code(hud_at(p0 + int2(1, 0)).a) +
                     alpha_code(hud_at(p0 + int2(0, 1)).a) + alpha_code(hud_at(p0 + int2(1, 1)).a)) / 4.0);
    if (a <= 0.0) return float2(from_code(b.x), from_code(b.y));
    float2 acc = float2(0, 0);
    [unroll] for (int t = 0; t < 8; ++t) {
        int y = p0.y - 3 + t;
        float3 c0 = hud_at(int2(p0.x, y)).rgb / 255.0;
        float3 c1 = hud_at(int2(p0.x + 1, y)).rgb / 255.0;
        float y0 = dot(k.xyz, c0), y1 = dot(k.xyz, c1);
        float2 cbcr = 0.5 * float2((c0.b - y0) + (c1.b - y1), (c0.r - y0) + (c1.r - y1));
        acc += taps[t] * cbcr;
    }
    acc.x /= 2.0 * (1.0 - k.z);
    acc.y /= 2.0 * (1.0 - k.x);
    float2 ch = clamp(round(rng.z + rng.w * acc), 0.0, k.w);
    float2 o = floor((ch * a + b * (k.w - a)) / k.w);
    return float2(from_code(o.x), from_code(o.y));
#endif
}
)HLSL";

typedef HRESULT(WINAPI* PFN_D3DCompile)(LPCVOID, SIZE_T, LPCSTR, const D3D_SHADER_MACRO*, ID3DInclude*, LPCSTR,
                                        LPCSTR, UINT, UINT, ID3DBlob**, ID3DBlob**);

static bool g_base_array;  // SC_H_GENERIC_BASE_ARRAY for the pipeline being opened (O1)

static HRESULT compile(const char* entry, const char* target, ID3DBlob** blob, bool lanczos = false,
                       bool no_hud = false, bool premul_hud = false, bool box_prefilter = false) {
    static PFN_D3DCompile fn = nullptr;
    if (!fn) {
        HMODULE m = LoadLibraryW(L"d3dcompiler_47.dll");
        if (!m) return E_FAIL;
        fn = (PFN_D3DCompile)GetProcAddress(m, "D3DCompile");
        if (!fn) return E_FAIL;
    }
    ID3DBlob* err = nullptr;
    const D3D_SHADER_MACRO defines[] = {
        { "SC_H_GENERIC_LANCZOS", lanczos ? "1" : "0" },
        { "SC_H_GENERIC_NO_HUD", no_hud ? "1" : "0" },
        { "SC_H_GENERIC_BASE_ARRAY", g_base_array ? "1" : "0" },
        { "SC_H_GENERIC_HUD_PREMUL", premul_hud ? "1" : "0" },
        { "SC_H_GENERIC_BOX_PREFILTER", box_prefilter ? "1" : "0" },
        { nullptr, nullptr },
    };
    HRESULT hr = fn(kShaderSrc, strlen(kShaderSrc), "sc_h_generic_compositor", defines, nullptr, entry, target,
                    D3DCOMPILE_OPTIMIZATION_LEVEL3, 0, blob, &err);
    if (FAILED(hr) && err) sc_h_generic_log("shader %s: %s", entry, (const char*)err->GetBufferPointer());
    SAFE_RELEASE(err);
    return hr;
}

struct ShaderParams {
    float k[4], rng[4], store[4], sizes[4], base[4], pre[4];
};

// ---------------------------------------------------------------------------
// Pipeline state
// ---------------------------------------------------------------------------

struct RtvCacheEntry {
    ID3D11Texture2D* tex;
    int index;
    ID3D11RenderTargetView* rtv[2];
};

// P2.B diagnostics.  Per-frame CPU stage times (SC_H_GENERIC_FRAME_CSV) and
// D3D11 timestamp queries (SC_H_GENERIC_GPU_TIMING=1).  The queries are read
// back with D3D11_ASYNC_GETDATA_DONOTFLUSH, never waited on during the export:
// a slot whose result is not ready when it is reused is dropped, not awaited.
struct FrameTiming {
    double t_start;                     // step start, ms since pipeline open
    double decode, base, hud, comp;     // CPU: decode_next, base copy submit, HUD UpdateSubresource, draw submit
    double amf_wait, flush, create, submit, collect, step;
    int inflight;                       // AMF frames in flight after SubmitInput
    int hud_bytes;
    double gpu_t0;                      // GPU: frame start, ms (same clock for all frames of one run)
    double gpu_base, gpu_hud, gpu_lanczos, gpu_comp, gpu_total;
    int gpu_valid;
};
#define GT_SLOTS 16
#define GT_MARKS 5  // 0 start, 1 base copied, 2 HUD uploaded, 3 lanczos H passes, 4 composite done
struct GpuTimer {
    ID3D11Query* disjoint[GT_SLOTS];
    ID3D11Query* ts[GT_SLOTS][GT_MARKS];
    int frame[GT_SLOTS];                // frame whose queries the slot holds, -1 = free
    int cur;                            // slot of the frame being recorded, -1 = none
    int64_t measured, dropped, disjoint_frames;
    uint64_t t0_ref;                    // first timestamp (tick origin)
    uint64_t freq_ref;
};

struct Pipeline {
    bool open;
    volatile LONG cancelled;
    ScHGenericPipelineConfig cfg;
    char encoder_name[32];
    HANDLE out_handle;
    bool own_out_handle;

    IDXGIAdapter1* adapter;
    ID3D11Device* dev;
    ID3D11DeviceContext* ctx;
    D3D_FEATURE_LEVEL fl;
    DXGI_FORMAT frame_fmt, plane_fmt[2];

    AVBufferRef* hw_device;     // D3D11VA on dev
    AVBufferRef* qsv_device;    // derived, hevc_qsv only
    AVBufferRef* enc_frames;    // D3D11 frames the compositor renders into
    AVBufferRef* enc_qsv_frames;
    bool enc_hw_input;          // false: download to system memory (hevc_mf fallback)

    AVFormatContext* fmt;
    int vstream;
    AVCodecContext* dec;
    AVCodecContext* enc;
    AVPacket* pkt;
    AVPacket* out_pkt;
    AVFrame* dec_frame;
    AVFrame* sw_frame;
    bool hw_decode;
    bool demux_eof, decoder_flushed;
    int src_w, src_h;
    int64_t next_pts;
    ScHGenericSourceSegment* segments;
    int segment_index;
    int64_t segment_frame;
    int64_t seek_target_pts;
    bool seek_pending;

    ID3D11Texture2D* base_tex;
    ID3D11Texture2D* base_staging;
    ID3D11ShaderResourceView* base_srv[2];
    ID3D11Texture2D* hud_tex;
    ID3D11ShaderResourceView* hud_srv;
    ID3D11VertexShader* vs;
    ID3D11PixelShader* ps_y;
    ID3D11PixelShader* ps_uv;
    ID3D11Buffer* cb;
    ID3D11SamplerState* sampler;
    bool lanczos;                       // scaled output: 2-pass lanczos-3 base scaler
    bool box_lanczos;                   // 2x box prefilter + 2-pass lanczos-3
    int pre_w, pre_h, pre_uv_w, pre_uv_h;
    ID3D11Texture2D* tmp_tex[2];
    ID3D11RenderTargetView* tmp_rtv[2];
    ID3D11ShaderResourceView* tmp_srv[2];
    ID3D11PixelShader* ps_hy;
    ID3D11PixelShader* ps_huv;
    RtvCacheEntry rtv_cache[32];
    int rtv_count;
    ID3D11Texture2D* enc_staging;   // sw-encoder download path

    IDXGIAdapter3* adapter3;
    int sps_depth_chroma;

    // Native AMF encoder (encoder name "amf_native"); raw interface pointers
    // because the struct is memset, released in amf_close().
    bool amf;
    HMODULE amf_lib;
    amf::AMFFactory* amf_factory;   // owned by the runtime, not released
    amf::AMFContext* amf_ctx;
    amf::AMFComponent* amf_enc;
    bool amf_query_timeout;
    ID3D11Texture2D* amf_tex[AMF_RING];
    int64_t amf_submitted, amf_received;
    double amf_flush_ms, amf_create_ms, amf_submit_ms;  // split of sum_encode_send_ms

    ScHGenericPipelineStats st;
    double t_open0;

    bool hud_none;                      // SC_H_GENERIC_HUD_MODE=none
    bool gpu_hud;                       // SC_H_GENERIC_GPU_HUD=1 (prototype Direct2D HUD)
    struct ScHGenericGpuHud* gpu_hud_ctx;
    // SC_H_GENERIC_DEBUG_DUMP_DIR + SC_H_GENERIC_DEBUG_DUMP_FRAMES="0,59,60" (diagnostic, off by default):
    // pre-encode readback of the HUD texture and of the composited encoder surface of those OUTPUT frames.
    char dbg_dump_dir[512];
    int dbg_dump_frames[64];
    int dbg_dump_n;
    FrameTiming* ft;                   // per-frame timings, NULL unless requested
    int ft_cap;
    FrameTiming* cur_ft;                // record of the step in progress
    GpuTimer* gt;

    // O1 (SC_H_GENERIC_DECODE_SRV=1): composite straight from the decoder
    // surface (texture array slice) instead of copying it into base_tex.
    bool dec_srv;                       // decoder frames were created with SHADER_RESOURCE
    ID3D11Texture2D* dec_srv_tex;       // decoder array the cached views belong to
    ID3D11ShaderResourceView* dec_srv_cache[64][2];
    ID3D11ShaderResourceView* cur_base_srv[2];
    int64_t dec_srv_frames, dec_copy_frames;
    // O2 (SC_H_GENERIC_HUD_TILE_DIFF=1): upload only 64x64 tiles whose bytes
    // differ from the previous frame (shadow copy of what the texture holds).
    bool tile_diff;
    uint8_t* hud_shadow;
    int64_t tiles_total, tiles_changed;

    // Display-only preview tap (sc_h_generic_preview_*): GPU downscale of the composited
    // encoder surface + asynchronous staging readback.  Never touches the encode.
    bool pv_ready;
    volatile LONG pv_enabled;
    int pv_w, pv_h, pv_every, pv_rot180, pv_fail;
    int pv_inflight;
    ID3D11Texture2D* pv_rt;
    ID3D11RenderTargetView* pv_rtv;
    ID3D11PixelShader* pv_ps;
    ID3D11Buffer* pv_cb;
    ID3D11Texture2D* pv_stage[PV_RING];
    ID3D11Query* pv_query[PV_RING];
    bool pv_busy[PV_RING];
    int pv_slot_frame[PV_RING];
    struct PvSrv { ID3D11Texture2D* tex; int index; ID3D11ShaderResourceView* srv[2]; } pv_srv[32];
    int pv_srv_count;
};

// P10.53E: bit depth (cfg.main10) and colour signalling are independent.  The
// effective signal of a pipeline; SC_H_GENERIC_COLOR_SIGNAL_LEGACY keeps the historical
// coupling (main10 => HLG BT.2020) for callers that predate the field.
static int effective_color_signal(const ScHGenericPipelineConfig* c) {
    if (c->color_signal == SC_H_GENERIC_COLOR_SIGNAL_LEGACY)
        return c->main10 ? SC_H_GENERIC_COLOR_SIGNAL_HLG_BT2020 : SC_H_GENERIC_COLOR_SIGNAL_SDR_BT709;
    return c->color_signal;
}
// BT.2020 primaries/matrix + ARIB STD-B67 (HLG) vs BT.709 primaries/matrix/transfer.
static bool out_is_hlg(const Pipeline* p) { return effective_color_signal(&p->cfg) == SC_H_GENERIC_COLOR_SIGNAL_HLG_BT2020; }
static const char* color_signal_name(int s) {
    return s == SC_H_GENERIC_COLOR_SIGNAL_HLG_BT2020 ? "HLG/BT.2020" : (s == SC_H_GENERIC_COLOR_SIGNAL_SDR_BT709 ? "SDR/BT.709" : "?");
}

static void amf_close(struct Pipeline* p);
static int amf_open(struct Pipeline* p, int w, int h, int main10, int full_range, int target_kbps, int max_kbps,
                    int buffer_kbits, int gop, int fps_num, int fps_den, const char* quality);
static ID3D11Texture2D* amf_next_surface(struct Pipeline* p, int* err);
static int amf_submit(struct Pipeline* p, ID3D11Texture2D* tex, int64_t pts);
static int amf_flush(struct Pipeline* p);

static Pipeline g_pipe;
// Serialises open/step/finish: a cancel from another thread must never free
// the pipeline while a step is still using it.
static SRWLOCK g_api_lock = SRWLOCK_INIT;

struct ApiLock {
    ApiLock() { AcquireSRWLockExclusive(&g_api_lock); }
    ~ApiLock() { ReleaseSRWLockExclusive(&g_api_lock); }
};

static void diag_close(Pipeline* p);

static void pv_release(Pipeline* p);

static void release_pipeline(Pipeline* p) {
    if (p->segments) {
        for (int i = 0; i < p->cfg.segment_count; ++i) free((void*)p->segments[i].input_path);
        free(p->segments);
        p->segments = nullptr;
    }
    diag_close(p);
    pv_release(p);
    for (int i = 0; i < 64; ++i) {
        SAFE_RELEASE(p->dec_srv_cache[i][0]);
        SAFE_RELEASE(p->dec_srv_cache[i][1]);
    }
    p->dec_srv_tex = nullptr;
    free(p->hud_shadow);
    p->hud_shadow = nullptr;
    for (int i = 0; i < p->rtv_count; ++i) {
        SAFE_RELEASE(p->rtv_cache[i].rtv[0]);
        SAFE_RELEASE(p->rtv_cache[i].rtv[1]);
    }
    p->rtv_count = 0;
    amf_close(p);
    SAFE_RELEASE(p->enc_staging);
    SAFE_RELEASE(p->base_srv[0]);
    SAFE_RELEASE(p->base_srv[1]);
    SAFE_RELEASE(p->base_tex);
    SAFE_RELEASE(p->base_staging);
#ifdef SC_H_GENERIC_ENABLE_GPU_HUD
    sc_h_generic_gpu_hud_destroy(&p->gpu_hud_ctx);
#endif
    SAFE_RELEASE(p->hud_srv);
    SAFE_RELEASE(p->hud_tex);
    SAFE_RELEASE(p->vs);
    SAFE_RELEASE(p->ps_y);
    SAFE_RELEASE(p->ps_uv);
    SAFE_RELEASE(p->cb);
    SAFE_RELEASE(p->sampler);
    for (int i = 0; i < 2; ++i) {
        SAFE_RELEASE(p->tmp_srv[i]);
        SAFE_RELEASE(p->tmp_rtv[i]);
        SAFE_RELEASE(p->tmp_tex[i]);
    }
    SAFE_RELEASE(p->ps_hy);
    SAFE_RELEASE(p->ps_huv);
    if (p->enc) avcodec_free_context(&p->enc);
    if (p->dec) avcodec_free_context(&p->dec);
    if (p->fmt) avformat_close_input(&p->fmt);
    av_packet_free(&p->pkt);
    av_packet_free(&p->out_pkt);
    av_frame_free(&p->dec_frame);
    av_frame_free(&p->sw_frame);
    av_buffer_unref(&p->enc_qsv_frames);
    av_buffer_unref(&p->enc_frames);
    av_buffer_unref(&p->qsv_device);
    av_buffer_unref(&p->hw_device);
    SAFE_RELEASE(p->adapter3);
    if (p->ctx) { p->ctx->ClearState(); p->ctx->Flush(); }
    SAFE_RELEASE(p->ctx);
    SAFE_RELEASE(p->dev);
    SAFE_RELEASE(p->adapter);
    if (p->own_out_handle && p->out_handle && p->out_handle != INVALID_HANDLE_VALUE) CloseHandle(p->out_handle);
    p->out_handle = nullptr;
    p->own_out_handle = false;
    p->open = false;
}

static void sample_vram(Pipeline* p) {
    if (!p->adapter3) return;
    DXGI_QUERY_VIDEO_MEMORY_INFO local = {}, nonlocal = {};
    p->adapter3->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &local);
    p->adapter3->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_NON_LOCAL, &nonlocal);
    uint64_t usage = local.CurrentUsage + nonlocal.CurrentUsage;
    p->st.vram_current_usage = usage;
    p->st.vram_budget = local.Budget;
    if (usage > p->st.vram_peak_usage) p->st.vram_peak_usage = usage;
}


// ---------------------------------------------------------------------------
// P2.B diagnostics: per-frame timings and GPU timestamps
// ---------------------------------------------------------------------------

static void diag_close(Pipeline* p) {
    if (p->gt) {
        for (int i = 0; i < GT_SLOTS; ++i) {
            SAFE_RELEASE(p->gt->disjoint[i]);
            for (int k = 0; k < GT_MARKS; ++k) SAFE_RELEASE(p->gt->ts[i][k]);
        }
        free(p->gt);
        p->gt = nullptr;
    }
    free(p->ft);
    p->ft = nullptr;
    p->ft_cap = 0;
    p->cur_ft = nullptr;
}

static bool env_is(const char* sc_name, const char* legacy_name, const char* value) {
    return sc_h_generic_env_is(sc_name, legacy_name, value);
}

static void diag_open(Pipeline* p) {
    bool gpu = env_is("SC_H_GENERIC_GPU_TIMING", "TELEM_GENERIC_GPU_TIMING", "1");
    auto csv_opt = sc_h_generic_env("SC_H_GENERIC_FRAME_CSV", "TELEM_GENERIC_FRAME_CSV");
    if (!gpu && !(csv_opt && !csv_opt->empty())) return;
    p->ft_cap = p->cfg.max_frames > 0 ? p->cfg.max_frames : 65536;
    p->ft = (FrameTiming*)calloc((size_t)p->ft_cap, sizeof(FrameTiming));
    if (!p->ft) { p->ft_cap = 0; return; }
    if (!gpu) return;
    GpuTimer* g = (GpuTimer*)calloc(1, sizeof(GpuTimer));
    if (!g) return;
    p->gt = g;
    g->cur = -1;
    bool ok = true;
    D3D11_QUERY_DESC qd = {};
    for (int i = 0; i < GT_SLOTS; ++i) {
        g->frame[i] = -1;
        qd.Query = D3D11_QUERY_TIMESTAMP_DISJOINT;
        ok = ok && SUCCEEDED(p->dev->CreateQuery(&qd, &g->disjoint[i]));
        qd.Query = D3D11_QUERY_TIMESTAMP;
        for (int k = 0; k < GT_MARKS; ++k) ok = ok && SUCCEEDED(p->dev->CreateQuery(&qd, &g->ts[i][k]));
    }
    if (!ok) {
        sc_h_generic_log("GPU timing: query creation failed - GPU stage times NOT MEASURED");
        for (int i = 0; i < GT_SLOTS; ++i) {
            SAFE_RELEASE(g->disjoint[i]);
            for (int k = 0; k < GT_MARKS; ++k) SAFE_RELEASE(g->ts[i][k]);
        }
        free(g);
        p->gt = nullptr;
        return;
    }
    sc_h_generic_log("GPU timing: D3D11 timestamp queries on (%d slots, DONOTFLUSH readback, no added sync)", GT_SLOTS);
}

// Reads one slot.  block=false never waits (and never flushes); block=true is
// used only after the encoder has been drained in sc_h_generic_pipeline_finish.
static bool gt_collect(Pipeline* p, int slot, bool block) {
    GpuTimer* g = p->gt;
    int f = g->frame[slot];
    if (f < 0) return true;
    UINT flags = block ? 0 : D3D11_ASYNC_GETDATA_DONOTFLUSH;
    D3D11_QUERY_DATA_TIMESTAMP_DISJOINT dj = {};
    UINT64 t[GT_MARKS] = {};
    for (int q = -1; q < GT_MARKS; ++q) {
        ID3D11Query* query = q < 0 ? g->disjoint[slot] : g->ts[slot][q];
        void* out = q < 0 ? (void*)&dj : (void*)&t[q];
        UINT size = q < 0 ? (UINT)sizeof(dj) : (UINT)sizeof(UINT64);
        for (int tries = 0;; ++tries) {
            HRESULT hr = p->ctx->GetData(query, out, size, flags);
            if (hr == S_OK) break;
            if (!block || FAILED(hr) || tries > 2000) return false;
            Sleep(1);
        }
    }
    g->frame[slot] = -1;
    if (dj.Disjoint || !dj.Frequency) { g->disjoint_frames++; return true; }
    if (!g->t0_ref) { g->t0_ref = t[0]; g->freq_ref = dj.Frequency; }
    if (f < p->ft_cap && p->ft) {
        FrameTiming* r = &p->ft[f];
        double k = 1000.0 / (double)dj.Frequency;
        r->gpu_t0 = (double)(int64_t)(t[0] - g->t0_ref) * k;
        r->gpu_base = (double)(int64_t)(t[1] - t[0]) * k;
        r->gpu_hud = (double)(int64_t)(t[2] - t[1]) * k;
        r->gpu_lanczos = (double)(int64_t)(t[3] - t[2]) * k;
        r->gpu_comp = (double)(int64_t)(t[4] - t[3]) * k;
        r->gpu_total = (double)(int64_t)(t[4] - t[0]) * k;
        r->gpu_valid = 1;
    }
    g->measured++;
    return true;
}

static void gt_begin(Pipeline* p, int frame) {
    GpuTimer* g = p->gt;
    if (!g) return;
    int slot = frame % GT_SLOTS;
    if (g->frame[slot] >= 0 && !gt_collect(p, slot, false)) {
        g->dropped++;  // result not ready after GT_SLOTS frames: dropped, never awaited
        g->frame[slot] = -1;
    }
    p->ctx->Begin(g->disjoint[slot]);
    p->ctx->End(g->ts[slot][0]);
    g->frame[slot] = frame;
    g->cur = slot;
}

static void gt_mark(Pipeline* p, int k) {
    GpuTimer* g = p->gt;
    if (g && g->cur >= 0) p->ctx->End(g->ts[g->cur][k]);
}

static void gt_end(Pipeline* p) {
    GpuTimer* g = p->gt;
    if (!g || g->cur < 0) return;
    p->ctx->End(g->disjoint[g->cur]);
    int done = g->cur;
    g->cur = -1;
    for (int i = 0; i < GT_SLOTS; ++i)
        if (i != done && g->frame[i] >= 0) gt_collect(p, i, false);
}

static int cmp_double(const void* a, const void* b) {
    double x = *(const double*)a, y = *(const double*)b;
    return x < y ? -1 : (x > y ? 1 : 0);
}

// p50 / p95 / max of one FrameTiming field over frames [skip, n).
static void pct3(const Pipeline* p, int n, int skip, size_t off, bool gpu_only, double out[3]) {
    out[0] = out[1] = out[2] = 0.0;
    double* v = (double*)malloc(sizeof(double) * (size_t)(n > 0 ? n : 1));
    if (!v) return;
    int m = 0;
    for (int i = skip; i < n; ++i) {
        if (gpu_only && !p->ft[i].gpu_valid) continue;
        v[m++] = *(const double*)((const char*)&p->ft[i] + off);
    }
    if (m) {
        qsort(v, (size_t)m, sizeof(double), cmp_double);
        out[0] = v[m / 2];
        out[1] = v[(int)((m - 1) * 0.95)];
        out[2] = v[m - 1];
    }
    free(v);
}

// After the encoder drain: remaining GPU results (blocking is safe here),
// a summary line and the optional per-frame CSV.
static void diag_finish(Pipeline* p) {
    if (p->gt) {
        for (int i = 0; i < GT_SLOTS; ++i)
            if (p->gt->frame[i] >= 0 && !gt_collect(p, i, true)) p->gt->dropped++;
        sc_h_generic_log("GPU timing: measured=%lld dropped=%lld disjoint=%lld", (long long)p->gt->measured,
               (long long)p->gt->dropped, (long long)p->gt->disjoint_frames);
    }
    if (!p->ft) return;
    int n = p->st.frames_encoded < p->ft_cap ? p->st.frames_encoded : p->ft_cap;
    int skip = n > 60 ? 30 : 0;  // warm-up excluded from the summary (the CSV has every frame)
    struct Field { const char* name; size_t off; bool gpu; };
    const Field f[] = {
        { "step", offsetof(FrameTiming, step), false }, { "decode", offsetof(FrameTiming, decode), false },
        { "base", offsetof(FrameTiming, base), false }, { "hud_upload", offsetof(FrameTiming, hud), false },
        { "composite", offsetof(FrameTiming, comp), false }, { "amf_wait", offsetof(FrameTiming, amf_wait), false },
        { "flush", offsetof(FrameTiming, flush), false }, { "create", offsetof(FrameTiming, create), false },
        { "submit", offsetof(FrameTiming, submit), false }, { "collect", offsetof(FrameTiming, collect), false },
        { "gpu_base", offsetof(FrameTiming, gpu_base), true }, { "gpu_hud", offsetof(FrameTiming, gpu_hud), true },
        { "gpu_lanczos", offsetof(FrameTiming, gpu_lanczos), true },
        { "gpu_comp", offsetof(FrameTiming, gpu_comp), true }, { "gpu_total", offsetof(FrameTiming, gpu_total), true },
    };
    char line[2048];
    int len = snprintf(line, sizeof(line), "frame timing p50/p95/max ms (frames %d..%d):", skip, n - 1);
    for (size_t i = 0; i < sizeof(f) / sizeof(f[0]); ++i) {
        if (f[i].gpu && !p->gt) continue;
        double r[3];
        pct3(p, n, skip, f[i].off, f[i].gpu, r);
        len += snprintf(line + len, sizeof(line) - (size_t)len, " %s=%.2f/%.2f/%.2f", f[i].name, r[0], r[1], r[2]);
        if (len >= (int)sizeof(line) - 64) break;
    }
    sc_h_generic_log("%s", line);
    auto path_opt = sc_h_generic_env("SC_H_GENERIC_FRAME_CSV", "TELEM_GENERIC_FRAME_CSV");
    if (!path_opt || path_opt->empty()) return;
    const char* path = path_opt->c_str();
    FILE* out = fopen(path, "w");
    if (!out) { sc_h_generic_log("cannot write %s", path); return; }
    fprintf(out, "frame,t_start_ms,step_ms,decode_ms,base_ms,hud_upload_ms,composite_ms,amf_wait_ms,flush_ms,"
                 "create_ms,submit_ms,collect_ms,inflight,hud_bytes,gpu_valid,gpu_t0_ms,gpu_base_ms,gpu_hud_ms,"
                 "gpu_lanczos_ms,gpu_comp_ms,gpu_total_ms\n");
    for (int i = 0; i < n; ++i) {
        const FrameTiming* r = &p->ft[i];
        fprintf(out, "%d,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%d,%d,%d,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f\n",
                i, r->t_start, r->step, r->decode, r->base, r->hud, r->comp, r->amf_wait, r->flush, r->create,
                r->submit, r->collect, r->inflight, r->hud_bytes, r->gpu_valid, r->gpu_t0, r->gpu_base, r->gpu_hud,
                r->gpu_lanczos, r->gpu_comp, r->gpu_total);
    }
    fclose(out);
}

// ---------------------------------------------------------------------------
// Device + hw context
// ---------------------------------------------------------------------------

static int open_device(Pipeline* p, int adapter_index, uint32_t luid_low, int32_t luid_high) {
    double t0 = qpc_ms();
    if (FAILED(get_adapter(adapter_index, luid_low, luid_high, &p->adapter)))
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ADAPTER, "adapter index=%d luid=%08x:%08x not found", adapter_index, luid_high, luid_low);
    DXGI_ADAPTER_DESC1 d;
    p->adapter->GetDesc1(&d);
    utf8_from_wide(d.Description, p->st.adapter_name, sizeof(p->st.adapter_name));
    p->st.vendor_id = d.VendorId; p->st.device_id = d.DeviceId;
    p->st.luid_low = d.AdapterLuid.LowPart; p->st.luid_high = d.AdapterLuid.HighPart;
    HRESULT hr = create_device(p->adapter, true, &p->dev, &p->ctx, &p->fl);
    if (FAILED(hr)) hr = create_device(p->adapter, false, &p->dev, &p->ctx, &p->fl);
    if (FAILED(hr)) return sc_h_generic_fail(SC_H_GENERIC_ERR_DEVICE, "D3D11CreateDevice failed hr=0x%08lx", (unsigned long)hr);
    p->st.feature_level = (int)p->fl;
    ID3D10Multithread* mt = nullptr;
    if (SUCCEEDED(p->ctx->QueryInterface(__uuidof(ID3D10Multithread), (void**)&mt))) {
        mt->SetMultithreadProtected(TRUE);
        mt->Release();
    }
    p->adapter->QueryInterface(__uuidof(IDXGIAdapter3), (void**)&p->adapter3);

    p->hw_device = av_hwdevice_ctx_alloc(AV_HWDEVICE_TYPE_D3D11VA);
    if (!p->hw_device) return sc_h_generic_fail(SC_H_GENERIC_ERR_HWDEVICE, "av_hwdevice_ctx_alloc(D3D11VA) failed");
    AVHWDeviceContext* hd = (AVHWDeviceContext*)p->hw_device->data;
    AVD3D11VADeviceContext* d3d = (AVD3D11VADeviceContext*)hd->hwctx;
    d3d->device = p->dev;
    p->dev->AddRef();
    int r = av_hwdevice_ctx_init(p->hw_device);
    if (r < 0) {
        // No D3D11 video device (WARP, very old GPUs): software decode and the
        // shader compositor still work; encoders needing D3D11 surfaces do not.
        sc_h_generic_log("D3D11VA device context unavailable (%d): software decode only, no D3D11 encoder input", r);
        av_buffer_unref(&p->hw_device);
    }
    p->st.t_device_ms = qpc_ms() - t0;
    sc_h_generic_log("adapter='%s' vendor=0x%04x device=0x%04x luid=%08x:%08x fl=0x%x",
           p->st.adapter_name, d.VendorId, d.DeviceId, (unsigned)d.AdapterLuid.HighPart,
           (unsigned)d.AdapterLuid.LowPart, (unsigned)p->fl);
    return SC_H_GENERIC_OK;
}

// hw-device lock shared with libavcodec (decoder/encoder use the same context).
static void hw_lock(Pipeline* p) {
    if (!p->hw_device) return;
    AVD3D11VADeviceContext* d3d = (AVD3D11VADeviceContext*)((AVHWDeviceContext*)p->hw_device->data)->hwctx;
    d3d->lock(d3d->lock_ctx);
}
static void hw_unlock(Pipeline* p) {
    if (!p->hw_device) return;
    AVD3D11VADeviceContext* d3d = (AVD3D11VADeviceContext*)((AVHWDeviceContext*)p->hw_device->data)->hwctx;
    d3d->unlock(d3d->lock_ctx);
}

// ---------------------------------------------------------------------------
// Encoder
// ---------------------------------------------------------------------------

static bool is_name(const char* a, const char* b) { return a && strcmp(a, b) == 0; }

static void set_opt(AVCodecContext* c, const char* key, const char* val) {
    int r = av_opt_set(c->priv_data, key, val, 0);
    sc_h_generic_log("encoder option %s=%s -> %s", key, val, r < 0 ? "REJECTED" : "set");
}

static void apply_av_log_level(void) {
    auto v = sc_h_generic_env("SC_H_GENERIC_AV_LOG", "TELEM_GENERIC_AV_LOG");
    av_log_set_level(v && !v->empty() ? atoi(v->c_str()) : AV_LOG_WARNING);
}

// FFmpeg's hevc_amf refuses P010 when the AMF runtime is older than 1.4.32
// (driver 23.30) although older runtimes can encode Main10 (ETAP 5Z: AMF
// 1.4.31 on Vega gfx90c, profile_idc=2, 10-bit SPS/VUI).  Explicit diagnostic
// opt-in only (SC_H_GENERIC_AMF_MAIN10_GATE=override): an AMF device derived
// from the export's D3D11 device gets its recorded runtime version raised to
// the gate value.  The produced SPS is still verified per export.
static bool amf_main10_gate_override(Pipeline* p, AVBufferRef** out) {
    if (!sc_h_generic_env_is("SC_H_GENERIC_AMF_MAIN10_GATE", "TELEM_GENERIC_AMF_MAIN10_GATE", "override")) return false;
    AVBufferRef* amf = nullptr;
    int r = av_hwdevice_ctx_create_derived(&amf, AV_HWDEVICE_TYPE_AMF, p->hw_device, 0);
    if (r < 0) { sc_h_generic_log("AMF gate override: derived AMF device failed (%d)", r); return false; }
    // AVAMFDeviceContext { void* library; void* factory; void* trace_writer; int64_t version; ... }
    int64_t* version = (int64_t*)((uint8_t*)((AVHWDeviceContext*)amf->data)->hwctx + 3 * sizeof(void*));
    int64_t ver = *version;
    int major = (int)((ver >> 48) & 0xffff), minor = (int)((ver >> 32) & 0xffff), sub = (int)((ver >> 16) & 0xffff);
    if (major != 1 || minor != 4 || sub >= 32 || sub < 20) {
        sc_h_generic_log("AMF gate override: runtime version %d.%d.%d not in the overridable range; untouched", major, minor, sub);
        *out = amf;
        return true;
    }
    *version = (1LL << 48) | (4LL << 32) | (32LL << 16);
    p->st.amf_main10_gate_overridden = 1;
    sc_h_generic_log("AMF gate override ACTIVE: AMF runtime %d.%d.%d reported to FFmpeg as 1.4.32 (diagnostic)", major, minor, sub);
    *out = amf;
    return true;
}

static int open_encoder(Pipeline* p, const char* name, int w, int h, int main10, int full_range, int target_kbps,
                        int max_kbps, int buffer_kbits, int gop, int fps_num, int fps_den, const char* quality) {
    double t0 = qpc_ms();
    apply_av_log_level();
    if (is_name(name, "amf_native"))
        return amf_open(p, w, h, main10, full_range, target_kbps, max_kbps, buffer_kbits, gop, fps_num, fps_den, quality);
    const AVCodec* codec = avcodec_find_encoder_by_name(name);
    if (!codec) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_MISSING, "encoder %s not present in libavcodec", name);
    if (!p->hw_device) return sc_h_generic_fail(SC_H_GENERIC_ERR_HWDEVICE, "adapter has no D3D11 video device for encoder surfaces");
    enum AVPixelFormat sw_fmt = main10 ? AV_PIX_FMT_P010 : AV_PIX_FMT_NV12;

    p->enc_frames = av_hwframe_ctx_alloc(p->hw_device);
    if (!p->enc_frames) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_FRAMES, "av_hwframe_ctx_alloc failed");
    AVHWFramesContext* fc = (AVHWFramesContext*)p->enc_frames->data;
    fc->format = AV_PIX_FMT_D3D11;
    fc->sw_format = sw_fmt;
    fc->width = w;
    fc->height = h;
    // 0 = one texture per surface, allocated on demand and recycled.  Texture
    // arrays of planar render targets are rejected by some drivers (AMD
    // 31.0.21925: E_INVALIDARG for a 16-slice P010 RT array).
    fc->initial_pool_size = 0;
    AVD3D11VAFramesContext* fh = (AVD3D11VAFramesContext*)fc->hwctx;
    fh->BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    int r = av_hwframe_ctx_init(p->enc_frames);
    if (r < 0) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_FRAMES, "D3D11 encoder frame pool (%s %dx%d) failed (%d)",
                              av_get_pix_fmt_name(sw_fmt), w, h, r);

    p->enc = avcodec_alloc_context3(codec);
    AVCodecContext* c = p->enc;
    c->width = w;
    c->height = h;
    c->time_base = AVRational{ fps_den, fps_num };
    c->framerate = AVRational{ fps_num, fps_den };
    c->gop_size = gop > 0 ? gop : 60;
    c->max_b_frames = 0;
    c->bit_rate = (int64_t)target_kbps * 1000;
    c->rc_max_rate = (int64_t)max_kbps * 1000;
    c->rc_buffer_size = buffer_kbits * 1000;
    c->profile = main10 ? AV_PROFILE_HEVC_MAIN_10 : AV_PROFILE_HEVC_MAIN;
    c->color_range = full_range ? AVCOL_RANGE_JPEG : AVCOL_RANGE_MPEG;
    const bool hlg = out_is_hlg(p);  // P10.53E: signalling follows the colour signal, not the bit depth
    if (hlg) {
        c->color_primaries = AVCOL_PRI_BT2020;
        c->color_trc = AVCOL_TRC_ARIB_STD_B67;
        c->colorspace = AVCOL_SPC_BT2020_NCL;
    } else {
        c->color_primaries = AVCOL_PRI_BT709;
        c->color_trc = AVCOL_TRC_BT709;
        c->colorspace = AVCOL_SPC_BT709;
    }
    bool speed = quality && strcmp(quality, "speed") == 0;
    bool best = quality && strcmp(quality, "quality") == 0;
    if (is_name(name, "hevc_amf")) {
        set_opt(c, "usage", "transcoding");
        set_opt(c, "quality", speed ? "speed" : (best ? "quality" : "balanced"));
        set_opt(c, "rc", "vbr_peak");
    } else if (is_name(name, "hevc_nvenc")) {
        set_opt(c, "preset", speed ? "p2" : (best ? "p6" : "p4"));
        set_opt(c, "rc", "vbr");
        set_opt(c, "profile", main10 ? "main10" : "main");
    } else if (is_name(name, "hevc_qsv")) {
        set_opt(c, "preset", speed ? "veryfast" : (best ? "veryslow" : "medium"));
        set_opt(c, "look_ahead", "0");
    } else if (is_name(name, "hevc_mf")) {
        set_opt(c, "hw_encoding", "1");
        set_opt(c, "rate_control", "pc_vbr");
    }

    // Preferred: the encoder consumes the compositor's D3D11 surfaces.
    p->enc_hw_input = true;
    if (is_name(name, "hevc_qsv")) {
        r = av_hwdevice_ctx_create_derived(&p->qsv_device, AV_HWDEVICE_TYPE_QSV, p->hw_device, 0);
        if (r >= 0)
            r = av_hwframe_ctx_create_derived(&p->enc_qsv_frames, AV_PIX_FMT_QSV, p->qsv_device, p->enc_frames,
                                              AV_HWFRAME_MAP_DIRECT);
        if (r < 0) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_FRAMES, "QSV derivation from the D3D11 device failed (%d)", r);
        c->pix_fmt = AV_PIX_FMT_QSV;
        c->hw_frames_ctx = av_buffer_ref(p->enc_qsv_frames);
    } else {
        c->pix_fmt = AV_PIX_FMT_D3D11;
        c->hw_frames_ctx = av_buffer_ref(p->enc_frames);
        AVBufferRef* amf = nullptr;
        if (is_name(name, "hevc_amf") && main10 && amf_main10_gate_override(p, &amf)) {
            c->hw_device_ctx = amf;
        } else {
            c->hw_device_ctx = av_buffer_ref(p->hw_device);
        }
    }
    r = avcodec_open2(c, codec, nullptr);
    if (r < 0 && is_name(name, "hevc_mf")) {
        // Media Foundation may refuse D3D11 input; it then receives system-memory
        // frames (one counted GPU->CPU download per frame).
        sc_h_generic_log("hevc_mf rejected D3D11 surfaces (%d); retrying with system-memory frames", r);
        avcodec_free_context(&p->enc);
        p->enc = c = avcodec_alloc_context3(codec);
        c->width = w; c->height = h;
        c->time_base = AVRational{ fps_den, fps_num };
        c->framerate = AVRational{ fps_num, fps_den };
        c->gop_size = gop > 0 ? gop : 60;
        c->max_b_frames = 0;
        c->bit_rate = (int64_t)target_kbps * 1000;
        c->rc_max_rate = (int64_t)max_kbps * 1000;
        c->rc_buffer_size = buffer_kbits * 1000;
        c->profile = main10 ? AV_PROFILE_HEVC_MAIN_10 : AV_PROFILE_HEVC_MAIN;
        c->color_range = full_range ? AVCOL_RANGE_JPEG : AVCOL_RANGE_MPEG;
        c->color_primaries = hlg ? AVCOL_PRI_BT2020 : AVCOL_PRI_BT709;
        c->color_trc = hlg ? AVCOL_TRC_ARIB_STD_B67 : AVCOL_TRC_BT709;
        c->colorspace = hlg ? AVCOL_SPC_BT2020_NCL : AVCOL_SPC_BT709;
        set_opt(c, "hw_encoding", "1");
        set_opt(c, "rate_control", "pc_vbr");
        c->pix_fmt = sw_fmt;
        p->enc_hw_input = false;
        r = avcodec_open2(c, codec, nullptr);
    }
    if (r < 0) {
        char e[128];
        av_strerror(r, e, sizeof(e));
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_OPEN, "avcodec_open2(%s, %s %dx%d) failed: %s", name,
                       av_get_pix_fmt_name(sw_fmt), w, h, e);
    }
    if (!p->out_pkt) p->out_pkt = av_packet_alloc();
    p->st.accepted_bit_rate_kbps = (int)(c->bit_rate / 1000);
    p->st.accepted_max_rate_kbps = (int)(c->rc_max_rate / 1000);
    p->st.accepted_buffer_kbits = c->rc_buffer_size / 1000;
    p->st.zero_copy_encode = p->enc_hw_input ? 1 : 0;
    snprintf(p->st.encoder_name, sizeof(p->st.encoder_name), "%s", name);
    p->st.t_encoder_open_ms = qpc_ms() - t0;
    sc_h_generic_log("encoder %s opened: %s %s %dx%d %s bitrate=%lld max=%lld buffer=%d gop=%d input=%s (%.1f ms)", name,
           main10 ? "Main10" : "Main", color_signal_name(effective_color_signal(&p->cfg)), w, h,
           av_get_pix_fmt_name(sw_fmt), (long long)c->bit_rate,
           (long long)c->rc_max_rate, c->rc_buffer_size, c->gop_size, p->enc_hw_input ? "D3D11" : "SYSTEM",
           p->st.t_encoder_open_ms);
    return SC_H_GENERIC_OK;
}

// HEVC SPS: general_profile_idc and bit depths (emulation prevention removed).
struct BitReader { const uint8_t* d; size_t n; size_t pos; };
static uint32_t br_bits(BitReader* b, int k) {
    uint32_t v = 0;
    for (int i = 0; i < k; ++i) {
        size_t byte = b->pos >> 3;
        uint32_t bit = byte < b->n ? (b->d[byte] >> (7 - (b->pos & 7))) & 1 : 0;
        v = (v << 1) | bit;
        b->pos++;
    }
    return v;
}
static uint32_t br_ue(BitReader* b) {
    int zeros = 0;
    while (br_bits(b, 1) == 0 && zeros < 32) zeros++;
    return ((1u << zeros) - 1) + br_bits(b, zeros);
}

static bool parse_sps(const uint8_t* data, size_t size, int* profile, int* depth_luma, int* depth_chroma) {
    for (size_t i = 0; i + 4 < size; ++i) {
        if (!(data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 1)) continue;
        const uint8_t* nal = data + i + 3;
        int type = (nal[0] >> 1) & 0x3f;
        if (type != 33) continue;
        uint8_t rbsp[256];
        size_t n = 0, zeros = 0;
        for (size_t j = 2; i + 3 + j < size && n < sizeof(rbsp); ++j) {
            uint8_t v = nal[j];
            if (zeros >= 2 && v == 3) { zeros = 0; continue; }
            zeros = v == 0 ? zeros + 1 : 0;
            rbsp[n++] = v;
        }
        BitReader b = { rbsp, n, 0 };
        br_bits(&b, 4);                       // sps_video_parameter_set_id
        int max_sub_layers = br_bits(&b, 3);  // minus1
        br_bits(&b, 1);
        br_bits(&b, 2); br_bits(&b, 1);
        *profile = (int)br_bits(&b, 5);
        br_bits(&b, 32); br_bits(&b, 48); br_bits(&b, 8);
        int sub_profile[8] = {}, sub_level[8] = {};
        for (int s = 0; s < max_sub_layers; ++s) { sub_profile[s] = br_bits(&b, 1); sub_level[s] = br_bits(&b, 1); }
        if (max_sub_layers > 0) for (int s = max_sub_layers; s < 8; ++s) br_bits(&b, 2);
        for (int s = 0; s < max_sub_layers; ++s) {
            if (sub_profile[s]) { br_bits(&b, 32); br_bits(&b, 32); br_bits(&b, 24); }
            if (sub_level[s]) br_bits(&b, 8);
        }
        br_ue(&b);                            // sps_seq_parameter_set_id
        uint32_t chroma = br_ue(&b);
        if (chroma == 3) br_bits(&b, 1);
        br_ue(&b); br_ue(&b);                 // width, height
        if (br_bits(&b, 1)) { br_ue(&b); br_ue(&b); br_ue(&b); br_ue(&b); }
        *depth_luma = (int)br_ue(&b) + 8;
        *depth_chroma = (int)br_ue(&b) + 8;
        return true;
    }
    return false;
}

// ---------------------------------------------------------------------------
// Compositor resources
// ---------------------------------------------------------------------------

static int create_compositor(Pipeline* p, int main10) {
    HRESULT hr;
    p->frame_fmt = main10 ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12;
    p->plane_fmt[0] = main10 ? DXGI_FORMAT_R16_UNORM : DXGI_FORMAT_R8_UNORM;
    p->plane_fmt[1] = main10 ? DXGI_FORMAT_R16G16_UNORM : DXGI_FORMAT_R8G8_UNORM;

    D3D11_TEXTURE2D_DESC td = {};
    td.Width = p->src_w; td.Height = p->src_h; td.MipLevels = 1; td.ArraySize = 1;
    td.Format = p->frame_fmt; td.SampleDesc.Count = 1; td.Usage = D3D11_USAGE_DEFAULT;
    td.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    hr = p->dev->CreateTexture2D(&td, nullptr, &p->base_tex);  // ArraySize 1: also valid as a 1-slice array
    if (FAILED(hr)) return sc_h_generic_fail(SC_H_GENERIC_ERR_PLANAR_VIEWS, "base texture %s %dx%d hr=0x%08lx",
                                   main10 ? "P010" : "NV12", p->src_w, p->src_h, (unsigned long)hr);
    for (int i = 0; i < 2; ++i) {
        D3D11_SHADER_RESOURCE_VIEW_DESC sd = {};
        sd.Format = p->plane_fmt[i];
        if (g_base_array) {
            sd.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2DARRAY;
            sd.Texture2DArray.MipLevels = 1; sd.Texture2DArray.FirstArraySlice = 0; sd.Texture2DArray.ArraySize = 1;
        } else {
            sd.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2D; sd.Texture2D.MipLevels = 1;
        }
        hr = p->dev->CreateShaderResourceView(p->base_tex, &sd, &p->base_srv[i]);
        if (FAILED(hr)) return sc_h_generic_fail(SC_H_GENERIC_ERR_PLANAR_VIEWS, "planar SRV %d hr=0x%08lx", i, (unsigned long)hr);
    }
    td.Width = p->cfg.hud_width; td.Height = p->cfg.hud_height;
    td.Format = p->gpu_hud ? DXGI_FORMAT_B8G8R8A8_UNORM : DXGI_FORMAT_R8G8B8A8_UNORM;
    td.BindFlags = D3D11_BIND_SHADER_RESOURCE | (p->gpu_hud ? D3D11_BIND_RENDER_TARGET : 0);
    hr = p->dev->CreateTexture2D(&td, nullptr, &p->hud_tex);
    if (FAILED(hr)) return sc_h_generic_fail(SC_H_GENERIC_ERR_PLANAR_VIEWS, "HUD texture hr=0x%08lx", (unsigned long)hr);
    hr = p->dev->CreateShaderResourceView(p->hud_tex, nullptr, &p->hud_srv);
    if (FAILED(hr)) return sc_h_generic_fail(SC_H_GENERIC_ERR_PLANAR_VIEWS, "HUD SRV hr=0x%08lx", (unsigned long)hr);
#ifdef SC_H_GENERIC_ENABLE_GPU_HUD
    if (p->gpu_hud) {
        p->gpu_hud_ctx = sc_h_generic_gpu_hud_create(p->dev, p->hud_tex, p->cfg.hud_width, p->cfg.hud_height,
                                           p->cfg.out_width, p->cfg.out_height);
        if (!p->gpu_hud_ctx) {
            const char* detail = sc_h_generic_gpu_hud_last_error();
            return sc_h_generic_fail(SC_H_GENERIC_ERR_SHADERS, "GPU HUD Direct2D initialization failed: %s",
                           (detail && detail[0]) ? detail : "unknown");
        }
        sc_h_generic_log("GPU HUD Direct2D initialized (%dx%d B8G8R8A8_UNORM)", p->cfg.hud_width, p->cfg.hud_height);
    }
#endif

    ID3DBlob *bvs = nullptr, *by = nullptr, *buv = nullptr;
    bool scaled = p->src_w != p->cfg.out_width || p->src_h != p->cfg.out_height;
    auto scaler_env = sc_h_generic_env("SC_H_GENERIC_SCALER", "TELEM_GENERIC_SCALER");
    const char* scaler_str = (scaler_env && !scaler_env->empty()) ? scaler_env->c_str() : "lanczos";
    bool want_bilinear = _stricmp(scaler_str, "bilinear") == 0;
    bool want_box_lanczos = _stricmp(scaler_str, "box_lanczos") == 0 || _stricmp(scaler_str, "box-lanczos") == 0;
    p->lanczos = scaled && !want_bilinear;
    p->box_lanczos = p->lanczos && want_box_lanczos && p->src_w >= 4 && p->src_h >= 4;
    p->pre_w = p->box_lanczos ? (p->src_w + 1) / 2 : p->src_w;
    p->pre_h = p->box_lanczos ? (p->src_h + 1) / 2 : p->src_h;
    int uv_src_w = p->src_w / 2;
    int uv_src_h = p->src_h / 2;
    p->pre_uv_w = p->box_lanczos ? (uv_src_w + 1) / 2 : uv_src_w;
    p->pre_uv_h = p->box_lanczos ? (uv_src_h + 1) / 2 : uv_src_h;
    if (FAILED(compile("VS", "vs_4_0", &bvs)) ||
        FAILED(compile("PS_Y", "ps_4_0", &by, p->lanczos, p->hud_none, p->gpu_hud, p->box_lanczos)) ||
        FAILED(compile("PS_UV", "ps_4_0", &buv, p->lanczos, p->hud_none, p->gpu_hud, p->box_lanczos))) {
        SAFE_RELEASE(bvs); SAFE_RELEASE(by); SAFE_RELEASE(buv);
        return sc_h_generic_fail(SC_H_GENERIC_ERR_SHADERS, "compositor shader compilation failed");
    }
    hr = p->dev->CreateVertexShader(bvs->GetBufferPointer(), bvs->GetBufferSize(), nullptr, &p->vs);
    if (SUCCEEDED(hr)) hr = p->dev->CreatePixelShader(by->GetBufferPointer(), by->GetBufferSize(), nullptr, &p->ps_y);
    if (SUCCEEDED(hr)) hr = p->dev->CreatePixelShader(buv->GetBufferPointer(), buv->GetBufferSize(), nullptr, &p->ps_uv);
    SAFE_RELEASE(bvs); SAFE_RELEASE(by); SAFE_RELEASE(buv);
    if (FAILED(hr)) return sc_h_generic_fail(SC_H_GENERIC_ERR_SHADERS, "shader objects hr=0x%08lx", (unsigned long)hr);

    D3D11_SAMPLER_DESC sd = {};
    sd.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
    sd.AddressU = sd.AddressV = sd.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
    sd.MaxLOD = D3D11_FLOAT32_MAX;
    p->dev->CreateSamplerState(&sd, &p->sampler);

    ShaderParams sp = {};
    // HUD RGB->YUV matrix follows the output colour signal (BT.2020 NCL for HLG,
    // BT.709 for SDR at any bit depth); code range/precision follows main10.
    const bool hlg = out_is_hlg(p);
    float kr = hlg ? 0.2627f : 0.2126f, kb = hlg ? 0.0593f : 0.0722f;
    float maxv = main10 ? 1023.f : 255.f;
    sp.k[0] = kr; sp.k[1] = 1.f - kr - kb; sp.k[2] = kb; sp.k[3] = maxv;
    if (p->cfg.full_range) {
        // Fitted to the CPU reference (FFmpeg overlay, swscale RGBA->YUVA).
        sp.rng[0] = 0.f; sp.rng[1] = maxv;
        sp.rng[2] = main10 ? 511.5f : 127.5f; sp.rng[3] = main10 ? 1023.04f : 255.0f;  // 8-bit: not fitted
    } else {
        sp.rng[0] = main10 ? 64.f : 16.f; sp.rng[1] = main10 ? 876.f : 219.f;
        // 10-bit SDR (P10.53E) uses the nominal BT.709 limited chroma scale 896 (64..960); the historical
        // 898 of the HLG path is kept unchanged so HLG output stays bit-identical.
        sp.rng[2] = main10 ? 512.f : 128.f; sp.rng[3] = main10 ? (hlg ? 898.f : 896.f) : 224.f;
    }
    sp.store[0] = main10 ? 65535.f : 255.f; sp.store[1] = main10 ? 64.f : 1.f;
    sp.store[2] = (p->cfg.hud_width != p->cfg.out_width || p->cfg.hud_height != p->cfg.out_height) ? 1.f : 0.f;
    sp.sizes[0] = (float)p->cfg.out_width; sp.sizes[1] = (float)p->cfg.out_height;
    sp.sizes[2] = (float)p->cfg.hud_width; sp.sizes[3] = (float)p->cfg.hud_height;
    sp.base[0] = (float)p->src_w; sp.base[1] = (float)p->src_h;
    sp.base[2] = (p->src_w != p->cfg.out_width || p->src_h != p->cfg.out_height) ? 1.f : 0.f;
    sp.base[3] = p->lanczos ? 1.f : 0.f;
    sp.pre[0] = (float)p->pre_w; sp.pre[1] = (float)p->pre_h;
    sp.pre[2] = (float)p->pre_uv_w; sp.pre[3] = (float)p->pre_uv_h;
    if (sp.base[2] > 0.5f) {
        if (p->box_lanczos) {
            double sx = (double)p->src_w / (double)p->cfg.out_width;
            double sy = (double)p->src_h / (double)p->cfg.out_height;
            double rsx = ((double)p->src_w * 0.5) / (double)p->cfg.out_width;
            double rsy = ((double)p->src_h * 0.5) / (double)p->cfg.out_height;
            int rx = (int)ceil(3.0 * (rsx > 1.0 ? rsx : 1.0));
            int ry = (int)ceil(3.0 * (rsy > 1.0 ? rsy : 1.0));
            sc_h_generic_log(
                "base scaler: BOX2X_LANCZOS3 (%dx%d -> prefilter %dx%d [uv %dx%d] -> %dx%d, "
                "scale=%.3fx%.3f, post_prefilter=%.3fx%.3f, radius=%dx%d, env=%s)",
                p->src_w, p->src_h, p->pre_w, p->pre_h, p->pre_uv_w, p->pre_uv_h,
                p->cfg.out_width, p->cfg.out_height, sx, sy, rsx, rsy, rx, ry, scaler_str);
        } else {
            sc_h_generic_log("base scaler: %s (%dx%d -> %dx%d)", p->lanczos ? "LANCZOS3 (2-pass)" : "BILINEAR",
                             p->src_w, p->src_h, p->cfg.out_width, p->cfg.out_height);
        }
    }
    if (p->lanczos) {
        // Horizontal-pass targets: luma (out_w x pre_h), chroma (out_w/2 x pre_uv_h), float codes.
        // 8-bit SDR fits comfortably in R16_FLOAT (11-bit mantissa); 10-bit HLG uses R32_FLOAT.
        D3D11_TEXTURE2D_DESC tt = {};
        tt.MipLevels = 1; tt.ArraySize = 1; tt.SampleDesc.Count = 1; tt.Usage = D3D11_USAGE_DEFAULT;
        tt.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
        tt.Width = p->cfg.out_width; tt.Height = p->pre_h;
        tt.Format = main10 ? DXGI_FORMAT_R32_FLOAT : DXGI_FORMAT_R16_FLOAT;
        hr = p->dev->CreateTexture2D(&tt, nullptr, &p->tmp_tex[0]);
        if (SUCCEEDED(hr)) {
            tt.Width = p->cfg.out_width / 2; tt.Height = p->pre_uv_h;
            tt.Format = main10 ? DXGI_FORMAT_R32G32_FLOAT : DXGI_FORMAT_R16G16_FLOAT;
            hr = p->dev->CreateTexture2D(&tt, nullptr, &p->tmp_tex[1]);
        }
        for (int i = 0; SUCCEEDED(hr) && i < 2; ++i) {
            hr = p->dev->CreateRenderTargetView(p->tmp_tex[i], nullptr, &p->tmp_rtv[i]);
            if (SUCCEEDED(hr)) hr = p->dev->CreateShaderResourceView(p->tmp_tex[i], nullptr, &p->tmp_srv[i]);
        }
        ID3DBlob *bh = nullptr, *bhuv = nullptr;
        if (SUCCEEDED(hr)) hr = compile("PS_HY", "ps_4_0", &bh, true, false, false, p->box_lanczos);
        if (SUCCEEDED(hr)) hr = compile("PS_HUV", "ps_4_0", &bhuv, true, false, false, p->box_lanczos);
        if (SUCCEEDED(hr)) hr = p->dev->CreatePixelShader(bh->GetBufferPointer(), bh->GetBufferSize(), nullptr, &p->ps_hy);
        if (SUCCEEDED(hr)) hr = p->dev->CreatePixelShader(bhuv->GetBufferPointer(), bhuv->GetBufferSize(), nullptr, &p->ps_huv);
        SAFE_RELEASE(bh); SAFE_RELEASE(bhuv);
        if (FAILED(hr)) return sc_h_generic_fail(SC_H_GENERIC_ERR_SHADERS, "lanczos resources hr=0x%08lx", (unsigned long)hr);
    }
    D3D11_BUFFER_DESC bd = {};
    bd.ByteWidth = sizeof(ShaderParams); bd.Usage = D3D11_USAGE_IMMUTABLE; bd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
    D3D11_SUBRESOURCE_DATA init = { &sp, 0, 0 };
    hr = p->dev->CreateBuffer(&bd, &init, &p->cb);
    if (FAILED(hr)) return sc_h_generic_fail(SC_H_GENERIC_ERR_SHADERS, "constant buffer hr=0x%08lx", (unsigned long)hr);
    return SC_H_GENERIC_OK;
}

static RtvCacheEntry* rtv_for(Pipeline* p, ID3D11Texture2D* tex, int index) {
    for (int i = 0; i < p->rtv_count; ++i)
        if (p->rtv_cache[i].tex == tex && p->rtv_cache[i].index == index) return &p->rtv_cache[i];
    if (p->rtv_count >= (int)ARRAYSIZE(p->rtv_cache)) return nullptr;
    D3D11_TEXTURE2D_DESC td;
    tex->GetDesc(&td);
    RtvCacheEntry* e = &p->rtv_cache[p->rtv_count];
    e->tex = tex; e->index = index;
    for (int pl = 0; pl < 2; ++pl) {
        D3D11_RENDER_TARGET_VIEW_DESC rd = {};
        rd.Format = p->plane_fmt[pl];
        if (td.ArraySize > 1) {
            rd.ViewDimension = D3D11_RTV_DIMENSION_TEXTURE2DARRAY;
            rd.Texture2DArray.FirstArraySlice = index; rd.Texture2DArray.ArraySize = 1;
        } else {
            rd.ViewDimension = D3D11_RTV_DIMENSION_TEXTURE2D;
        }
        if (FAILED(p->dev->CreateRenderTargetView(tex, &rd, &e->rtv[pl]))) {
            SAFE_RELEASE(e->rtv[0]);
            return nullptr;
        }
    }
    p->rtv_count++;
    return e;
}

static void draw_passes(Pipeline* p, RtvCacheEntry* e) {
    ID3D11DeviceContext* c = p->ctx;
    c->OMSetRenderTargets(0, nullptr, nullptr);
    c->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    c->IASetInputLayout(nullptr);
    c->VSSetShader(p->vs, nullptr, 0);
    c->PSSetConstantBuffers(0, 1, &p->cb);
    c->PSSetSamplers(0, 1, &p->sampler);
    ID3D11ShaderResourceView* srvs[3] = { p->cur_base_srv[0] ? p->cur_base_srv[0] : p->base_srv[0],
                                          p->cur_base_srv[1] ? p->cur_base_srv[1] : p->base_srv[1], p->hud_srv };
    c->PSSetShaderResources(0, 3, srvs);
    if (p->lanczos) {
        D3D11_VIEWPORT hv = { 0, 0, (float)p->cfg.out_width, (float)p->pre_h, 0, 1 };
        c->OMSetRenderTargets(1, &p->tmp_rtv[0], nullptr);
        c->RSSetViewports(1, &hv);
        c->PSSetShader(p->ps_hy, nullptr, 0);
        c->Draw(3, 0);
        hv.Width = (float)(p->cfg.out_width / 2); hv.Height = (float)p->pre_uv_h;
        c->OMSetRenderTargets(1, &p->tmp_rtv[1], nullptr);
        c->RSSetViewports(1, &hv);
        c->PSSetShader(p->ps_huv, nullptr, 0);
        c->Draw(3, 0);
        c->OMSetRenderTargets(0, nullptr, nullptr);
        c->PSSetShaderResources(3, 2, p->tmp_srv);
    }
    gt_mark(p, 3);
    D3D11_VIEWPORT vp = { 0, 0, (float)p->cfg.out_width, (float)p->cfg.out_height, 0, 1 };
    c->OMSetRenderTargets(1, &e->rtv[0], nullptr);
    c->RSSetViewports(1, &vp);
    c->PSSetShader(p->ps_y, nullptr, 0);
    c->Draw(3, 0);
    vp.Width = (float)(p->cfg.out_width / 2); vp.Height = (float)(p->cfg.out_height / 2);
    c->OMSetRenderTargets(1, &e->rtv[1], nullptr);
    c->RSSetViewports(1, &vp);
    c->PSSetShader(p->ps_uv, nullptr, 0);
    c->Draw(3, 0);
    ID3D11ShaderResourceView* none[5] = {};
    c->PSSetShaderResources(0, 5, none);
    c->OMSetRenderTargets(0, nullptr, nullptr);
}


// ---------------------------------------------------------------------------
// Display-only preview tap
// ---------------------------------------------------------------------------

static const char* kPreviewShaderSrc = R"HLSL(
cbuffer PvParams : register(b0) {
    float4 k;       // Kr, Kg, Kb, maxv
    float4 rng;     // y_off, y_scale, c_off, c_scale (code units)
    float4 store;   // unorm_max, shift, rot180, 0
    float4 dims;    // src_w, src_h, dst_w, dst_h
};
Texture2DArray<float>  PvY  : register(t0);
Texture2DArray<float2> PvUV : register(t1);
SamplerState Lin : register(s0);
struct VSOut { float4 pos : SV_Position; float2 uv : TEXCOORD0; };

float4 PS_PV(VSOut i) : SV_Target {
    float2 uv = i.uv;
    if (store.z > 0.5) uv = 1.0 - uv;
    // Four bilinear taps at +-1/4 of a destination pixel = box filter over it.
    float2 o = 0.25 / dims.zw;
    float y = 0.25 * (PvY.SampleLevel(Lin, float3(uv + float2(-o.x, -o.y), 0), 0) +
                      PvY.SampleLevel(Lin, float3(uv + float2( o.x, -o.y), 0), 0) +
                      PvY.SampleLevel(Lin, float3(uv + float2(-o.x,  o.y), 0), 0) +
                      PvY.SampleLevel(Lin, float3(uv + float2( o.x,  o.y), 0), 0));
    float2 c = PvUV.SampleLevel(Lin, float3(uv, 0), 0);
    float scale = store.x / store.y;
    float yn = (y * scale - rng.x) / rng.y;
    float cb = (c.x * scale - rng.z) / rng.w;
    float cr = (c.y * scale - rng.z) / rng.w;
    float r = yn + 2.0 * (1.0 - k.x) * cr;
    float b = yn + 2.0 * (1.0 - k.z) * cb;
    float g = (yn - k.x * r - k.z * b) / k.y;
    return float4(saturate(float3(r, g, b)), 1.0);
}
)HLSL";

static SRWLOCK g_pv_lock = SRWLOCK_INIT;   // guards the CPU-side latest frame only (never the D3D context)
static uint8_t* g_pv_out;
static size_t g_pv_cap;
static int g_pv_w, g_pv_h, g_pv_frame;
static int64_t g_pv_seq, g_pv_taken;
static ScHGenericPreviewStats g_pv_st;

static void pv_release(Pipeline* p) {
    for (int i = 0; i < p->pv_srv_count; ++i) {
        SAFE_RELEASE(p->pv_srv[i].srv[0]);
        SAFE_RELEASE(p->pv_srv[i].srv[1]);
    }
    p->pv_srv_count = 0;
    for (int i = 0; i < PV_RING; ++i) {
        SAFE_RELEASE(p->pv_stage[i]);
        SAFE_RELEASE(p->pv_query[i]);
        p->pv_busy[i] = false;
    }
    SAFE_RELEASE(p->pv_cb);
    SAFE_RELEASE(p->pv_ps);
    SAFE_RELEASE(p->pv_rtv);
    SAFE_RELEASE(p->pv_rt);
    p->pv_ready = false;
    p->pv_inflight = 0;
    AcquireSRWLockExclusive(&g_pv_lock);
    free(g_pv_out);
    g_pv_out = nullptr;
    g_pv_cap = 0;
    ReleaseSRWLockExclusive(&g_pv_lock);
}

static int pv_open(Pipeline* p, const ScHGenericPreviewConfig* c) {
    if (p->pv_ready) return sc_h_generic_fail(SC_H_GENERIC_ERR_STATE, "preview already configured");
    if (c->width < 16 || c->height < 16 || c->width > 4096 || c->height > 4096 || (c->width & 1) || (c->height & 1))
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ARGS, "invalid preview size %dx%d", c->width, c->height);
    p->pv_w = c->width; p->pv_h = c->height;
    p->pv_every = c->every_n_frames > 0 ? c->every_n_frames : 1;
    p->pv_rot180 = c->rot180 ? 1 : 0;
    p->pv_fail = 0;
    InterlockedExchange(&p->pv_enabled, c->enabled ? 1 : 0);
    HRESULT hr;
    D3D11_TEXTURE2D_DESC td = {};
    td.Width = c->width; td.Height = c->height; td.MipLevels = 1; td.ArraySize = 1;
    td.Format = DXGI_FORMAT_B8G8R8A8_UNORM; td.SampleDesc.Count = 1; td.Usage = D3D11_USAGE_DEFAULT;
    td.BindFlags = D3D11_BIND_RENDER_TARGET;
    hr = p->dev->CreateTexture2D(&td, nullptr, &p->pv_rt);
    if (SUCCEEDED(hr)) hr = p->dev->CreateRenderTargetView(p->pv_rt, nullptr, &p->pv_rtv);
    td.BindFlags = 0; td.Usage = D3D11_USAGE_STAGING; td.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    for (int i = 0; SUCCEEDED(hr) && i < PV_RING; ++i) {
        hr = p->dev->CreateTexture2D(&td, nullptr, &p->pv_stage[i]);
        if (SUCCEEDED(hr)) {
            D3D11_QUERY_DESC qd = { D3D11_QUERY_EVENT, 0 };
            hr = p->dev->CreateQuery(&qd, &p->pv_query[i]);
        }
    }
    ID3DBlob* blob = nullptr;
    if (SUCCEEDED(hr)) {
        static PFN_D3DCompile fn = nullptr;
        if (!fn) {
            HMODULE m = LoadLibraryW(L"d3dcompiler_47.dll");
            if (m) fn = (PFN_D3DCompile)GetProcAddress(m, "D3DCompile");
        }
        ID3DBlob* err = nullptr;
        hr = fn ? fn(kPreviewShaderSrc, strlen(kPreviewShaderSrc), "sc_h_generic_preview", nullptr, nullptr, "PS_PV", "ps_4_0",
                     D3DCOMPILE_OPTIMIZATION_LEVEL3, 0, &blob, &err) : E_FAIL;
        if (FAILED(hr) && err) sc_h_generic_log("preview shader: %s", (const char*)err->GetBufferPointer());
        SAFE_RELEASE(err);
    }
    if (SUCCEEDED(hr)) hr = p->dev->CreatePixelShader(blob->GetBufferPointer(), blob->GetBufferSize(), nullptr, &p->pv_ps);
    SAFE_RELEASE(blob);
    if (SUCCEEDED(hr)) {
        ShaderParams sp = {};
        const bool m10 = p->cfg.main10 != 0;
        const bool hlg = out_is_hlg(p);
        float kr = hlg ? 0.2627f : 0.2126f, kb = hlg ? 0.0593f : 0.0722f;
        float maxv = m10 ? 1023.f : 255.f;
        sp.k[0] = kr; sp.k[1] = 1.f - kr - kb; sp.k[2] = kb; sp.k[3] = maxv;
        if (p->cfg.full_range) {
            sp.rng[0] = 0.f; sp.rng[1] = maxv; sp.rng[2] = m10 ? 512.f : 128.f; sp.rng[3] = maxv;
        } else {
            sp.rng[0] = m10 ? 64.f : 16.f; sp.rng[1] = m10 ? 876.f : 219.f;
            sp.rng[2] = m10 ? 512.f : 128.f; sp.rng[3] = m10 ? 896.f : 224.f;
        }
        sp.store[0] = m10 ? 65535.f : 255.f; sp.store[1] = m10 ? 64.f : 1.f; sp.store[2] = (float)p->pv_rot180;
        sp.sizes[0] = (float)p->cfg.out_width; sp.sizes[1] = (float)p->cfg.out_height;
        sp.sizes[2] = (float)c->width; sp.sizes[3] = (float)c->height;
        D3D11_BUFFER_DESC bd = {};
        bd.ByteWidth = sizeof(ShaderParams); bd.Usage = D3D11_USAGE_IMMUTABLE; bd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
        D3D11_SUBRESOURCE_DATA init = { &sp, 0, 0 };
        hr = p->dev->CreateBuffer(&bd, &init, &p->pv_cb);
    }
    if (FAILED(hr)) {
        pv_release(p);
        return sc_h_generic_fail(SC_H_GENERIC_ERR_SHADERS, "preview resources hr=0x%08lx", (unsigned long)hr);
    }
    AcquireSRWLockExclusive(&g_pv_lock);
    g_pv_cap = (size_t)c->width * c->height * 4;
    g_pv_out = (uint8_t*)malloc(g_pv_cap);
    g_pv_w = c->width; g_pv_h = c->height; g_pv_frame = -1;
    g_pv_seq = g_pv_taken = 0;
    memset(&g_pv_st, 0, sizeof(g_pv_st));
    g_pv_st.struct_size = sizeof(g_pv_st);
    const bool alloc_ok = g_pv_out != nullptr;
    ReleaseSRWLockExclusive(&g_pv_lock);
    if (!alloc_ok) { pv_release(p); return sc_h_generic_fail(SC_H_GENERIC_ERR_STATE, "preview buffer allocation failed"); }
    p->pv_ready = true;
    sc_h_generic_log("preview tap: %dx%d every %d frames rot180=%d enabled=%d (GPU box downscale, async staging x%d)", c->width,
           c->height, p->pv_every, p->pv_rot180, c->enabled ? 1 : 0, PV_RING);
    return SC_H_GENERIC_OK;
}

// Reads back finished slots into the CPU-side latest frame.  Never waits: a
// slot whose copy is not complete (query pending or map still drawing) is
// looked at again on the next step.
static void pv_collect(Pipeline* p) {
    if (!p->pv_ready || p->pv_inflight <= 0) return;
    double t0 = qpc_ms();
    for (int i = 0; i < PV_RING; ++i) {
        if (!p->pv_busy[i]) continue;
        BOOL done = FALSE;
        if (p->ctx->GetData(p->pv_query[i], &done, sizeof(done), D3D11_ASYNC_GETDATA_DONOTFLUSH) != S_OK || !done)
            continue;
        D3D11_MAPPED_SUBRESOURCE m;
        HRESULT hr = p->ctx->Map(p->pv_stage[i], 0, D3D11_MAP_READ, D3D11_MAP_FLAG_DO_NOT_WAIT, &m);
        if (hr == DXGI_ERROR_WAS_STILL_DRAWING) continue;
        if (SUCCEEDED(hr)) {
            // No content heuristics here: a slot is only read once its copy
            // query completed, so it holds exactly the composited frame.  A
            // genuinely black picture (night, tunnel, fade) must reach the GUI.
            AcquireSRWLockExclusive(&g_pv_lock);
            if (g_pv_out) {
                const size_t row = (size_t)p->pv_w * 4;
                for (int y = 0; y < p->pv_h; ++y)
                    memcpy(g_pv_out + (size_t)y * row, (const uint8_t*)m.pData + (size_t)y * m.RowPitch, row);
                g_pv_frame = p->pv_slot_frame[i];
                g_pv_seq++;
                g_pv_st.ready++;
            }
            ReleaseSRWLockExclusive(&g_pv_lock);
            p->ctx->Unmap(p->pv_stage[i], 0);
        } else {
            g_pv_st.errors++;
        }
        p->pv_busy[i] = false;
        p->pv_inflight--;
    }
    g_pv_st.sum_collect_cpu_ms += qpc_ms() - t0;
}

static ID3D11ShaderResourceView** pv_srvs_for(Pipeline* p, ID3D11Texture2D* tex, int index) {
    for (int i = 0; i < p->pv_srv_count; ++i)
        if (p->pv_srv[i].tex == tex && p->pv_srv[i].index == index) return p->pv_srv[i].srv;
    if (p->pv_srv_count >= (int)ARRAYSIZE(p->pv_srv)) return nullptr;
    Pipeline::PvSrv* e = &p->pv_srv[p->pv_srv_count];
    e->tex = tex; e->index = index;
    for (int pl = 0; pl < 2; ++pl) {
        D3D11_SHADER_RESOURCE_VIEW_DESC sd = {};
        sd.Format = p->plane_fmt[pl];
        sd.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2DARRAY;
        sd.Texture2DArray.MostDetailedMip = 0; sd.Texture2DArray.MipLevels = 1;
        sd.Texture2DArray.FirstArraySlice = index; sd.Texture2DArray.ArraySize = 1;
        if (FAILED(p->dev->CreateShaderResourceView(tex, &sd, &e->srv[pl]))) {
            SAFE_RELEASE(e->srv[0]);
            SAFE_RELEASE(e->srv[1]);
            return nullptr;
        }
    }
    p->pv_srv_count++;
    return e->srv;
}

// Called with the hw lock held, right after the composite pass has written
// ``tex``.  Reads only; the encoder input is untouched.
static void pv_capture(Pipeline* p, ID3D11Texture2D* tex, int index, int frame) {
    if (!p->pv_ready || !p->pv_enabled || (frame % p->pv_every) != 0) return;
    double t0 = qpc_ms();
    g_pv_st.offered++;
    int slot = -1;
    for (int i = 0; i < PV_RING; ++i)
        if (!p->pv_busy[i]) { slot = i; break; }
    if (slot < 0) { g_pv_st.dropped_busy++; return; }
    ID3D11ShaderResourceView** srv = pv_srvs_for(p, tex, index);
    if (!srv) {
        g_pv_st.errors++;
        if (++p->pv_fail >= 3) {
            InterlockedExchange(&p->pv_enabled, 0);
            g_pv_st.disabled_after_errors = 1;
            sc_h_generic_log("preview tap disabled after repeated SRV failures (export continues)");
        }
        return;
    }
    ID3D11DeviceContext* c = p->ctx;
    c->OMSetRenderTargets(0, nullptr, nullptr);
    c->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    c->IASetInputLayout(nullptr);
    c->VSSetShader(p->vs, nullptr, 0);
    c->PSSetShader(p->pv_ps, nullptr, 0);
    c->PSSetConstantBuffers(0, 1, &p->pv_cb);
    c->PSSetSamplers(0, 1, &p->sampler);
    c->PSSetShaderResources(0, 2, srv);
    D3D11_VIEWPORT vp = { 0, 0, (float)p->pv_w, (float)p->pv_h, 0, 1 };
    c->OMSetRenderTargets(1, &p->pv_rtv, nullptr);
    c->RSSetViewports(1, &vp);
    c->Draw(3, 0);
    ID3D11ShaderResourceView* none[2] = {};
    c->PSSetShaderResources(0, 2, none);
    c->OMSetRenderTargets(0, nullptr, nullptr);
    c->CopyResource(p->pv_stage[slot], p->pv_rt);
    c->End(p->pv_query[slot]);
    p->pv_busy[slot] = true;
    p->pv_slot_frame[slot] = frame;
    p->pv_inflight++;
    g_pv_st.captured++;
    double dt = qpc_ms() - t0;
    g_pv_st.sum_capture_cpu_ms += dt;
    if (dt > g_pv_st.max_capture_cpu_ms) g_pv_st.max_capture_cpu_ms = dt;
}

// ---------------------------------------------------------------------------
// Decode
// ---------------------------------------------------------------------------

// O1: decoder frames that can also be shader inputs.  Falls back to the
// decoder's own frame pool (copy path) when anything is refused.
static enum AVPixelFormat get_hw_format_srv(AVCodecContext* ctx, const enum AVPixelFormat* fmts) {
    Pipeline* p = (Pipeline*)ctx->opaque;
    for (const enum AVPixelFormat* f = fmts; *f != AV_PIX_FMT_NONE; ++f) {
        if (*f != AV_PIX_FMT_D3D11) continue;
        AVBufferRef* fr = nullptr;
        if (avcodec_get_hw_frames_parameters(ctx, ctx->hw_device_ctx, AV_PIX_FMT_D3D11, &fr) >= 0) {
            AVHWFramesContext* fc = (AVHWFramesContext*)fr->data;
            AVD3D11VAFramesContext* h = (AVD3D11VAFramesContext*)fc->hwctx;
            h->BindFlags |= D3D11_BIND_SHADER_RESOURCE;
            fc->initial_pool_size += ctx->extra_hw_frames;
            if (av_hwframe_ctx_init(fr) >= 0) {
                av_buffer_unref(&ctx->hw_frames_ctx);
                ctx->hw_frames_ctx = fr;
                if (p) p->dec_srv = true;
                sc_h_generic_log("O1 decode SRV: decoder pool %d x %dx%d with SHADER_RESOURCE", fc->initial_pool_size,
                       fc->width, fc->height);
                return *f;
            }
            av_buffer_unref(&fr);
        }
        sc_h_generic_log("O1 decode SRV: SHADER_RESOURCE decoder frames refused - copy path");
        return *f;
    }
    return fmts[0];
}

static enum AVPixelFormat get_hw_format(AVCodecContext*, const enum AVPixelFormat* fmts) {
    for (const enum AVPixelFormat* f = fmts; *f != AV_PIX_FMT_NONE; ++f)
        if (*f == AV_PIX_FMT_D3D11) return *f;
    return fmts[0];
}

static int open_decoder(Pipeline* p) {
    double t0 = qpc_ms();
    int r = avformat_open_input(&p->fmt, p->cfg.input_path, nullptr, nullptr);
    if (r < 0) return sc_h_generic_fail(SC_H_GENERIC_ERR_INPUT, "cannot open %s (%d)", p->cfg.input_path, r);
    r = avformat_find_stream_info(p->fmt, nullptr);
    if (r < 0) return sc_h_generic_fail(SC_H_GENERIC_ERR_INPUT, "stream info failed (%d)", r);
    p->vstream = av_find_best_stream(p->fmt, AVMEDIA_TYPE_VIDEO, -1, -1, nullptr, 0);
    if (p->vstream < 0) return sc_h_generic_fail(SC_H_GENERIC_ERR_NO_VIDEO, "no video stream");
    for (unsigned i = 0; i < p->fmt->nb_streams; ++i)
        if ((int)i != p->vstream) p->fmt->streams[i]->discard = AVDISCARD_ALL;
    AVStream* st = p->fmt->streams[p->vstream];
    const AVCodec* dc = avcodec_find_decoder(st->codecpar->codec_id);
    if (!dc) return sc_h_generic_fail(SC_H_GENERIC_ERR_DECODER, "no decoder for codec id %d", (int)st->codecpar->codec_id);
    p->src_w = st->codecpar->width;
    p->src_h = st->codecpar->height;
    const AVPixFmtDescriptor* desc = av_pix_fmt_desc_get((enum AVPixelFormat)st->codecpar->format);
    int depth = desc ? desc->comp[0].depth : 8;
    if (p->cfg.main10 && depth < 10)
        return sc_h_generic_fail(SC_H_GENERIC_ERR_SOURCE_FORMAT, "Main10 requested but source is %d-bit (no silent upconversion)", depth);
    if (!p->cfg.main10 && depth > 8)
        return sc_h_generic_fail(SC_H_GENERIC_ERR_SOURCE_FORMAT, "8-bit output requested for a %d-bit source (no silent downconversion)", depth);

    for (int attempt = 0; attempt < 2; ++attempt) {
        bool hw = attempt == 0 && p->cfg.allow_hw_decode && p->hw_device;
        if (attempt == 1 && !p->cfg.allow_hw_decode) break;
        p->dec = avcodec_alloc_context3(dc);
        avcodec_parameters_to_context(p->dec, st->codecpar);
        p->dec->pkt_timebase = st->time_base;
        if (hw) {
            p->dec->hw_device_ctx = av_buffer_ref(p->hw_device);
            p->dec->get_format = g_base_array ? get_hw_format_srv : get_hw_format;
            p->dec->opaque = p;
            p->dec->extra_hw_frames = 2;
        } else {
            p->dec->thread_count = 0;
        }
        r = avcodec_open2(p->dec, dc, nullptr);
        if (r >= 0) { p->hw_decode = hw; break; }
        sc_h_generic_log("decoder open (%s) failed (%d)", hw ? "D3D11VA" : "software", r);
        avcodec_free_context(&p->dec);
        if (!hw) break;
    }
    if (!p->dec && p->cfg.allow_hw_decode) {
        // software retry after a failed hardware open
        p->dec = avcodec_alloc_context3(dc);
        avcodec_parameters_to_context(p->dec, st->codecpar);
        p->dec->thread_count = 0;
        if (avcodec_open2(p->dec, dc, nullptr) < 0) avcodec_free_context(&p->dec);
        p->hw_decode = false;
    }
    if (!p->dec) return sc_h_generic_fail(SC_H_GENERIC_ERR_DECODER, "decoder open failed");
    if (!p->pkt) p->pkt = av_packet_alloc();
    if (!p->dec_frame) p->dec_frame = av_frame_alloc();
    if (!p->sw_frame) p->sw_frame = av_frame_alloc();
    p->st.t_decoder_open_ms = qpc_ms() - t0;
    sc_h_generic_log("input %dx%d %s %d-bit, decoder=%s (%.1f ms)", p->src_w, p->src_h, dc->name, depth,
           p->hw_decode ? "D3D11VA" : "SOFTWARE", p->st.t_decoder_open_ms);
    return SC_H_GENERIC_OK;
}

// Returns SC_H_GENERIC_OK with p->dec_frame filled, SC_H_GENERIC_EOF, or an error.
static int decode_next_raw(Pipeline* p) {
    for (;;) {
        av_frame_unref(p->dec_frame);
        int r = avcodec_receive_frame(p->dec, p->dec_frame);
        if (r >= 0) return SC_H_GENERIC_OK;
        if (r == AVERROR_EOF) return SC_H_GENERIC_EOF;
        if (r != AVERROR(EAGAIN)) return sc_h_generic_fail(SC_H_GENERIC_ERR_DECODE, "avcodec_receive_frame (%d)", r);
        if (p->demux_eof) {
            if (p->decoder_flushed) return SC_H_GENERIC_EOF;
            avcodec_send_packet(p->dec, nullptr);
            p->decoder_flushed = true;
            continue;
        }
        r = av_read_frame(p->fmt, p->pkt);
        if (r == AVERROR_EOF) { p->demux_eof = true; continue; }
        if (r < 0) return sc_h_generic_fail(SC_H_GENERIC_ERR_DECODE, "av_read_frame (%d)", r);
        if (p->pkt->stream_index == p->vstream) {
            r = avcodec_send_packet(p->dec, p->pkt);
            if (r < 0 && r != AVERROR(EAGAIN) && r != AVERROR_INVALIDDATA) {
                av_packet_unref(p->pkt);
                return sc_h_generic_fail(SC_H_GENERIC_ERR_DECODE, "avcodec_send_packet (%d)", r);
            }
        }
        av_packet_unref(p->pkt);
    }
}

static int seek_segment(Pipeline* p, int index, bool reopen) {
    double started = qpc_ms();
    ScHGenericSourceSegment* s = &p->segments[index];
    if (reopen) {
        int old_w = p->src_w, old_h = p->src_h;
        av_frame_unref(p->dec_frame);
        for (int i = 0; i < 64; ++i) {
            SAFE_RELEASE(p->dec_srv_cache[i][0]);
            SAFE_RELEASE(p->dec_srv_cache[i][1]);
        }
        p->dec_srv_tex = nullptr;
        avcodec_free_context(&p->dec);
        avformat_close_input(&p->fmt);
        p->cfg.input_path = s->input_path;
        int r = open_decoder(p);
        p->cfg.input_path = nullptr;
        if (r != SC_H_GENERIC_OK) return r;
        if (p->src_w != old_w || p->src_h != old_h || !p->hw_decode)
            return sc_h_generic_fail(SC_H_GENERIC_ERR_SOURCE_FORMAT, "segment changed dimensions or lost D3D11VA");
    }
    AVStream* st = p->fmt->streams[p->vstream];
    AVRational frame_tb = { p->cfg.fps_den, p->cfg.fps_num };
    int64_t origin = st->start_time == AV_NOPTS_VALUE ? 0 : st->start_time;
    p->seek_target_pts = origin + av_rescale_q(s->first_frame, frame_tb, st->time_base);
    int r = av_seek_frame(p->fmt, p->vstream, p->seek_target_pts, AVSEEK_FLAG_BACKWARD);
    if (r < 0) return sc_h_generic_fail(SC_H_GENERIC_ERR_DECODE, "segment %d seek failed (%d)", index + 1, r);
    avcodec_flush_buffers(p->dec);
    av_packet_unref(p->pkt);
    av_frame_unref(p->dec_frame);
    p->demux_eof = p->decoder_flushed = false;
    p->segment_index = index;
    p->segment_frame = 0;
    p->seek_pending = true;
    sc_h_generic_log("CUT seek segment=%d/%d path=%s source_first=%lld frames=%lld output_first=%d seek_ms=%.3f",
           index + 1, p->cfg.segment_count, s->input_path, (long long)s->first_frame,
           (long long)s->frame_count, p->st.frames_encoded, qpc_ms() - started);
    return SC_H_GENERIC_OK;
}

static int decode_next(Pipeline* p) {
    if (!p->cfg.segment_count) return decode_next_raw(p);
    ScHGenericSourceSegment* s = &p->segments[p->segment_index];
    if (p->segment_frame == s->frame_count) {
        int next = p->segment_index + 1;
        if (next == p->cfg.segment_count) return SC_H_GENERIC_EOF;
        bool reopen = strcmp(s->input_path, p->segments[next].input_path) != 0;
        int r = seek_segment(p, next, reopen);
        if (r != SC_H_GENERIC_OK) return r;
        s = &p->segments[next];
    }
    for (;;) {
        if (p->cancelled) return SC_H_GENERIC_ERR_CANCELLED;
        int r = decode_next_raw(p);
        if (r != SC_H_GENERIC_OK) return sc_h_generic_fail(SC_H_GENERIC_ERR_DECODE, "segment ended before its planned last frame (%d)", r);
        int64_t pts = p->dec_frame->best_effort_timestamp;
        if (pts == AV_NOPTS_VALUE) return sc_h_generic_fail(SC_H_GENERIC_ERR_DECODE, "segment requires source timestamps");
        if (p->seek_pending && pts < p->seek_target_pts) continue;  // GOP preroll only
        AVStream* st = p->fmt->streams[p->vstream];
        int64_t origin = st->start_time == AV_NOPTS_VALUE ? 0 : st->start_time;
        AVRational frame_tb = { p->cfg.fps_den, p->cfg.fps_num };
        if (av_compare_ts(pts - origin, st->time_base, s->first_frame + p->segment_frame, frame_tb) != 0)
            return sc_h_generic_fail(SC_H_GENERIC_ERR_DECODE, "segment CFR frame boundary mismatch: source=%lld pts=%lld",
                           (long long)(s->first_frame + p->segment_frame), (long long)pts);
        p->seek_pending = false;
        if (!p->segment_frame || p->segment_frame == s->frame_count - 1)
            sc_h_generic_log("CUT decoded segment=%d source_frame=%lld output_frame=%d", p->segment_index + 1,
                   (long long)(s->first_frame + p->segment_frame), p->st.frames_encoded);
        ++p->segment_frame;
        return SC_H_GENERIC_OK;
    }
}

// Software-decoded planar frame -> P010/NV12 staging -> base texture.
static int upload_sw_frame(Pipeline* p, AVFrame* f) {
    if (!p->base_staging) {
        D3D11_TEXTURE2D_DESC td = {};
        td.Width = p->src_w; td.Height = p->src_h; td.MipLevels = 1; td.ArraySize = 1; td.Format = p->frame_fmt;
        td.SampleDesc.Count = 1; td.Usage = D3D11_USAGE_STAGING; td.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
        if (FAILED(p->dev->CreateTexture2D(&td, nullptr, &p->base_staging)))
            return sc_h_generic_fail(SC_H_GENERIC_ERR_DECODE, "staging texture for software decode failed");
    }
    D3D11_MAPPED_SUBRESOURCE m;
    if (FAILED(p->ctx->Map(p->base_staging, 0, D3D11_MAP_WRITE, 0, &m))) return sc_h_generic_fail(SC_H_GENERIC_ERR_DECODE, "Map staging");
    uint8_t* dst = (uint8_t*)m.pData;
    int w = p->src_w, h = p->src_h;
    bool ten = p->frame_fmt == DXGI_FORMAT_P010;
    bool src_semi = f->format == AV_PIX_FMT_P010 || f->format == AV_PIX_FMT_NV12;
    for (int y = 0; y < h; ++y) {
        uint8_t* d = dst + (size_t)y * m.RowPitch;
        const uint8_t* s = f->data[0] + (size_t)y * f->linesize[0];
        if (ten && !src_semi) {
            const uint16_t* s16 = (const uint16_t*)s;
            uint16_t* d16 = (uint16_t*)d;
            for (int x = 0; x < w; ++x) d16[x] = (uint16_t)(s16[x] << 6);
        } else {
            memcpy(d, s, (size_t)w * (ten ? 2 : 1));
        }
    }
    uint8_t* uv = dst + (size_t)h * m.RowPitch;
    for (int y = 0; y < h / 2; ++y) {
        uint8_t* d = uv + (size_t)y * m.RowPitch;
        if (src_semi) {
            memcpy(d, f->data[1] + (size_t)y * f->linesize[1], (size_t)w * (ten ? 2 : 1));
        } else if (ten) {
            const uint16_t* u = (const uint16_t*)(f->data[1] + (size_t)y * f->linesize[1]);
            const uint16_t* v = (const uint16_t*)(f->data[2] + (size_t)y * f->linesize[2]);
            uint16_t* d16 = (uint16_t*)d;
            for (int x = 0; x < w / 2; ++x) { d16[2 * x] = (uint16_t)(u[x] << 6); d16[2 * x + 1] = (uint16_t)(v[x] << 6); }
        } else {
            const uint8_t* u = f->data[1] + (size_t)y * f->linesize[1];
            const uint8_t* v = f->data[2] + (size_t)y * f->linesize[2];
            for (int x = 0; x < w / 2; ++x) { d[2 * x] = u[x]; d[2 * x + 1] = v[x]; }
        }
    }
    p->ctx->Unmap(p->base_staging, 0);
    p->ctx->CopyResource(p->base_tex, p->base_staging);
    p->st.base_upload_bytes += (int64_t)w * h * 3 / 2 * (ten ? 2 : 1);
    return SC_H_GENERIC_OK;
}

// ---------------------------------------------------------------------------
// Output
// ---------------------------------------------------------------------------

static int write_out(Pipeline* p, const uint8_t* data, int size) {
    double t0 = qpc_ms();
    while (size > 0) {
        DWORD wrote = 0;
        if (!WriteFile(p->out_handle, data, (DWORD)size, &wrote, nullptr) || wrote == 0)
            return sc_h_generic_fail(SC_H_GENERIC_ERR_WRITE, "WriteFile failed (err=%lu)", GetLastError());
        data += wrote;
        size -= (int)wrote;
        p->st.bytes_written += wrote;
    }
    p->st.sum_write_ms += qpc_ms() - t0;
    return SC_H_GENERIC_OK;
}

static int drain_packets(Pipeline* p) {
    for (;;) {
        double t0 = qpc_ms();
        int r = avcodec_receive_packet(p->enc, p->out_pkt);
        p->st.sum_encode_receive_ms += qpc_ms() - t0;
        if (r == AVERROR(EAGAIN) || r == AVERROR_EOF) return SC_H_GENERIC_OK;
        if (r < 0) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODE, "avcodec_receive_packet (%d)", r);
        if (p->st.packets_written == 0) {
            p->st.t_first_encoded_ms = qpc_ms() - p->t_open0;
            int prof = 0, dl = 0, dc = 0;
            if (parse_sps(p->out_pkt->data, p->out_pkt->size, &prof, &dl, &dc)) {
                p->st.sps_profile_idc = prof;
                p->st.sps_bit_depth_luma = dl;
                p->sps_depth_chroma = dc;
                sc_h_generic_log("first packet SPS: profile_idc=%d bit_depth luma=%d chroma=%d", prof, dl, dc);
            }
            if (p->cfg.main10 && (prof != 2 || dl != 10)) {
                av_packet_unref(p->out_pkt);
                return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_PROFILE, "encoder produced profile_idc=%d depth=%d instead of Main10",
                               prof, dl);
            }
        }
        int wr = write_out(p, p->out_pkt->data, p->out_pkt->size);
        av_packet_unref(p->out_pkt);
        if (wr != SC_H_GENERIC_OK) return wr;
        p->st.packets_written++;
    }
}

static int send_to_encoder(Pipeline* p, AVFrame* frame) {
    AVFrame* to_send = frame;
    AVFrame* mapped = nullptr;
    AVFrame* sw = nullptr;
    if (frame && p->enc_qsv_frames) {
        mapped = av_frame_alloc();
        mapped->format = AV_PIX_FMT_QSV;
        mapped->hw_frames_ctx = av_buffer_ref(p->enc_qsv_frames);
        int r = av_hwframe_map(mapped, frame, AV_HWFRAME_MAP_DIRECT | AV_HWFRAME_MAP_READ);
        if (r < 0) { av_frame_free(&mapped); return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODE, "D3D11->QSV map failed (%d)", r); }
        av_frame_copy_props(mapped, frame);
        to_send = mapped;
    } else if (frame && !p->enc_hw_input) {
        sw = av_frame_alloc();
        hw_lock(p);
        int r = av_hwframe_transfer_data(sw, frame, 0);
        hw_unlock(p);
        if (r < 0) { av_frame_free(&sw); return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODE, "GPU->CPU download for encoder (%d)", r); }
        av_frame_copy_props(sw, frame);
        to_send = sw;
    }
    for (;;) {
        double t0 = qpc_ms();
        int r = avcodec_send_frame(p->enc, to_send);
        p->st.sum_encode_send_ms += qpc_ms() - t0;
        if (r == AVERROR(EAGAIN)) {
            p->st.encoder_eagain++;
            int d = drain_packets(p);
            if (d != SC_H_GENERIC_OK) { av_frame_free(&mapped); av_frame_free(&sw); return d; }
            continue;
        }
        av_frame_free(&mapped);
        av_frame_free(&sw);
        if (r < 0 && !(frame == nullptr && r == AVERROR_EOF)) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODE, "avcodec_send_frame (%d)", r);
        return drain_packets(p);
    }
}

// ---------------------------------------------------------------------------
// Native AMF encoder ("amf_native", P2.A, explicit selection only)
//
// AMFInit -> AMFContext::InitDX11 on the pipeline's own ID3D11Device (same
// adapter/LUID as decoder and compositor) -> AMFVideoEncoder_HEVC.  The
// compositor renders straight into AMF_RING P010/NV12 render targets that are
// wrapped with CreateSurfaceFromDX11Native: no CPU readback, no extra copy.
// No version gate is bypassed: the runtime is used through its documented API.
// ---------------------------------------------------------------------------

static const char* amf_result_name(AMF_RESULT r) {
    switch (r) {
    case AMF_OK: return "AMF_OK";
    case AMF_FAIL: return "AMF_FAIL";
    case AMF_NOT_SUPPORTED: return "AMF_NOT_SUPPORTED";
    case AMF_INVALID_ARG: return "AMF_INVALID_ARG";
    case AMF_NO_DEVICE: return "AMF_NO_DEVICE";
    case AMF_DIRECTX_FAILED: return "AMF_DIRECTX_FAILED";
    case AMF_ENCODER_NOT_PRESENT: return "AMF_ENCODER_NOT_PRESENT";
    case AMF_INPUT_FULL: return "AMF_INPUT_FULL";
    case AMF_REPEAT: return "AMF_REPEAT";
    case AMF_EOF: return "AMF_EOF";
    default: return "AMF_RESULT";
    }
}

static void amf_close(Pipeline* p) {
    if (p->amf_enc) { p->amf_enc->Terminate(); p->amf_enc->Release(); p->amf_enc = nullptr; }
    if (p->amf_ctx) { p->amf_ctx->Terminate(); p->amf_ctx->Release(); p->amf_ctx = nullptr; }
    for (int i = 0; i < AMF_RING; ++i) SAFE_RELEASE(p->amf_tex[i]);
    p->amf_factory = nullptr;
    if (p->amf_lib) { FreeLibrary(p->amf_lib); p->amf_lib = nullptr; }
    p->amf = false;
}

static int amf_set(Pipeline* p, const wchar_t* name, amf_int64 v, bool required) {
    AMF_RESULT r = p->amf_enc->SetProperty(name, v);
    if (r != AMF_OK && required)
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_OPEN, "AMF SetProperty(%ls=%lld) failed: %s (%d)", name, (long long)v,
                       amf_result_name(r), (int)r);
    if (r != AMF_OK) sc_h_generic_log("AMF optional property %ls=%lld not accepted: %s", name, (long long)v, amf_result_name(r));
    return SC_H_GENERIC_OK;
}

static int amf_open(Pipeline* p, int w, int h, int main10, int full_range, int target_kbps, int max_kbps,
                    int buffer_kbits, int gop, int fps_num, int fps_den, const char* quality) {
    double t0 = qpc_ms();
    // SC_H_GENERIC_AMF_DLL: diagnostic only (regression test of a missing runtime).
    wchar_t dll[MAX_PATH] = AMF_DLL_NAME;
    if (auto v = sc_h_generic_env("SC_H_GENERIC_AMF_DLL", "TELEM_GENERIC_AMF_DLL"); v && !v->empty())
        MultiByteToWideChar(CP_UTF8, 0, v->c_str(), -1, dll, MAX_PATH);
    p->amf_lib = LoadLibraryW(dll);
    if (!p->amf_lib) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_MISSING, "AMF runtime %ls not found (no AMD driver)", dll);
    AMFQueryVersion_Fn query = (AMFQueryVersion_Fn)GetProcAddress(p->amf_lib, AMF_QUERY_VERSION_FUNCTION_NAME);
    AMFInit_Fn init = (AMFInit_Fn)GetProcAddress(p->amf_lib, AMF_INIT_FUNCTION_NAME);
    if (!query || !init) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_MISSING, "AMF runtime exports missing");
    amf_uint64 ver = 0;
    query(&ver);
    p->st.amf_runtime_version = ver;
    AMF_RESULT r = init(AMF_FULL_VERSION, &p->amf_factory);
    if (r != AMF_OK || !p->amf_factory)
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_OPEN, "AMFInit(SDK %d.%d.%d) on runtime %d.%d.%d failed: %s (%d)", AMF_VERSION_MAJOR,
                       AMF_VERSION_MINOR, AMF_VERSION_RELEASE, (int)AMF_GET_MAJOR_VERSION(ver),
                       (int)AMF_GET_MINOR_VERSION(ver), (int)AMF_GET_SUBMINOR_VERSION(ver), amf_result_name(r), (int)r);
    r = p->amf_factory->CreateContext(&p->amf_ctx);
    if (r != AMF_OK) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_OPEN, "AMF CreateContext failed: %s", amf_result_name(r));
    r = p->amf_ctx->InitDX11(p->dev);
    if (r != AMF_OK) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_OPEN, "AMF InitDX11 on the pipeline device failed: %s", amf_result_name(r));
    r = p->amf_factory->CreateComponent(p->amf_ctx, AMFVideoEncoder_HEVC, &p->amf_enc);
    if (r != AMF_OK || !p->amf_enc)
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_MISSING, "AMF CreateComponent(HEVC) failed: %s (%d)", amf_result_name(r), (int)r);

    bool speed = quality && strcmp(quality, "speed") == 0;
    bool best = quality && strcmp(quality, "quality") == 0;
    amf_int64 preset = speed ? AMF_VIDEO_ENCODER_HEVC_QUALITY_PRESET_SPEED
                             : (best ? AMF_VIDEO_ENCODER_HEVC_QUALITY_PRESET_QUALITY : AMF_VIDEO_ENCODER_HEVC_QUALITY_PRESET_BALANCED);
    const amf_int64 profile2020 = full_range ? AMF_VIDEO_CONVERTER_COLOR_PROFILE_FULL_2020 : AMF_VIDEO_CONVERTER_COLOR_PROFILE_2020;
    const amf_int64 profile709 = full_range ? AMF_VIDEO_CONVERTER_COLOR_PROFILE_FULL_709 : AMF_VIDEO_CONVERTER_COLOR_PROFILE_709;
    int rc = SC_H_GENERIC_OK;
    if (rc == SC_H_GENERIC_OK) rc = amf_set(p, AMF_VIDEO_ENCODER_HEVC_USAGE, AMF_VIDEO_ENCODER_HEVC_USAGE_TRANSCODING, true);
    if (rc == SC_H_GENERIC_OK) rc = amf_set(p, AMF_VIDEO_ENCODER_HEVC_QUALITY_PRESET, preset, true);
    if (rc == SC_H_GENERIC_OK) rc = amf_set(p, AMF_VIDEO_ENCODER_HEVC_PROFILE,
                                  main10 ? AMF_VIDEO_ENCODER_HEVC_PROFILE_MAIN_10 : AMF_VIDEO_ENCODER_HEVC_PROFILE_MAIN, true);
    if (rc == SC_H_GENERIC_OK) rc = amf_set(p, AMF_VIDEO_ENCODER_HEVC_COLOR_BIT_DEPTH, main10 ? AMF_COLOR_BIT_DEPTH_10 : AMF_COLOR_BIT_DEPTH_8, true);
    if (rc == SC_H_GENERIC_OK) rc = amf_set(p, AMF_VIDEO_ENCODER_HEVC_RATE_CONTROL_METHOD,
                                  AMF_VIDEO_ENCODER_HEVC_RATE_CONTROL_METHOD_PEAK_CONSTRAINED_VBR, true);
    if (rc == SC_H_GENERIC_OK) rc = amf_set(p, AMF_VIDEO_ENCODER_HEVC_TARGET_BITRATE, (amf_int64)target_kbps * 1000, true);
    if (rc == SC_H_GENERIC_OK) rc = amf_set(p, AMF_VIDEO_ENCODER_HEVC_PEAK_BITRATE, (amf_int64)max_kbps * 1000, true);
    if (rc == SC_H_GENERIC_OK) rc = amf_set(p, AMF_VIDEO_ENCODER_HEVC_VBV_BUFFER_SIZE, (amf_int64)buffer_kbits * 1000, true);
    if (rc == SC_H_GENERIC_OK) rc = amf_set(p, AMF_VIDEO_ENCODER_HEVC_INITIAL_VBV_BUFFER_FULLNESS, 64, false);
    if (rc == SC_H_GENERIC_OK) rc = amf_set(p, AMF_VIDEO_ENCODER_HEVC_GOP_SIZE, gop > 0 ? gop : 60, false);
    if (rc == SC_H_GENERIC_OK) rc = amf_set(p, AMF_VIDEO_ENCODER_HEVC_HEADER_INSERTION_MODE,
                                  AMF_VIDEO_ENCODER_HEVC_HEADER_INSERTION_MODE_IDR_ALIGNED, true);
    if (rc != SC_H_GENERIC_OK) return rc;
    p->amf_enc->SetProperty(AMF_VIDEO_ENCODER_HEVC_FRAMESIZE, AMFConstructSize(w, h));
    p->amf_enc->SetProperty(AMF_VIDEO_ENCODER_HEVC_FRAMERATE, AMFConstructRate(fps_num, fps_den));
    // Colour signalling (VUI) - same values the libavcodec path writes; it
    // follows the colour signal (P10.53E), the bit depth is set above.
    const bool hlg = out_is_hlg(p);
    p->amf_enc->SetProperty(AMF_VIDEO_ENCODER_HEVC_INPUT_COLOR_PROFILE, hlg ? profile2020 : profile709);
    p->amf_enc->SetProperty(AMF_VIDEO_ENCODER_HEVC_OUTPUT_COLOR_PROFILE, hlg ? profile2020 : profile709);
    p->amf_enc->SetProperty(AMF_VIDEO_ENCODER_HEVC_INPUT_TRANSFER_CHARACTERISTIC,
                            hlg ? AMF_COLOR_TRANSFER_CHARACTERISTIC_ARIB_STD_B67 : AMF_COLOR_TRANSFER_CHARACTERISTIC_BT709);
    p->amf_enc->SetProperty(AMF_VIDEO_ENCODER_HEVC_OUTPUT_TRANSFER_CHARACTERISTIC,
                            hlg ? AMF_COLOR_TRANSFER_CHARACTERISTIC_ARIB_STD_B67 : AMF_COLOR_TRANSFER_CHARACTERISTIC_BT709);
    p->amf_enc->SetProperty(AMF_VIDEO_ENCODER_HEVC_INPUT_COLOR_PRIMARIES, hlg ? AMF_COLOR_PRIMARIES_BT2020 : AMF_COLOR_PRIMARIES_BT709);
    p->amf_enc->SetProperty(AMF_VIDEO_ENCODER_HEVC_OUTPUT_COLOR_PRIMARIES, hlg ? AMF_COLOR_PRIMARIES_BT2020 : AMF_COLOR_PRIMARIES_BT709);
    p->amf_enc->SetProperty(AMF_VIDEO_ENCODER_HEVC_NOMINAL_RANGE,
                            (amf_int64)(full_range ? AMF_VIDEO_ENCODER_HEVC_NOMINAL_RANGE_FULL : AMF_VIDEO_ENCODER_HEVC_NOMINAL_RANGE_STUDIO));
    p->amf_query_timeout = p->amf_enc->SetProperty(AMF_VIDEO_ENCODER_HEVC_QUERY_TIMEOUT, (amf_int64)50) == AMF_OK;
    p->st.amf_query_timeout = p->amf_query_timeout ? 1 : 0;

    amf::AMF_SURFACE_FORMAT fmt = main10 ? amf::AMF_SURFACE_P010 : amf::AMF_SURFACE_NV12;
    r = p->amf_enc->Init(fmt, w, h);
    if (r != AMF_OK)
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_OPEN, "AMF HEVC Init(%s %dx%d) failed: %s (%d)", main10 ? "P010" : "NV12", w, h,
                       amf_result_name(r), (int)r);
    amf_int64 prof = -1, depth = -1;
    p->amf_enc->GetProperty(AMF_VIDEO_ENCODER_HEVC_PROFILE, &prof);
    p->amf_enc->GetProperty(AMF_VIDEO_ENCODER_HEVC_COLOR_BIT_DEPTH, &depth);
    if (main10 && (prof != AMF_VIDEO_ENCODER_HEVC_PROFILE_MAIN_10 || depth != AMF_COLOR_BIT_DEPTH_10))
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_PROFILE, "AMF kept profile=%lld depth=%lld instead of Main10/10-bit", (long long)prof,
                       (long long)depth);

    D3D11_TEXTURE2D_DESC td = {};
    td.Width = w; td.Height = h; td.MipLevels = 1; td.ArraySize = 1;
    td.Format = main10 ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12;
    td.SampleDesc.Count = 1; td.Usage = D3D11_USAGE_DEFAULT;
    td.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    for (int i = 0; i < AMF_RING; ++i) {
        HRESULT hr = p->dev->CreateTexture2D(&td, nullptr, &p->amf_tex[i]);
        if (FAILED(hr)) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_FRAMES, "AMF input surface %d hr=0x%08lx", i, (unsigned long)hr);
    }
    if (!p->out_pkt) p->out_pkt = av_packet_alloc();
    p->amf = true;
    p->enc_hw_input = true;
    p->st.amf_ring = AMF_RING;
    p->st.zero_copy_encode = 1;
    p->st.accepted_bit_rate_kbps = target_kbps;
    p->st.accepted_max_rate_kbps = max_kbps;
    p->st.accepted_buffer_kbits = buffer_kbits;
    snprintf(p->st.encoder_name, sizeof(p->st.encoder_name), "amf_native");
    p->st.t_encoder_open_ms = qpc_ms() - t0;
    sc_h_generic_log("encoder amf_native opened: AMF runtime %d.%d.%d (SDK headers %d.%d.%d) HEVC %s %s %dx%d %s preset=%s "
           "rc=PEAK_CONSTRAINED_VBR target=%d max=%d vbv=%d kbit gop=%d surfaces=%d query_timeout=%s profile=%lld depth=%lld "
           "input=D3D11 same device (%.1f ms)",
           (int)AMF_GET_MAJOR_VERSION(ver), (int)AMF_GET_MINOR_VERSION(ver), (int)AMF_GET_SUBMINOR_VERSION(ver),
           AMF_VERSION_MAJOR, AMF_VERSION_MINOR, AMF_VERSION_RELEASE, main10 ? "Main10" : "Main",
           color_signal_name(effective_color_signal(&p->cfg)), w, h,
           main10 ? "P010" : "NV12", speed ? "SPEED" : (best ? "QUALITY" : "BALANCED"), target_kbps, max_kbps,
           buffer_kbits, gop, AMF_RING, p->amf_query_timeout ? "driver" : "poll", (long long)prof, (long long)depth,
           p->st.t_encoder_open_ms);
    return SC_H_GENERIC_OK;
}

static int amf_emit(Pipeline* p, amf::AMFData* data) {
    amf::AMFBuffer* buf = nullptr;
    if (data->QueryInterface(amf::AMFBuffer::IID(), (void**)&buf) != AMF_OK || !buf)
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODE, "AMF output is not a buffer");
    const uint8_t* bytes = (const uint8_t*)buf->GetNative();
    int size = (int)buf->GetSize();
    amf_int64 qp = -1;
    if (buf->GetProperty(AMF_VIDEO_ENCODER_HEVC_STATISTIC_AVERAGE_QP, &qp) == AMF_OK && qp >= 0 && qp <= 51) {
        p->st.qp_samples++;
        p->st.qp_sum += (double)qp;
        if (p->st.qp_samples == 1 || qp < p->st.qp_min) p->st.qp_min = (int)qp;
        if (qp > p->st.qp_max) p->st.qp_max = (int)qp;
    }
    if (p->st.packets_written == 0) {
        p->st.t_first_encoded_ms = qpc_ms() - p->t_open0;
        int prof = 0, dl = 0, dc = 0;
        if (parse_sps(bytes, size, &prof, &dl, &dc)) {
            p->st.sps_profile_idc = prof;
            p->st.sps_bit_depth_luma = dl;
            p->sps_depth_chroma = dc;
            sc_h_generic_log("first packet SPS: profile_idc=%d bit_depth luma=%d chroma=%d", prof, dl, dc);
        }
        if (p->cfg.main10 && (prof != 2 || dl != 10)) {
            buf->Release();
            return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_PROFILE, "AMF produced profile_idc=%d depth=%d instead of Main10", prof, dl);
        }
    }
    int r = write_out(p, bytes, size);
    buf->Release();
    if (r != SC_H_GENERIC_OK) return r;
    p->st.packets_written++;
    p->amf_received++;
    return SC_H_GENERIC_OK;
}

// block=true: waits for one packet (driver-side wait when QUERY_TIMEOUT is
// supported, else 1 ms sleeps) and returns after it.  block=false: drains what
// is ready - only possible without QUERY_TIMEOUT, where QueryOutput returns
// immediately; with it, every query may wait, so nothing is polled.
static int amf_collect(Pipeline* p, bool block) {
    if (!block && p->amf_query_timeout) return SC_H_GENERIC_OK;
    for (int spins = 0;; ++spins) {
        amf::AMFData* data = nullptr;
        double t0 = qpc_ms();
        AMF_RESULT r = p->amf_enc->QueryOutput(&data);
        p->st.sum_encode_receive_ms += qpc_ms() - t0;
        if (r == AMF_OK && data) {
            int e = amf_emit(p, data);
            data->Release();
            if (e != SC_H_GENERIC_OK) return e;
            if (block) return SC_H_GENERIC_OK;
            continue;
        }
        if (data) data->Release();
        if (r == AMF_EOF) return SC_H_GENERIC_EOF;
        if (r != AMF_OK && r != AMF_REPEAT && r != AMF_NEED_MORE_INPUT)
            return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODE, "AMF QueryOutput failed: %s (%d)", amf_result_name(r), (int)r);
        if (!block) break;
        if (p->cancelled) return SC_H_GENERIC_ERR_CANCELLED;
        if (spins > 20000) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODE, "AMF produced no output for %d waits", spins);
        if (!p->amf_query_timeout) Sleep(1);
    }
    return SC_H_GENERIC_OK;
}

// Next free input surface: waits until the frame that last used the slot has
// been returned by the encoder.
static ID3D11Texture2D* amf_next_surface(Pipeline* p, int* err) {
    *err = SC_H_GENERIC_OK;
    double t0 = qpc_ms();
    while (p->amf_submitted - p->amf_received >= AMF_RING - 1) {
        int r = amf_collect(p, true);
        if (r != SC_H_GENERIC_OK) { *err = r == SC_H_GENERIC_EOF ? SC_H_GENERIC_ERR_ENCODE : r; return nullptr; }
    }
    double w = qpc_ms() - t0;
    p->st.sum_amf_wait_ms += w;
    if (p->cur_ft) p->cur_ft->amf_wait += w;
    return p->amf_tex[p->amf_submitted % AMF_RING];
}

static int amf_submit(Pipeline* p, ID3D11Texture2D* tex, int64_t pts) {
    amf::AMFSurface* surf = nullptr;
    double t0 = qpc_ms();
    // Explicit flush of the composite commands before the encoder reads the
    // surface.  AMF runs on the same ID3D11Device, whose runtime orders
    // accesses to the texture anyway; SC_H_GENERIC_AMF_FLUSH=0 skips it
    // (P2.A experiment: Flush blocked 16-23 ms/frame on a saturated queue).
    static const bool flush = sc_h_generic_env_bool("SC_H_GENERIC_AMF_FLUSH", "TELEM_GENERIC_AMF_FLUSH", true);
    if (flush) p->ctx->Flush();
    double t1 = qpc_ms();
    p->amf_flush_ms += t1 - t0;
    AMF_RESULT r = p->amf_ctx->CreateSurfaceFromDX11Native(tex, &surf, nullptr);
    double t2 = qpc_ms();
    p->amf_create_ms += t2 - t1;
    if (p->cur_ft) { p->cur_ft->flush = t1 - t0; p->cur_ft->create = t2 - t1; }
    if (r != AMF_OK || !surf) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODE, "AMF CreateSurfaceFromDX11Native failed: %s", amf_result_name(r));
    surf->SetPts(pts * 10000000LL * p->cfg.fps_den / p->cfg.fps_num);  // AMF time base: 100 ns
    surf->SetProperty(AMF_VIDEO_ENCODER_HEVC_STATISTICS_FEEDBACK, true);
    for (;;) {
        r = p->amf_enc->SubmitInput(surf);
        if (r != AMF_INPUT_FULL) break;
        p->st.amf_input_full++;
        double tw = qpc_ms();
        int c = amf_collect(p, true);
        p->st.sum_amf_wait_ms += qpc_ms() - tw;
        if (c != SC_H_GENERIC_OK) { surf->Release(); return c == SC_H_GENERIC_EOF ? SC_H_GENERIC_ERR_ENCODE : c; }
    }
    surf->Release();
    p->amf_submit_ms += qpc_ms() - t2;
    if (p->cur_ft) p->cur_ft->submit = qpc_ms() - t2;
    p->st.sum_encode_send_ms += qpc_ms() - t0;
    if (r != AMF_OK) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODE, "AMF SubmitInput failed: %s (%d)", amf_result_name(r), (int)r);
    p->amf_submitted++;
    int inflight = (int)(p->amf_submitted - p->amf_received);
    if (inflight > p->st.amf_inflight_max) p->st.amf_inflight_max = inflight;
    if (p->cur_ft) p->cur_ft->inflight = inflight;
    // Keep the encoder fed: collect only once the in-flight depth is reached.
    // (With QUERY_TIMEOUT every QueryOutput may wait in the driver, so an
    // "opportunistic" poll after each submit would serialise the encoder.)
    double tw = qpc_ms();
    while (p->amf_submitted - p->amf_received >= AMF_RING - 2) {
        int c = amf_collect(p, true);
        if (c != SC_H_GENERIC_OK) { p->st.sum_amf_wait_ms += qpc_ms() - tw; return c == SC_H_GENERIC_EOF ? SC_H_GENERIC_ERR_ENCODE : c; }
    }
    p->st.sum_amf_wait_ms += qpc_ms() - tw;
    if (p->cur_ft) p->cur_ft->collect = qpc_ms() - tw;
    return SC_H_GENERIC_OK;
}

static int amf_flush(Pipeline* p) {
    AMF_RESULT r = p->amf_enc->Drain();
    if (r != AMF_OK && r != AMF_INPUT_FULL) return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODE, "AMF Drain failed: %s", amf_result_name(r));
    for (;;) {
        int c = amf_collect(p, true);
        if (c == SC_H_GENERIC_EOF) return SC_H_GENERIC_OK;
        if (c != SC_H_GENERIC_OK) return c;
    }
}

// ---------------------------------------------------------------------------
// Public pipeline API
// ---------------------------------------------------------------------------

// O1: views of one decoder array slice (cached per slice); false = copy path.
static bool dec_frame_views(Pipeline* p, ID3D11Texture2D* tex, UINT idx) {
    if (idx >= 64) return false;
    if (tex != p->dec_srv_tex) {  // new decoder pool (e.g. reinit): drop the old views
        for (int i = 0; i < 64; ++i) {
            SAFE_RELEASE(p->dec_srv_cache[i][0]);
            SAFE_RELEASE(p->dec_srv_cache[i][1]);
        }
        p->dec_srv_tex = tex;
    }
    for (int i = 0; i < 2; ++i) {
        if (p->dec_srv_cache[idx][i]) continue;
        D3D11_SHADER_RESOURCE_VIEW_DESC sd = {};
        sd.Format = p->plane_fmt[i];
        sd.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2DARRAY;
        sd.Texture2DArray.MipLevels = 1; sd.Texture2DArray.FirstArraySlice = idx; sd.Texture2DArray.ArraySize = 1;
        if (FAILED(p->dev->CreateShaderResourceView(tex, &sd, &p->dec_srv_cache[idx][i]))) {
            if (!p->dec_copy_frames) sc_h_generic_log("O1 decode SRV: view on slice %u refused - copy path", idx);
            return false;
        }
    }
    p->cur_base_srv[0] = p->dec_srv_cache[idx][0];
    p->cur_base_srv[1] = p->dec_srv_cache[idx][1];
    p->dec_srv_frames++;
    return true;
}

// O2: upload only the 64x64 tiles whose bytes changed.  hud_shadow always
// holds exactly what hud_tex holds, so the texture equals a full upload.
static void hud_upload_tile_diff(Pipeline* p, const uint8_t* hud, int stride) {
    const int W = p->cfg.hud_width, H = p->cfg.hud_height, T = 64;
    const size_t srow = (size_t)W * 4;
    if (!p->hud_shadow) {
        p->hud_shadow = (uint8_t*)malloc(srow * (size_t)H);
        if (!p->hud_shadow) {
            p->tile_diff = false;
            p->ctx->UpdateSubresource(p->hud_tex, 0, nullptr, hud, stride, 0);
            p->st.hud_upload_bytes += (int64_t)stride * H;
            return;
        }
        p->ctx->UpdateSubresource(p->hud_tex, 0, nullptr, hud, stride, 0);
        for (int y = 0; y < H; ++y) memcpy(p->hud_shadow + (size_t)y * srow, hud + (size_t)y * stride, srow);
        p->st.hud_upload_bytes += (int64_t)stride * H;
        return;
    }
    const int tx_n = (W + T - 1) / T;
    for (int y0 = 0; y0 < H; y0 += T) {
        const int h = H - y0 < T ? H - y0 : T;
        int run = -1;
        for (int tx = 0; tx <= tx_n; ++tx) {
            bool changed = false;
            if (tx < tx_n) {
                const int x0 = tx * T, w = W - x0 < T ? W - x0 : T;
                for (int y = y0; y < y0 + h && !changed; ++y)
                    changed = memcmp(hud + (size_t)y * stride + (size_t)x0 * 4,
                                     p->hud_shadow + (size_t)y * srow + (size_t)x0 * 4, (size_t)w * 4) != 0;
                p->tiles_total++;
                if (changed) p->tiles_changed++;
            }
            if (changed && run < 0) run = tx;
            if (!changed && run >= 0) {  // flush the run of changed tiles [run, tx)
                const int xs = run * T, xe = tx * T < W ? tx * T : W;
                D3D11_BOX box = { (UINT)xs, (UINT)y0, 0, (UINT)xe, (UINT)(y0 + h), 1 };
                p->ctx->UpdateSubresource(p->hud_tex, 0, &box, hud + (size_t)y0 * stride + (size_t)xs * 4, stride, 0);
                for (int y = y0; y < y0 + h; ++y)
                    memcpy(p->hud_shadow + (size_t)y * srow + (size_t)xs * 4, hud + (size_t)y * stride + (size_t)xs * 4,
                           (size_t)(xe - xs) * 4);
                p->st.hud_upload_bytes += (int64_t)(xe - xs) * h * 4;
                run = -1;
            }
        }
    }
}

// Diagnostic pre-encode readback (SC_H_GENERIC_DEBUG_DUMP_DIR).  Called with the hw lock held, after the
// composite pass.  Reads only: the encoder input and the HUD texture are untouched.
static void dbg_dump_tex(Pipeline* p, ID3D11Texture2D* tex, int sub, const char* tag, const char* ext, int frame) {
    if (!tex) return;
    D3D11_TEXTURE2D_DESC td = {};
    tex->GetDesc(&td);
    D3D11_TEXTURE2D_DESC sd = td;
    sd.ArraySize = 1; sd.MipLevels = 1; sd.BindFlags = 0; sd.MiscFlags = 0;
    sd.Usage = D3D11_USAGE_STAGING; sd.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    ID3D11Texture2D* staging = nullptr;
    HRESULT hr = p->dev->CreateTexture2D(&sd, nullptr, &staging);
    if (FAILED(hr)) { sc_h_generic_log("debug dump %s f=%d: staging hr=0x%08lx", tag, frame, (unsigned long)hr); return; }
    p->ctx->CopySubresourceRegion(staging, 0, 0, 0, 0, tex, (UINT)sub, nullptr);
    D3D11_MAPPED_SUBRESOURCE m;
    hr = p->ctx->Map(staging, 0, D3D11_MAP_READ, 0, &m);
    if (SUCCEEDED(hr)) {
        bool planar = td.Format == DXGI_FORMAT_P010 || td.Format == DXGI_FORMAT_NV12;
        size_t bpp = td.Format == DXGI_FORMAT_P010 ? 2 : (td.Format == DXGI_FORMAT_NV12 ? 1 : 4);
        size_t row = (size_t)td.Width * bpp;
        size_t rows = planar ? (size_t)td.Height * 3 / 2 : td.Height;
        char path[768];
        snprintf(path, sizeof(path), "%s\\%s_f%05d_%ux%u.%s", p->dbg_dump_dir, tag, frame, td.Width, td.Height, ext);
        FILE* f = fopen(path, "wb");
        if (f) {
            for (size_t y = 0; y < rows; ++y) fwrite((const uint8_t*)m.pData + y * m.RowPitch, 1, row, f);
            fclose(f);
            sc_h_generic_log("debug dump frame=%d %s", frame, path);
        } else {
            sc_h_generic_log("debug dump %s f=%d: cannot write %s", tag, frame, path);
        }
        p->ctx->Unmap(staging, 0);
    } else {
        sc_h_generic_log("debug dump %s f=%d: map hr=0x%08lx", tag, frame, (unsigned long)hr);
    }
    SAFE_RELEASE(staging);
}

static void dbg_dump(Pipeline* p, ID3D11Texture2D* composite, int sub, int frame) {
    if (!p->dbg_dump_n) return;
    bool hit = false;
    for (int i = 0; i < p->dbg_dump_n && !hit; ++i) hit = p->dbg_dump_frames[i] == frame;
    if (!hit) return;
    dbg_dump_tex(p, composite, sub, "composite", p->frame_fmt == DXGI_FORMAT_P010 ? "p010" : "nv12", frame);
    if (!p->hud_none) dbg_dump_tex(p, p->hud_tex, 0, "hud", p->gpu_hud ? "bgra_premul" : "rgba", frame);
}

SC_H_GENERIC_EXPORT int sc_h_generic_pipeline_open(const ScHGenericPipelineConfig* cfg) {
    ApiLock lock;
    if (!cfg || cfg->struct_size < (int)sizeof(ScHGenericPipelineConfig) || cfg->abi_version != SC_H_GENERIC_ABI_VERSION)
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ABI, "ABI mismatch (struct_size=%d abi=%d expected %d/%d)", cfg ? cfg->struct_size : -1,
                       cfg ? cfg->abi_version : -1, (int)sizeof(ScHGenericPipelineConfig), SC_H_GENERIC_ABI_VERSION);
    if (g_pipe.open) return sc_h_generic_fail(SC_H_GENERIC_ERR_STATE, "pipeline already open");
    if (verify_libav_abi() != 1) return sc_h_generic_fail(SC_H_GENERIC_ERR_ABI, "libav ABI check failed: %s", g_abi_report);
    if (!cfg->input_path || !cfg->encoder_name || cfg->out_width <= 0 || cfg->out_height <= 0 ||
        (cfg->out_width & 1) || (cfg->out_height & 1) || cfg->hud_width <= 0 || cfg->hud_height <= 0 ||
        cfg->fps_num <= 0 || cfg->fps_den <= 0 || cfg->target_kbps <= 0)
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ARGS, "invalid pipeline configuration");
    if (cfg->color_signal != SC_H_GENERIC_COLOR_SIGNAL_LEGACY && cfg->color_signal != SC_H_GENERIC_COLOR_SIGNAL_SDR_BT709 &&
        cfg->color_signal != SC_H_GENERIC_COLOR_SIGNAL_HLG_BT2020)
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ARGS, "unknown color_signal %d", cfg->color_signal);
    if (cfg->color_signal == SC_H_GENERIC_COLOR_SIGNAL_HLG_BT2020 && !cfg->main10)
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ARGS, "HLG/BT.2020 requires main10 (no 8-bit HLG)");
    Pipeline* p = &g_pipe;
    memset(p, 0, sizeof(*p));
    p->cfg = *cfg;
    p->cfg.color_signal = effective_color_signal(cfg);
    if (cfg->segment_count < 0 || (cfg->segment_count && !cfg->segments))
        return sc_h_generic_fail(SC_H_GENERIC_ERR_ARGS, "invalid segment list");
    if (cfg->segment_count) {
        p->segments = (ScHGenericSourceSegment*)calloc(cfg->segment_count, sizeof(ScHGenericSourceSegment));
        if (!p->segments) return sc_h_generic_fail(SC_H_GENERIC_ERR_STATE, "segment allocation failed");
        for (int i = 0; i < cfg->segment_count; ++i) {
            const ScHGenericSourceSegment* s = &cfg->segments[i];
            if (s->struct_size != sizeof(ScHGenericSourceSegment) || !s->input_path ||
                s->first_frame < 0 || s->frame_count <= 0) {
                release_pipeline(p);
                return sc_h_generic_fail(SC_H_GENERIC_ERR_ARGS, "invalid segment %d", i);
            }
            p->segments[i] = *s;
            p->segments[i].input_path = _strdup(s->input_path);
            if (!p->segments[i].input_path) { release_pipeline(p); return SC_H_GENERIC_ERR_STATE; }
        }
        p->cfg.segments = p->segments;
    }
    p->cfg.input_path = nullptr;  // borrowed strings are used only inside open
    p->st.struct_size = sizeof(ScHGenericPipelineStats);
    p->st.main10 = cfg->main10;
    p->st.color_signal = p->cfg.color_signal;
    sc_h_generic_log("output colour: %s %s-bit (color_signal=%d requested=%d) range=%s", color_signal_name(p->cfg.color_signal),
           cfg->main10 ? "10" : "8", p->cfg.color_signal, cfg->color_signal, cfg->full_range ? "full" : "limited");
    p->t_open0 = qpc_ms();

    if (cfg->output_handle) {
        p->out_handle = (HANDLE)cfg->output_handle;
    } else if (cfg->output_path) {
        wchar_t wpath[1024];
        MultiByteToWideChar(CP_UTF8, 0, cfg->output_path, -1, wpath, 1024);
        p->out_handle = CreateFileW(wpath, GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
        if (p->out_handle == INVALID_HANDLE_VALUE) return sc_h_generic_fail(SC_H_GENERIC_ERR_OUTPUT, "cannot create %s", cfg->output_path);
        p->own_out_handle = true;
    } else {
        return sc_h_generic_fail(SC_H_GENERIC_ERR_OUTPUT, "no output handle or path");
    }

    // SC_H_GENERIC_HUD_MODE=none (P2.B diagnostic): no HUD sampling/blending at all.
    p->hud_none = env_is("SC_H_GENERIC_HUD_MODE", "TELEM_GENERIC_HUD_MODE", "none");
    if (p->hud_none) sc_h_generic_log("HUD mode NONE (diagnostic): video conversion only, HUD ignored");
    {
        auto dd_opt = sc_h_generic_env("SC_H_GENERIC_DEBUG_DUMP_DIR", "TELEM_GENERIC_DEBUG_DUMP_DIR");
        auto df_opt = sc_h_generic_env("SC_H_GENERIC_DEBUG_DUMP_FRAMES", "TELEM_GENERIC_DEBUG_DUMP_FRAMES");
        const char* dd = (dd_opt && !dd_opt->empty()) ? dd_opt->c_str() : nullptr;
        const char* df = (df_opt && !df_opt->empty()) ? df_opt->c_str() : nullptr;
        if (dd && *dd && df && *df && strlen(dd) < sizeof(p->dbg_dump_dir)) {
            snprintf(p->dbg_dump_dir, sizeof(p->dbg_dump_dir), "%s", dd);
            for (const char* s = df; *s && p->dbg_dump_n < 64;) {
                char* end = nullptr;
                long v = strtol(s, &end, 10);
                if (end == s) break;
                if (v >= 0) p->dbg_dump_frames[p->dbg_dump_n++] = (int)v;
                s = (*end == ',') ? end + 1 : end;
                if (*end && *end != ',') break;
            }
            if (p->dbg_dump_n) sc_h_generic_log("DEBUG DUMP (diagnostic): %d pre-encode frames -> %s", p->dbg_dump_n, p->dbg_dump_dir);
        }
    }
#ifdef SC_H_GENERIC_ENABLE_GPU_HUD
    p->gpu_hud = !p->hud_none && sc_h_generic_env_bool("SC_H_GENERIC_GPU_HUD", "TELEM_GENERIC_GPU_HUD", false);
    if (p->gpu_hud) sc_h_generic_log("HUD mode GPU (Direct2D prototype): SC_H_GENERIC_GPU_HUD=1");
#endif
    // P2.B O1: composite straight from the decoder surface.  Default for
    // amf_native (validated bit-exact on AMD, P2.B report); other encoders
    // opt in with SC_H_GENERIC_DECODE_SRV=1, =0 always disables it.
    auto dsrv = sc_h_generic_env("SC_H_GENERIC_DECODE_SRV", "TELEM_GENERIC_DECODE_SRV");
    if (dsrv) {
        g_base_array = (*dsrv == "1" || _stricmp(dsrv->c_str(), "true") == 0);
    } else {
        g_base_array = strcmp(cfg->encoder_name, "amf_native") == 0;
    }
    // O2 (default off): bit-exact but slower on the AMD APU (GPU clocks drop).
    p->tile_diff = sc_h_generic_env_bool("SC_H_GENERIC_HUD_TILE_DIFF", "TELEM_GENERIC_HUD_TILE_DIFF", false);
    if (g_base_array) sc_h_generic_log("O1 decode SRV on (%s): composite from the decoder surface",
                             dsrv ? "SC_H_GENERIC_DECODE_SRV=1" : "amf_native default");
    if (p->tile_diff) sc_h_generic_log("O2 SC_H_GENERIC_HUD_TILE_DIFF=1 (experimental): 64x64 tile-diff HUD upload");

    int r = open_device(p, cfg->adapter_index, cfg->luid_low, cfg->luid_high);
    if (r == SC_H_GENERIC_OK) {
        p->cfg.input_path = cfg->input_path;
        r = open_decoder(p);
        p->cfg.input_path = nullptr;
    }
    if (r == SC_H_GENERIC_OK && cfg->segment_count) {
        if (!p->hw_decode) r = sc_h_generic_fail(SC_H_GENERIC_ERR_DECODER, "native cuts require D3D11VA, software decode refused");
        else r = seek_segment(p, 0, false);
    }
    if (r == SC_H_GENERIC_OK) r = create_compositor(p, cfg->main10);
    bool no_encoder = strcmp(cfg->encoder_name, "none") == 0;  // diagnostics (composite readback) only
    if (no_encoder) sc_h_generic_log("no encoder (diagnostic composite-only pipeline)");
    if (r == SC_H_GENERIC_OK && !no_encoder)
        r = open_encoder(p, cfg->encoder_name, cfg->out_width, cfg->out_height, cfg->main10, cfg->full_range,
                         cfg->target_kbps, cfg->max_kbps > 0 ? cfg->max_kbps : cfg->target_kbps,
                         cfg->buffer_kbits > 0 ? cfg->buffer_kbits : cfg->target_kbps * 2, cfg->gop, cfg->fps_num,
                         cfg->fps_den, cfg->quality);
    if (r != SC_H_GENERIC_OK) {
        release_pipeline(p);
        return r;
    }
    diag_open(p);
    snprintf(p->st.decoder_mode, sizeof(p->st.decoder_mode), "%s", p->hw_decode ? "D3D11VA" : "SOFTWARE");
    p->st.zero_copy_decode = p->hw_decode ? 1 : 0;
    p->st.t_open_total_ms = qpc_ms() - p->t_open0;
    sample_vram(p);
    p->open = true;
    sc_h_generic_log("pipeline open in %.1f ms (device %.1f, decoder %.1f, encoder %.1f) vram=%.1f MB", p->st.t_open_total_ms,
           p->st.t_device_ms, p->st.t_decoder_open_ms, p->st.t_encoder_open_ms,
           p->st.vram_current_usage / 1048576.0);
    return SC_H_GENERIC_OK;
}

// One output frame: decode the next source frame, upload the HUD rectangles
// (all of it when n_rects == 0, nothing when hud == NULL), composite, encode.
SC_H_GENERIC_EXPORT int sc_h_generic_pipeline_step(const uint8_t* hud, int hud_stride, const ScHGenericRect* rects, int n_rects) {
    ApiLock lock;
    Pipeline* p = &g_pipe;
    if (!p->open || (!p->enc && !p->amf)) return sc_h_generic_fail(SC_H_GENERIC_ERR_STATE, "pipeline not open (or opened without encoder)");
    if (p->cancelled) return SC_H_GENERIC_ERR_CANCELLED;
    if (p->cfg.max_frames > 0 && p->st.frames_encoded >= p->cfg.max_frames) return SC_H_GENERIC_EOF;
    double t_step = qpc_ms();
    // Per-frame record (P2.B diagnostics); a scratch record when not requested.
    FrameTiming scratch = {};
    int fi = p->st.frames_encoded;
    FrameTiming* ft = (p->ft && fi < p->ft_cap) ? &p->ft[fi] : &scratch;
    memset(ft, 0, sizeof(*ft));
    p->cur_ft = ft;
    ft->t_start = t_step - p->t_open0;

    double t0 = qpc_ms();
    int r = decode_next(p);
    ft->decode = qpc_ms() - t0;
    p->st.sum_decode_ms += ft->decode;
    if (r != SC_H_GENERIC_OK) { p->cur_ft = nullptr; return r; }
    p->st.frames_decoded++;
    if (p->st.frames_decoded == 1) p->st.t_first_decoded_ms = qpc_ms() - p->t_open0;

    t0 = qpc_ms();
    hw_lock(p);
    gt_begin(p, fi);
    pv_collect(p);
    p->cur_base_srv[0] = p->cur_base_srv[1] = nullptr;
    if (p->dec_frame->format == AV_PIX_FMT_D3D11) {
        ID3D11Texture2D* tex = (ID3D11Texture2D*)p->dec_frame->data[0];
        UINT idx = (UINT)(intptr_t)p->dec_frame->data[1];
        if (!(p->dec_srv && dec_frame_views(p, tex, idx))) {
            D3D11_BOX box = { 0, 0, 0, (UINT)p->src_w, (UINT)p->src_h, 1 };
            p->ctx->CopySubresourceRegion(p->base_tex, 0, 0, 0, 0, tex, idx, &box);
            p->dec_copy_frames++;
        }
    } else {
        r = upload_sw_frame(p, p->dec_frame);
        if (r != SC_H_GENERIC_OK) { hw_unlock(p); return r; }
    }
    gt_mark(p, 1);
    ft->base = qpc_ms() - t0;
    p->st.sum_upload_base_ms += ft->base;

    t0 = qpc_ms();
    int64_t hud_bytes0 = p->st.hud_upload_bytes;
#ifdef SC_H_GENERIC_ENABLE_GPU_HUD
    if (p->gpu_hud && p->gpu_hud_ctx && !p->hud_none) {
        double draw_ms = 0.0, flush_ms = 0.0;
        if (!sc_h_generic_gpu_hud_render_frame(p->gpu_hud_ctx, (uint32_t)fi, &draw_ms, &flush_ms)) {
            hw_unlock(p);
            return sc_h_generic_fail(SC_H_GENERIC_ERR_SHADERS, "GPU HUD render failed at frame %d", fi);
        }
    } else
#endif
    if (hud && !p->hud_none) {
        // The first frame is always uploaded whole: the texture's initial
        // content is undefined, rectangles only refresh what can change.
        if (p->tile_diff && (n_rects <= 0 || !rects)) {
            hud_upload_tile_diff(p, hud, hud_stride);
        } else if (n_rects <= 0 || !rects || p->st.frames_encoded == 0) {
            p->ctx->UpdateSubresource(p->hud_tex, 0, nullptr, hud, hud_stride, 0);
            p->st.hud_upload_bytes += (int64_t)hud_stride * p->cfg.hud_height;
        } else {
            for (int i = 0; i < n_rects; ++i) {
                ScHGenericRect rc = rects[i];
                if (rc.w <= 0 || rc.h <= 0) continue;
                D3D11_BOX box = { (UINT)rc.x, (UINT)rc.y, 0, (UINT)(rc.x + rc.w), (UINT)(rc.y + rc.h), 1 };
                p->ctx->UpdateSubresource(p->hud_tex, 0, &box, hud + (size_t)rc.y * hud_stride + (size_t)rc.x * 4,
                                          hud_stride, 0);
                p->st.hud_upload_bytes += (int64_t)rc.w * rc.h * 4;
            }
        }
    }
    gt_mark(p, 2);
    ft->hud = qpc_ms() - t0;
    ft->hud_bytes = (int)(p->st.hud_upload_bytes - hud_bytes0);
    p->st.sum_hud_upload_ms += ft->hud;

    t0 = qpc_ms();
    if (p->amf) {
        // Native AMF: render into the pipeline's own surface, hand it to AMF.
        int err = SC_H_GENERIC_OK;
        hw_unlock(p);
        ID3D11Texture2D* tex = amf_next_surface(p, &err);
        if (!tex) return err;
        hw_lock(p);
        RtvCacheEntry* ae = rtv_for(p, tex, 0);
        if (!ae) { hw_unlock(p); return sc_h_generic_fail(SC_H_GENERIC_ERR_PLANAR_VIEWS, "RTV on AMF surface failed"); }
        double tc = qpc_ms();
        draw_passes(p, ae);
        pv_capture(p, tex, 0, fi);
        dbg_dump(p, tex, 0, fi);
        gt_mark(p, 4);
        gt_end(p);
        hw_unlock(p);
        ft->comp = qpc_ms() - tc;
        p->st.sum_composite_ms += qpc_ms() - t0;
        r = amf_submit(p, tex, p->next_pts++);
        if (r != SC_H_GENERIC_OK) { p->cur_ft = nullptr; return r; }
        p->st.frames_encoded++;
        double astep = qpc_ms() - t_step;
        ft->step = astep;
        p->cur_ft = nullptr;
        if (astep > p->st.max_step_ms) p->st.max_step_ms = astep;
        if ((p->st.frames_encoded & 63) == 1) sample_vram(p);
        return SC_H_GENERIC_OK;
    }
    AVFrame* out = av_frame_alloc();
    r = av_hwframe_get_buffer(p->enc_frames, out, 0);
    for (int wait = 0; r < 0 && wait < 500; ++wait) {
        // All surfaces are still referenced by the encoder: collect output.
        hw_unlock(p);
        p->st.encoder_eagain++;
        int d = drain_packets(p);
        if (d != SC_H_GENERIC_OK) { av_frame_free(&out); return d; }
        Sleep(1);
        hw_lock(p);
        r = av_hwframe_get_buffer(p->enc_frames, out, 0);
    }
    if (r < 0) { hw_unlock(p); av_frame_free(&out); return sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODE, "encoder surface pool exhausted (%d)", r); }
    RtvCacheEntry* e = rtv_for(p, (ID3D11Texture2D*)out->data[0], (int)(intptr_t)out->data[1]);
    if (!e) { hw_unlock(p); av_frame_free(&out); return sc_h_generic_fail(SC_H_GENERIC_ERR_PLANAR_VIEWS, "RTV on encoder surface failed"); }
    double tc = qpc_ms();
    draw_passes(p, e);
    pv_capture(p, (ID3D11Texture2D*)out->data[0], (int)(intptr_t)out->data[1], fi);
    dbg_dump(p, (ID3D11Texture2D*)out->data[0], (int)(intptr_t)out->data[1], fi);
    gt_mark(p, 4);
    gt_end(p);
    hw_unlock(p);
    ft->comp = qpc_ms() - tc;
    p->st.sum_composite_ms += qpc_ms() - t0;

    out->pts = p->next_pts++;
    out->color_range = p->cfg.full_range ? AVCOL_RANGE_JPEG : AVCOL_RANGE_MPEG;
    r = send_to_encoder(p, out);
    av_frame_free(&out);
    if (r != SC_H_GENERIC_OK) return r;
    p->st.frames_encoded++;
    double step = qpc_ms() - t_step;
    ft->step = step;
    p->cur_ft = nullptr;
    if (step > p->st.max_step_ms) p->st.max_step_ms = step;
    if ((p->st.frames_encoded & 63) == 1) sample_vram(p);
    return SC_H_GENERIC_OK;
}

SC_H_GENERIC_EXPORT void sc_h_generic_pipeline_cancel(void) { InterlockedExchange(&g_pipe.cancelled, 1); }

SC_H_GENERIC_EXPORT int sc_h_generic_pipeline_get_stats(ScHGenericPipelineStats* out) {
    ApiLock lock;
    if (!out || out->struct_size < (int)sizeof(ScHGenericPipelineStats)) return SC_H_GENERIC_ERR_ABI;
    *out = g_pipe.st;
    return SC_H_GENERIC_OK;
}

// Flushes the encoder, closes everything.  Stats stay readable afterwards.
SC_H_GENERIC_EXPORT int sc_h_generic_pipeline_finish(ScHGenericPipelineStats* out) {
    ApiLock lock;
    Pipeline* p = &g_pipe;
    int r = SC_H_GENERIC_OK;
    double t0 = qpc_ms();
    if (p->open && p->amf) {
        int n = p->st.frames_encoded > 0 ? p->st.frames_encoded : 1;
        sc_h_generic_log("AMF timing per frame: flush=%.2f create_surface=%.2f submit_input=%.2f query_output=%.3f "
               "wait=%.2f ms inflight_max=%d input_full=%d qp avg/min/max=%.1f/%d/%d",
               p->amf_flush_ms / n, p->amf_create_ms / n, p->amf_submit_ms / n, p->st.sum_encode_receive_ms / n,
               p->st.sum_amf_wait_ms / n, p->st.amf_inflight_max, p->st.amf_input_full,
               p->st.qp_samples ? p->st.qp_sum / p->st.qp_samples : 0.0, p->st.qp_min, p->st.qp_max);
    }
    if (p->open && p->amf && !p->cancelled) r = amf_flush(p);
    else if (p->open && p->enc && !p->cancelled) r = send_to_encoder(p, nullptr);
    if (p->open) diag_finish(p);
    if (p->open && g_base_array)
        sc_h_generic_log("O1 decode SRV: frames composited from the decoder surface=%lld, copied=%lld",
               (long long)p->dec_srv_frames, (long long)p->dec_copy_frames);
    if (p->open && p->tile_diff)
        sc_h_generic_log("O2 tile diff: tiles changed %lld of %lld (%.1f %%)", (long long)p->tiles_changed,
               (long long)p->tiles_total, p->tiles_total ? 100.0 * p->tiles_changed / p->tiles_total : 0.0);
    sample_vram(p);
    p->st.t_finish_ms = qpc_ms() - t0;
    ScHGenericPipelineStats st = p->st;
    release_pipeline(p);
    p->st = st;
    if (out && out->struct_size >= (int)sizeof(ScHGenericPipelineStats)) *out = st;
    sc_h_generic_log("finish: frames=%d packets=%d bytes=%lld finish=%.1f ms rc=%d", st.frames_encoded, st.packets_written,
           (long long)st.bytes_written, st.t_finish_ms, r);
    return r;
}

// ---- display-only preview tap exports -------------------------------------
// Configure once after sc_h_generic_pipeline_open.  A failure leaves the pipeline
// untouched: the export simply runs without a preview.
SC_H_GENERIC_EXPORT int sc_h_generic_preview_configure(const ScHGenericPreviewConfig* cfg) {
    ApiLock lock;
    Pipeline* p = &g_pipe;
    if (!cfg || cfg->struct_size < (int)sizeof(ScHGenericPreviewConfig)) return sc_h_generic_fail(SC_H_GENERIC_ERR_ABI, "preview config size");
    if (!p->open) return sc_h_generic_fail(SC_H_GENERIC_ERR_STATE, "pipeline not open");
    return pv_open(p, cfg);
}

SC_H_GENERIC_EXPORT void sc_h_generic_preview_set_enabled(int enabled) {
    InterlockedExchange(&g_pipe.pv_enabled, enabled ? 1 : 0);
}

// Copies the newest preview frame into ``out`` when one arrived since the last
// call.  Returns 1 = new frame, 0 = nothing new.  Takes no D3D / pipeline lock.
SC_H_GENERIC_EXPORT int sc_h_generic_preview_poll(uint8_t* out, int out_size, ScHGenericPreviewFrame* info) {
    if (!out) return SC_H_GENERIC_ERR_ARGS;
    int rc = 0;
    AcquireSRWLockExclusive(&g_pv_lock);
    if (g_pv_out && g_pv_seq != g_pv_taken) {
        if ((size_t)out_size < g_pv_cap) {
            rc = SC_H_GENERIC_ERR_ARGS;
        } else {
            memcpy(out, g_pv_out, g_pv_cap);
            g_pv_taken = g_pv_seq;
            g_pv_st.polled++;
            if (info && info->struct_size >= (int)sizeof(ScHGenericPreviewFrame)) {
                info->width = g_pv_w; info->height = g_pv_h; info->frame_index = g_pv_frame; info->sequence = g_pv_seq;
            }
            rc = 1;
        }
    }
    ReleaseSRWLockExclusive(&g_pv_lock);
    return rc;
}

SC_H_GENERIC_EXPORT int sc_h_generic_preview_get_stats(ScHGenericPreviewStats* out) {
    if (!out || out->struct_size < (int)sizeof(ScHGenericPreviewStats)) return SC_H_GENERIC_ERR_ABI;
    AcquireSRWLockExclusive(&g_pv_lock);
    *out = g_pv_st;
    ReleaseSRWLockExclusive(&g_pv_lock);
    return SC_H_GENERIC_OK;
}

// Pre-encode readback of one composited frame as P010/NV12 planes (luma, then
// interleaved chroma, tightly packed).  Parity diagnostics only.
SC_H_GENERIC_EXPORT int sc_h_generic_debug_composite_still(const ScHGenericPipelineConfig* cfg, int frame_index, const uint8_t* hud,
                                       int hud_stride, uint8_t* out, int out_size) {
    // Opens a private pipeline (no encoder output), decodes to frame_index,
    // composites the HUD and reads the encoder-format surface back.
    if (!cfg || !out) return SC_H_GENERIC_ERR_ARGS;
    ScHGenericPipelineConfig c = *cfg;
    HANDLE nul = CreateFileW(L"NUL", GENERIC_WRITE, 0, nullptr, OPEN_EXISTING, 0, nullptr);
    c.output_handle = nul;
    c.output_path = nullptr;
    int r = sc_h_generic_pipeline_open(&c);
    if (r != SC_H_GENERIC_OK) { CloseHandle(nul); return r; }
    Pipeline* p = &g_pipe;
    for (int i = 0; i < frame_index; ++i) {
        r = decode_next(p);
        if (r != SC_H_GENERIC_OK) { sc_h_generic_pipeline_finish(nullptr); CloseHandle(nul); return r; }
    }
    r = decode_next(p);
    if (r == SC_H_GENERIC_OK) {
        hw_lock(p);
        if (p->dec_frame->format == AV_PIX_FMT_D3D11) {
            D3D11_BOX box = { 0, 0, 0, (UINT)p->src_w, (UINT)p->src_h, 1 };
            p->ctx->CopySubresourceRegion(p->base_tex, 0, 0, 0, 0, (ID3D11Texture2D*)p->dec_frame->data[0],
                                          (UINT)(intptr_t)p->dec_frame->data[1], &box);
        } else {
            upload_sw_frame(p, p->dec_frame);
        }
        if (hud) p->ctx->UpdateSubresource(p->hud_tex, 0, nullptr, hud, hud_stride, 0);
        D3D11_TEXTURE2D_DESC td = {};
        td.Width = p->cfg.out_width; td.Height = p->cfg.out_height; td.MipLevels = 1; td.ArraySize = 1;
        td.Format = p->frame_fmt; td.SampleDesc.Count = 1; td.Usage = D3D11_USAGE_DEFAULT;
        td.BindFlags = D3D11_BIND_RENDER_TARGET;
        ID3D11Texture2D* target = nullptr;
        ID3D11Texture2D* staging = nullptr;
        p->dev->CreateTexture2D(&td, nullptr, &target);
        td.BindFlags = 0; td.Usage = D3D11_USAGE_STAGING; td.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        p->dev->CreateTexture2D(&td, nullptr, &staging);
        RtvCacheEntry* e = target ? rtv_for(p, target, 0) : nullptr;
        if (e && staging) {
            draw_passes(p, e);
            p->ctx->CopyResource(staging, target);
            D3D11_MAPPED_SUBRESOURCE m;
            if (SUCCEEDED(p->ctx->Map(staging, 0, D3D11_MAP_READ, 0, &m))) {
                int bpp = p->frame_fmt == DXGI_FORMAT_P010 ? 2 : 1;
                int row = p->cfg.out_width * bpp;
                int rows = p->cfg.out_height * 3 / 2;
                if (out_size >= row * rows) {
                    for (int y = 0; y < rows; ++y)
                        memcpy(out + (size_t)y * row, (uint8_t*)m.pData + (size_t)y * m.RowPitch, row);
                } else {
                    r = SC_H_GENERIC_ERR_ARGS;
                }
                p->ctx->Unmap(staging, 0);
            } else {
                r = SC_H_GENERIC_ERR_STATE;
            }
        } else {
            r = SC_H_GENERIC_ERR_PLANAR_VIEWS;
        }
        hw_unlock(p);
        SAFE_RELEASE(staging);
        // the cached RTV references target; release_pipeline frees it
        SAFE_RELEASE(target);
    }
    p->cancelled = 1;  // skip the encoder flush
    sc_h_generic_pipeline_finish(nullptr);
    CloseHandle(nul);
    return r;
}

// Opens the named encoder on the adapter exactly as an export would, encodes
// a few composited frames and checks the produced SPS.  A listed encoder name
// is never taken as proof that it works.
SC_H_GENERIC_EXPORT int sc_h_generic_probe_encoder(int adapter_index, const char* encoder_name, int width, int height, int main10,
                               int target_kbps, ScHGenericEncoderProbe* out) {
    if (!out || out->struct_size < (int)sizeof(ScHGenericEncoderProbe)) return SC_H_GENERIC_ERR_ABI;
    memset(out, 0, sizeof(*out));
    out->struct_size = sizeof(ScHGenericEncoderProbe);
    if (g_pipe.open) return out->status = sc_h_generic_fail(SC_H_GENERIC_ERR_STATE, "pipeline busy");
    if (verify_libav_abi() != 1) {
        out->status = sc_h_generic_fail(SC_H_GENERIC_ERR_ABI, "libav ABI check failed: %s", g_abi_report);
        snprintf(out->message, sizeof(out->message), "%s", g_last_error);
        return out->status;
    }
    Pipeline* p = &g_pipe;
    memset(p, 0, sizeof(*p));
    p->cfg.out_width = width; p->cfg.out_height = height;
    p->cfg.hud_width = 64; p->cfg.hud_height = 64;
    p->cfg.full_range = 1;
    p->cfg.main10 = main10;
    p->src_w = width; p->src_h = height;
    p->st.struct_size = sizeof(ScHGenericPipelineStats);
    int r = open_device(p, adapter_index, 0, 0);
    double t0 = qpc_ms();
    p->t_open0 = t0;
    if (r == SC_H_GENERIC_OK) r = create_compositor(p, main10);
    if (r == SC_H_GENERIC_OK)
        r = open_encoder(p, encoder_name, width, height, main10, 1, target_kbps, target_kbps * 5 / 4,
                         target_kbps * 2, 60, 30000, 1001, "balanced");
    out->open_ms = qpc_ms() - t0;
    if (r == SC_H_GENERIC_OK) {
        out->opened = 1;
        out->hw_frames_input = p->enc_hw_input ? 1 : 0;
        out->accepted_bit_rate_kbps = p->st.accepted_bit_rate_kbps;
        out->accepted_max_rate_kbps = p->st.accepted_max_rate_kbps;
        out->accepted_buffer_kbits = p->st.accepted_buffer_kbits;
        float clear_y[4] = { 0.5f, 0, 0, 0 }, clear_uv[4] = { 0.5f, 0.5f, 0, 0 };
        if (p->amf) {
            HANDLE nul = CreateFileW(L"NUL", GENERIC_WRITE, 0, nullptr, OPEN_EXISTING, 0, nullptr);
            p->out_handle = nul;
            p->cfg.main10 = 0;  // SPS checked below
            p->cfg.fps_num = 30000; p->cfg.fps_den = 1001;
            for (int i = 0; i < 8 && r == SC_H_GENERIC_OK; ++i) {
                int err = SC_H_GENERIC_OK;
                ID3D11Texture2D* tex = amf_next_surface(p, &err);
                RtvCacheEntry* e = tex ? rtv_for(p, tex, 0) : nullptr;
                if (!e) { r = tex ? SC_H_GENERIC_ERR_PLANAR_VIEWS : err; break; }
                p->ctx->ClearRenderTargetView(e->rtv[0], clear_y);
                p->ctx->ClearRenderTargetView(e->rtv[1], clear_uv);
                r = amf_submit(p, tex, i);
                out->frames_sent++;
            }
            if (r == SC_H_GENERIC_OK) r = amf_flush(p);
            CloseHandle(nul);
            p->out_handle = nullptr;
        }
        for (int i = 0; i < 8 && r == SC_H_GENERIC_OK && !p->amf; ++i) {
            AVFrame* f = av_frame_alloc();
            r = av_hwframe_get_buffer(p->enc_frames, f, 0);
            RtvCacheEntry* e = r >= 0 ? rtv_for(p, (ID3D11Texture2D*)f->data[0], (int)(intptr_t)f->data[1]) : nullptr;
            if (!e) { av_frame_free(&f); r = SC_H_GENERIC_ERR_PLANAR_VIEWS; break; }
            hw_lock(p);
            p->ctx->ClearRenderTargetView(e->rtv[0], clear_y);
            p->ctx->ClearRenderTargetView(e->rtv[1], clear_uv);
            hw_unlock(p);
            f->pts = i;
            HANDLE nul = CreateFileW(L"NUL", GENERIC_WRITE, 0, nullptr, OPEN_EXISTING, 0, nullptr);
            p->out_handle = nul;
            p->cfg.main10 = 0;  // SPS checked below, not inside drain
            r = send_to_encoder(p, f);
            out->frames_sent++;
            CloseHandle(nul);
            p->out_handle = nullptr;
            av_frame_free(&f);
        }
        if (r == SC_H_GENERIC_OK && !p->amf) {
            HANDLE nul = CreateFileW(L"NUL", GENERIC_WRITE, 0, nullptr, OPEN_EXISTING, 0, nullptr);
            p->out_handle = nul;
            r = send_to_encoder(p, nullptr);
            CloseHandle(nul);
            p->out_handle = nullptr;
        }
        out->packets = p->st.packets_written;
        out->first_packet_ms = p->st.t_first_encoded_ms;
        out->sps_profile_idc = p->st.sps_profile_idc;
        out->sps_bit_depth_luma = p->st.sps_bit_depth_luma;
        out->sps_bit_depth_chroma = p->sps_depth_chroma;
        out->sps_found = p->st.sps_profile_idc > 0;
        if (r == SC_H_GENERIC_OK && out->packets == 0) r = sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_OUTPUT, "%s produced no packets", encoder_name);
        if (r == SC_H_GENERIC_OK && main10 && (out->sps_profile_idc != 2 || out->sps_bit_depth_luma != 10))
            r = sc_h_generic_fail(SC_H_GENERIC_ERR_ENCODER_PROFILE, "%s produced profile_idc=%d depth=%d, not Main10", encoder_name,
                        out->sps_profile_idc, out->sps_bit_depth_luma);
    }
    out->status = r;
    out->amf_main10_gate_overridden = p->st.amf_main10_gate_overridden;
    snprintf(out->message, sizeof(out->message), "%s", r == SC_H_GENERIC_OK ? "OK" : g_last_error);
    release_pipeline(p);
    return r;
}

#ifdef SC_H_GENERIC_ENABLE_GPU_HUD
// ---- Isolated Direct2D GPU HUD prototype exports (opt-in via SC_H_GENERIC_GPU_HUD=1) ----
// Offscreen HUD (sc_h_generic_hud_offscreen_*): diagnostics/tests only, never used by an export.
static ScHGenericHudOffscreen* g_hud_offscreen = nullptr;
// The setters address the open pipeline's HUD, else the offscreen test HUD.
static ScHGenericGpuHud* hud_target() {
    return g_pipe.gpu_hud_ctx ? g_pipe.gpu_hud_ctx : sc_h_generic_gpu_hud_offscreen_hud(g_hud_offscreen);
}
SC_H_GENERIC_EXPORT int sc_h_generic_hud_is_supported(void) { return 1; }
SC_H_GENERIC_EXPORT int sc_h_generic_hud_metric_values_version(void) { return 2; }

SC_H_GENERIC_EXPORT int sc_h_generic_hud_set_rotation(int rotate_180) {
    ApiLock lock;
    ScHGenericGpuHud* h = hud_target();
    return h ? sc_h_generic_gpu_hud_set_rotation(h, rotate_180) : 0;
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_add_font(const wchar_t* path) {
    ApiLock lock;
    ScHGenericGpuHud* h = hud_target();
    return h ? sc_h_generic_gpu_hud_add_font(h, path) : 0;
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_set_telemetry(const void* states, uint32_t count, uint32_t state_size) {
    ApiLock lock;
    ScHGenericGpuHud* h = hud_target();
    return h ? sc_h_generic_gpu_hud_set_telemetry(h, states, count, state_size) : 0;
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_set_indicators(const void* indicators, uint32_t count, uint32_t desc_size) {
    ApiLock lock;
    ScHGenericGpuHud* h = hud_target();
    return h ? sc_h_generic_gpu_hud_set_indicators(h, indicators, count, desc_size) : 0;
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_set_chart_samples(const char* key, const float* samples, uint32_t count) {
    ApiLock lock;
    ScHGenericGpuHud* h = hud_target();
    return h ? sc_h_generic_gpu_hud_set_chart_samples(h, key, samples, count) : 0;
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_set_text_values(const char* key, const char* blob, uint32_t count, uint32_t stride) {
    ApiLock lock;
    ScHGenericGpuHud* h = hud_target();
    return h ? sc_h_generic_gpu_hud_set_text_values(h, key, blob, count, stride) : 0;
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_set_chart_static(const char* key, const void* rgba, uint32_t width, uint32_t height,
                                      float x, float y) {
    ApiLock lock;
    ScHGenericGpuHud* h = hud_target();
    return h ? sc_h_generic_gpu_hud_set_chart_static(h, key, rgba, width, height, x, y) : 0;
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_set_map_route(const double* lats, const double* lons, uint32_t count) {
    ApiLock lock;
    ScHGenericGpuHud* h = hud_target();
    return h ? sc_h_generic_gpu_hud_set_map_route(h, lats, lons, count) : 0;
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_preload_map_tile(int32_t z, int32_t x, int32_t y, const void* data, uint32_t size_bytes) {
    ApiLock lock;
    ScHGenericGpuHud* h = hud_target();
    return h ? sc_h_generic_gpu_hud_preload_map_tile(h, z, x, y, data, size_bytes) : 0;
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_get_indicator_count(void) {
    ApiLock lock;
    return sc_h_generic_gpu_hud_get_indicator_count(hud_target());
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_set_gauge_needle_style(const char* key, float tip_width_px, float marker_radius_px,
                                            uint32_t marker_argb) {
    ApiLock lock;
    ScHGenericGpuHud* h = hud_target();
    return h ? sc_h_generic_gpu_hud_set_gauge_needle_style(h, key, tip_width_px, marker_radius_px, marker_argb) : 0;
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_offscreen_open(int width, int height) {
    ApiLock lock;
    if (g_pipe.open || g_hud_offscreen) return 0;
    g_hud_offscreen = sc_h_generic_gpu_hud_offscreen_create(width, height);
    return g_hud_offscreen ? 1 : 0;
}

SC_H_GENERIC_EXPORT int sc_h_generic_hud_offscreen_render(uint32_t frame_index, uint8_t* out, uint32_t out_size) {
    ApiLock lock;
    return g_hud_offscreen ? sc_h_generic_gpu_hud_offscreen_render(g_hud_offscreen, frame_index, out, out_size) : 0;
}

SC_H_GENERIC_EXPORT void sc_h_generic_hud_offscreen_close(void) {
    ApiLock lock;
    sc_h_generic_gpu_hud_offscreen_destroy(&g_hud_offscreen);
}
#endif
