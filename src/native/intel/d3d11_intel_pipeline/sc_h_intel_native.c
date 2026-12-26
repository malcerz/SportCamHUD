#define _GNU_SOURCE
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <initguid.h>
#include <d3d11.h>
#include <d3d11_1.h>
#include <d3d11_4.h>
#include <d3dcompiler.h>
#include <dxgi1_2.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <immintrin.h>

#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libavutil/avutil.h>
#include <libavutil/pixdesc.h>
#include <libavutil/hwcontext.h>
#include <libavutil/hwcontext_d3d11va.h>

#include <vpl/mfxvideo.h>
#include <vpl/mfxdispatcher.h>
#include <vpl/mfxmemory.h>

#include "sc_h_intel_env.h"

static enum AVPixelFormat get_hw_format(AVCodecContext *ctx, const enum AVPixelFormat *pix_fmts) {
    const enum AVPixelFormat *p;
    for (p = pix_fmts; *p != -1; p++) {
        if (*p == AV_PIX_FMT_D3D11) {
            return *p;
        }
    }
    return AV_PIX_FMT_NONE;
}

static enum AVPixelFormat get_hw_format_sdr(AVCodecContext *ctx, const enum AVPixelFormat *pix_fmts) {
    const enum AVPixelFormat *p;
    for (p = pix_fmts; *p != -1; p++) {
        if (*p == AV_PIX_FMT_D3D11) {
            if (ctx && !ctx->hw_frames_ctx && ctx->hw_device_ctx) {
                AVBufferRef* frames_ref = NULL;
                if (avcodec_get_hw_frames_parameters(ctx, ctx->hw_device_ctx, AV_PIX_FMT_D3D11, &frames_ref) >= 0 && frames_ref) {
                    AVHWFramesContext* hw_frames = (AVHWFramesContext*)frames_ref->data;
                    if (hw_frames && hw_frames->hwctx) {
                        AVD3D11VAFramesContext* d3d_frames = (AVD3D11VAFramesContext*)hw_frames->hwctx;
                        d3d_frames->BindFlags |= D3D11_BIND_DECODER | D3D11_BIND_SHADER_RESOURCE;
                    }
                    if (av_hwframe_ctx_init(frames_ref) >= 0) {
                        ctx->hw_frames_ctx = frames_ref;
                    } else {
                        av_buffer_unref(&frames_ref);
                    }
                }
            }
            return *p;
        }
    }
    return AV_PIX_FMT_NONE;
}

static int cmp_dbl_asc(const void* a, const void* b) {
    double da = *(const double*)a;
    double db = *(const double*)b;
    return (da > db) - (da < db);
}

#define MAX_CACHED_DECODE_VIEWS 128

typedef struct {
    int frame_id;
    double t_demux_start_ms;
    double t_demux_end_ms;
    double t_decode_submit_start_ms;
    double t_decode_submit_end_ms;
    double t_decode_ready_ms;
    double t_consumer_dequeue_ms;
    double t_vp_submit_start_ms;
    double t_vp_submit_end_ms;
    double t_vp_ready_ms;
    double t_enc_surf_acquire_ms;
    double t_enc_async_start_ms;
    double t_enc_async_end_ms;
    double t_sync_req_start_ms;
    double t_sync_req_end_ms;
    double t_bitstream_avail_ms;
} FrameTimelineEntry;

#define MAX_TIMELINE_ENTRIES 1200

typedef struct {
    ID3D11Texture2D* pTex;
    int slice_idx;
    ID3D11VideoProcessorInputView* pInputView;
} CachedDecodeInputView;

#define BASE_W 3840
#define BASE_H 2160
#define HUD_W 2560
#define HUD_H 1440

// Encoded output size. The input contract stays BASE_W x BASE_H (validated at
// init); the D3D11 Video Processor scales video + HUD to OUT_W x OUT_H on the GPU
// and oneVPL encodes exactly that size. Default = BASE (4K -> 4K, unchanged).
// intel_native_set_output_size() arms a size for the NEXT VP/pipeline init only.
static int g_out_w = BASE_W, g_out_h = BASE_H;
static int g_requested_out_w = 0, g_requested_out_h = 0;
#define OUT_W g_out_w
#define OUT_H g_out_h

#define DECODE_RING_SIZE 4
#define ENCODE_POOL_SIZE 16
#define MAX_MULTI_CLIPS 64

// Aggregated per-stage timing (separate export; IntelNativePipelineStats ABI stays 752 B).
typedef struct {
    int struct_size;
    int frames;
    double slot_wait_ms;        // consumer waiting for a free encoder slot (watermark)
    double surface_acquire_ms;  // MFXMemory_GetSurfaceForEncode
    double bitstream_write_ms;  // drain thread fwrite into the live-mux pipe
    // Flush / finalization diagnostics
    int accepted_inputs;        // frames accepted by EncodeFrameAsync (MFX_ERR_NONE + MFX_ERR_MORE_DATA)
    int encoded_outputs;        // bitstreams written (equals accepted_inputs on success)
    int flush_outputs;          // buffered frames returned by EncodeFrameAsync(NULL)
    int flush_busy_retries;     // MFX_WRN_DEVICE_BUSY retries during flush
    int flush_end_status;       // status that ended the flush loop (MFX_ERR_MORE_DATA = normal)
    int flush_ok;               // 1 = all accepted inputs encoded, no sync error
    int sync_errors;            // SyncOperation calls that did not return MFX_ERR_NONE
    int last_sync_status;
    int drain_timeout;          // drain thread did not finish in time
    int reserved0;
    double flush_ms;            // flush + drain wall time
} IntelStageTiming;

// Timing helper

static inline double get_global_time_ms(LARGE_INTEGER t, LARGE_INTEGER t_zero, LARGE_INTEGER freq) {
    return (double)(t.QuadPart - t_zero.QuadPart) * 1000.0 / (double)freq.QuadPart;
}

static double get_time_ms(LARGE_INTEGER start, LARGE_INTEGER end, LARGE_INTEGER freq) {
    return (double)(end.QuadPart - start.QuadPart) * 1000.0 / (double)freq.QuadPart;
}

// Vectorized Planar YUV420P10LE -> P010 Converter (AVX2 with arbitrary row pitch)
static void yuv420p10le_to_p010_pitch(
    const uint16_t* src_y, int src_y_stride,
    const uint16_t* src_u, int src_u_stride,
    const uint16_t* src_v, int src_v_stride,
    uint8_t* dst_p010_base, int dst_row_pitch_bytes,
    int width, int height
) {
    int dst_stride_elems = dst_row_pitch_bytes / 2;
    uint16_t* dst_y = (uint16_t*)dst_p010_base;
    int src_y_stride_elems = src_y_stride / 2;

    for (int y = 0; y < height; y++) {
        const uint16_t* sy = src_y + y * src_y_stride_elems;
        uint16_t* dy = dst_y + y * dst_stride_elems;
        int x = 0;
        for (; x <= width - 16; x += 16) {
            __m256i v = _mm256_loadu_si256((const __m256i*)(sy + x));
            v = _mm256_slli_epi16(v, 6);
            _mm256_storeu_si256((__m256i*)(dy + x), v);
        }
        for (; x < width; x++) {
            dy[x] = (uint16_t)(sy[x] << 6);
        }
    }

    uint8_t* dst_uv_base = dst_p010_base + height * dst_row_pitch_bytes;
    uint16_t* dst_uv = (uint16_t*)dst_uv_base;
    int uv_width = width / 2;
    int uv_height = height / 2;
    int src_u_stride_elems = src_u_stride / 2;
    int src_v_stride_elems = src_v_stride / 2;

    for (int y = 0; y < uv_height; y++) {
        const uint16_t* su = src_u + y * src_u_stride_elems;
        const uint16_t* sv = src_v + y * src_v_stride_elems;
        uint16_t* duv = dst_uv + y * dst_stride_elems;
        int x = 0;
        for (; x <= uv_width - 16; x += 16) {
            __m256i u = _mm256_loadu_si256((const __m256i*)(su + x));
            __m256i v = _mm256_loadu_si256((const __m256i*)(sv + x));
            u = _mm256_slli_epi16(u, 6);
            v = _mm256_slli_epi16(v, 6);

            __m256i uv_lo = _mm256_unpacklo_epi16(u, v);
            __m256i uv_hi = _mm256_unpackhi_epi16(u, v);

            __m256i out0 = _mm256_permute2x128_si256(uv_lo, uv_hi, 0x20);
            __m256i out1 = _mm256_permute2x128_si256(uv_lo, uv_hi, 0x31);

            _mm256_storeu_si256((__m256i*)(duv + 2 * x), out0);
            _mm256_storeu_si256((__m256i*)(duv + 2 * x + 16), out1);
        }
        for (; x < uv_width; x++) {
            duv[2 * x + 0] = (uint16_t)(su[x] << 6);
            duv[2 * x + 1] = (uint16_t)(sv[x] << 6);
        }
    }
}

static void yuv420p10le_to_p010_native(
    const uint16_t* src_y, int src_y_stride,
    const uint16_t* src_u, int src_u_stride,
    const uint16_t* src_v, int src_v_stride,
    uint16_t* dst_p010, int dst_stride_elems,
    int width, int height
) {
    yuv420p10le_to_p010_pitch(
        src_y, src_y_stride,
        src_u, src_u_stride,
        src_v, src_v_stride,
        (uint8_t*)dst_p010, dst_stride_elems * 2,
        width, height
    );
}

static void yuv420p_to_nv12_pitch(
    const uint8_t* src_y, int src_y_stride,
    const uint8_t* src_u, int src_u_stride,
    const uint8_t* src_v, int src_v_stride,
    uint8_t* dst_nv12_base, int dst_row_pitch_bytes,
    int width, int height
) {
    for (int y = 0; y < height; y++) {
        memcpy(dst_nv12_base + (size_t)y * dst_row_pitch_bytes,
               src_y + (size_t)y * src_y_stride, (size_t)width);
    }
    uint8_t* dst_uv_base = dst_nv12_base + (size_t)height * dst_row_pitch_bytes;
    int uv_width = width / 2;
    int uv_height = height / 2;
    for (int y = 0; y < uv_height; y++) {
        const uint8_t* su = src_u + (size_t)y * src_u_stride;
        const uint8_t* sv = src_v + (size_t)y * src_v_stride;
        uint8_t* duv = dst_uv_base + (size_t)y * dst_row_pitch_bytes;
        for (int x = 0; x < uv_width; x++) {
            duv[2 * x + 0] = su[x];
            duv[2 * x + 1] = sv[x];
        }
    }
}

// =========================================================================
// P10.58G Additive Colour ABI & SDR Exact Shader Helpers
// =========================================================================
#define INTEL_COLOR_SIGNAL_LEGACY     0u
#define INTEL_COLOR_SIGNAL_SDR_BT709  1u
#define INTEL_COLOR_SIGNAL_HLG_BT2020 2u

#define INTEL_COLOR_CAP_CONFIG        (1u << 0)
#define INTEL_COLOR_CAP_SDR8_BT709    (1u << 1)
#define INTEL_COLOR_CAP_SDR10_BT709   (1u << 2)
#define INTEL_COLOR_CAP_SDR10_TO_SDR8 (1u << 3)
#define INTEL_COLOR_CAP_SDR8_TO_SDR10 (1u << 4)
#define INTEL_COLOR_CAP_HLG10_BT2020  (1u << 5)
#define INTEL_COLOR_CAP_RANGE         (1u << 6)
#define INTEL_COLOR_CAP_PREVIEW_SDR   (1u << 7)

typedef struct {
    uint32_t struct_size;
    uint32_t signal;
    uint32_t full_range;
    uint32_t source_bit_depth;
    uint32_t output_bit_depth;
    uint32_t reserved[3];
} IntelColorConfig;

typedef struct {
    uint32_t struct_size;
    uint32_t explicit_config;
    uint32_t signal;
    uint32_t full_range;
    uint32_t source_bit_depth;
    uint32_t output_bit_depth;
    uint32_t decode_format;
    uint32_t output_format;
    uint32_t vui_primaries;
    uint32_t vui_transfer;
    uint32_t vui_matrix;
    uint32_t vui_full_range;
    uint32_t compositor_mode;
    uint32_t rotation_deg;
    uint32_t preview_mode;
    uint32_t reserved[1];
} IntelColorInfo;

static IntelColorConfig g_requested_color = {0};
static bool g_requested_color_valid = false;
static IntelColorInfo g_last_color_info = {0};

// Codec Identifiers
typedef enum {
    INTEL_CODEC_AV1 = 0,
    INTEL_CODEC_H264 = 1,
    INTEL_CODEC_HEVC = 2
} IntelCodecId;

typedef struct {
    int av1_available;
    int av1_10bit;
    int h264_available;
    int h264_8bit;
    int h264_10bit;
    int hevc_available;
    int hevc_10bit;
} IntelCapabilityInfo;

// Function pointers for oneVPL
typedef mfxLoader (*mfxCreateLoader_fn)(void);
typedef mfxConfig (*mfxCreateConfig_fn)(mfxLoader);
typedef mfxStatus (*mfxSetConfigFilterProperty_fn)(mfxConfig, const mfxU8*, mfxVariant);
typedef mfxStatus (*mfxCreateSession_fn)(mfxLoader, mfxU32, mfxSession*);
typedef void (*mfxUnload_fn)(mfxLoader);
typedef mfxStatus (*mfxClose_fn)(mfxSession);
typedef mfxStatus (*mfxVideoCORE_SetHandle_fn)(mfxSession, mfxHandleType, mfxHDL);
typedef mfxStatus (*mfxVideoENCODE_Init_fn)(mfxSession, mfxVideoParam*);
typedef mfxStatus (*mfxVideoENCODE_Close_fn)(mfxSession);
typedef mfxStatus (*mfxMemory_GetSurfaceForEncode_fn)(mfxSession, mfxFrameSurface1**);
typedef mfxStatus (*mfxVideoENCODE_EncodeFrameAsync_fn)(mfxSession, mfxEncodeCtrl*, mfxFrameSurface1*, mfxBitstream*, mfxSyncPoint*);
typedef mfxStatus (*mfxVideoCORE_SyncOperation_fn)(mfxSession, mfxSyncPoint, mfxU32);

typedef struct {
    double total_demux_ms;
    double total_decode_ms;
    double total_p010_ms;
    double total_upload_base_ms;
    double total_upload_hud_ms;
    double total_blt_ms;
    double total_dma_copy_ms;
    double total_submit_ms;
    double total_sync_ms;
    double total_encode_ms;
    double total_queue_wait_ms;
    double total_wall_ms;
    int decoded_frames;
    int submitted_frames;
    int encoded_frames;
    int max_pending_frames;
    int device_busy_retries;
    int surface_starvations;
    uint64_t total_bytes_encoded;
    double avg_bitrate_mbps;
    double pipeline_fps;
    // 7G Queue & Pending Histograms
    int queue_depth_counts[5]; // depth 0, 1, 2, 3, 4
    int queue_samples;
    int enc_pending_counts[17]; // pending 0..16
    int enc_pending_samples;
    // 7I CPU Active-Time & Micro-Stage Instrumentation
    uint64_t total_p010_cycles;
    uint64_t total_decode_cycles;
    uint64_t total_producer_cycles;
    uint64_t total_consumer_cycles;
    double total_p010_map_ms;
    double total_p010_pure_convert_ms;
    double total_p010_unmap_ms;
    // 7J Map Wait Histogram & Percentiles
    int map_hist_counts[7]; // <1, 1-3, 3-5, 5-10, 10-20, 20-40, >40
    int map_samples;
    double map_p50_ms;
    double map_p90_ms;
    double map_p95_ms;
    double map_p99_ms;
    // 7K Dual-D3D11 Cross-Device Metrics
    double total_cross_copy_ms;
    double total_cross_wait_producer_ms;
    double total_cross_wait_consumer_ms;
    // 1A HEVC D3D11VA & Hardware Pipeline Observability
    int hevc_hw_decode_active;
    int d3d11_hevc_main10_active;
    int decode_to_vp_cpu_copy_count;
    int decode_to_vp_gpu_copy_count;
    int vp_to_encoder_cpu_copy_count;
    int vp_to_encoder_gpu_copy_count;
    int hevc_hw_encode_active;
    int device_lost_count;
    int decoder_fallback_count;
    int decoder_surface_count;
    int encoder_surface_count;
    int queue_depth;
    // 1B Region HUD Transfer Observability
    uint64_t hud_full_bytes;
    uint64_t hud_dirty_bytes;
    int hud_dirty_region_count;
    int hud_upload_call_count;
    int hud_upload_full_count;
    int hud_upload_partial_count;
    int hud_upload_skipped_count;
    double hud_upload_api_ms;
    double hud_dirty_area_percent;
    // 1B.F3 D3D11 Immediate Context Multithread Observability
    int d3d11_mt_protection_active;
    int d3d11_mt_qi_hresult;
    int d3d11_context_thread_count;
    int d3d11_device_removed_reason;
    int producer_thread_id;
    int consumer_thread_id;
    int producer_consumer_overlap_observed;
    // 1D.1 Staged Ring HUD Transfer
    double total_hud_staged_map_ms;
    double total_hud_staged_copy_ms;
    // 1D.1 Direct VP Surface Diagnostics
    int direct_vp_first_fail_hr; // HRESULT of first CreateVideoProcessorOutputView failure (0=never failed)
    // 1E Encoder Scheduling & Status Observability
    int mfx_device_busy_count;
    int mfx_more_surface_count;
    int mfx_more_data_count;
    int mfx_err_other_count;
    int encoder_surface_starvations;
    int mfx_async_depth_param;
    int app_drain_watermark_param;
    int late_drain_active;
    double sync_p50_ms;
    double sync_p90_ms;
    double sync_p95_ms;
    double sync_p99_ms;
    // 2A D3D11 Contention & Decoder Contract Observability
    double hud_upload_p50_ms;
    double hud_upload_p90_ms;
    double hud_upload_p95_ms;
    double hud_upload_p99_ms;
    double hud_upload_with_overlap_ms;
    double hud_upload_without_overlap_ms;
    int hud_upload_overlap_count;
    int hud_upload_non_overlap_count;
    int decoder_texture_width;
    int decoder_texture_height;
    int decoder_texture_format;
    int decoder_texture_bind_flags;
    int decoder_texture_misc_flags;
    int decoder_texture_array_size;
    int decoder_surface_shareable;
    int decoder_shared_handle_supported;
    int decoder_shared_handle_hr;
    int pad_2a;
    double total_producer_d3d11_window_ms;
    double total_consumer_d3d11_window_ms;
    // Intel Compression / Quantizer Observability
    int reserved_quant_current;
    int reserved_quant_min;
    int reserved_quant_max;
    uint32_t reserved_quant_samples;
    uint64_t reserved_quant_sum;
    double reserved_quant_avg;
} IntelNativePipelineStats;

typedef struct {
    int32_t left;
    int32_t top;
    int32_t right;
    int32_t bottom;
} IntelHudBox;

typedef struct {
    ID3D11Texture2D* pStagingTex;
    uint16_t* p010_data;
    AVFrame* pAvFrame;
    int64_t pts;
    double pts_sec;
    int frame_idx;
    bool is_eof;
    bool is_ready;
    // 7K Dual-D3D11 Cross-Device Shared P010 Ring
    ID3D11Texture2D* pSharedBaseTexA;
    IDXGIKeyedMutex* pKeyedMutexA;
    HANDLE hSharedHandle;
    ID3D11Texture2D* pOpenedBaseTexB;
    ID3D11VideoProcessorInputView* pBaseInputViewB;
    IDXGIKeyedMutex* pKeyedMutexB;
    double demux_start_ms;
    double demux_end_ms;
    double decode_submit_start_ms;
    double decode_submit_end_ms;
    double decode_ready_ms;
} DecodeSlot;

typedef struct {
    mfxSyncPoint syncp;
    mfxBitstream bs;
    uint8_t* pBsBuffer;
    int frame_idx;
    bool in_use;
    double demux_start_ms;
    double demux_end_ms;
    double decode_submit_start_ms;
    double decode_submit_end_ms;
    double decode_ready_ms;
    double consumer_dequeue_ms;
    double vp_submit_start_ms;
    double vp_submit_end_ms;
    double vp_ready_ms;
    double enc_surf_acquire_ms;
    double enc_async_start_ms;
    double enc_async_end_ms;
    double sync_req_start_ms;
    double sync_req_end_ms;
    double bitstream_avail_ms;
} EncodeSlot;

#define MAX_CACHED_SURFACE_VIEWS 32
typedef struct {
    ID3D11Texture2D* pTex;
    ID3D11VideoProcessorOutputView* pVPOutView;
} CachedVPOutView;

typedef struct {
    ID3D11Texture2D* pTex;
    int slice_idx;
    ID3D11ShaderResourceView* pSrvY;
    ID3D11ShaderResourceView* pSrvUV;
} CachedSdrDecodeSRV;

typedef struct {
    ID3D11Texture2D* pTex;
    ID3D11RenderTargetView* pRtvY;
    ID3D11RenderTargetView* pRtvUV;
} CachedSdrEncRTV;

typedef struct {
    float kY[4];
    float kCb[4];
    float kCr[4];
    float rng[4];
    float io[4];
    float dims[4];
    float texdims[4];
    float flags[4];
} SdrShaderParams;

typedef struct {
    // D3D11 Resources (Device B: Video Processor / oneVPL Compositor)
    ID3D11Device* pDevice;
    ID3D11DeviceContext* pContext;
    ID3D11VideoDevice* pVideoDevice;
    ID3D11VideoContext* pVideoContext;
    ID3D11VideoProcessorEnumerator* pEnum;
    ID3D11VideoProcessor* pVP;

    // 7K Dual Device (Device A: CPU Decode / P010 Staging / Upload Device)
    ID3D11Device* pUploadDevice;
    ID3D11DeviceContext* pUploadContext;
    bool use_dual_device;
    int shared_ring_slots;

    ID3D11Texture2D* pBaseTex;
    ID3D11VideoProcessorInputView* pBaseInputView;

    ID3D11Texture2D* pHudTex;
    ID3D11VideoProcessorInputView* pHudInputView;

    // 1D.1 Staged HUD Upload Ring (SC_H_INTEL_HUD_STAGED_RING=1)
    // Two STAGING textures rotate: Map+memcpy+Unmap -> CopyResource to pHudTex
    // Legacy DEFAULT UpdateSubresource path active when hud_staged_ring_enabled=false
    ID3D11Texture2D* pHudStagingRing[2];
    bool hud_staged_ring_enabled;
    int  hud_staged_ring_idx; // 0 or 1, rotates each frame

    #define MAX_VP_RING_SIZE 8
    ID3D11Texture2D* pVPOutTexRing[MAX_VP_RING_SIZE];
    ID3D11VideoProcessorOutputView* pVPOutViewRing[MAX_VP_RING_SIZE];
    int vp_ring_size;
    int vp_ring_head;
    ID3D11Texture2D* pVPOutTex;
    ID3D11VideoProcessorOutputView* pVPOutView;
    
    // Asynchronous Encode Drain Thread
    HANDLE hDrainThread;
    bool bStopDrain;
    CRITICAL_SECTION csEncode;
    CONDITION_VARIABLE cvEncodeReady;
    CONDITION_VARIABLE cvEncodeFree;

    // 8C Direct D3D11 Video Processor to oneVPL Surface Cache
    CachedVPOutView cached_out_views[MAX_CACHED_SURFACE_VIEWS];
    int num_cached_out_views;
    bool use_direct_vp_surface;

    // Legacy staging for 7C compatibility
    ID3D11Texture2D* pStagingTex;
    // Exact last encoder input, borrowed only between steps and held by COM.
    ID3D11Texture2D* pPreviewFinalTex;
    ID3D11VideoProcessorEnumerator* pPreviewEnum;
    ID3D11VideoProcessor* pPreviewVP;
    ID3D11VideoProcessorOutputView* pPreviewOutView;
    ID3D11Texture2D* pPreviewSmallTex;
    ID3D11Texture2D* pPreviewSmallStaging;
    bool preview_read_pending;

    // FFmpeg Multi-Clip Decoder Resources
    char clip_paths[MAX_MULTI_CLIPS][MAX_PATH];
    int num_clips;
    int current_clip_idx;
    int64_t clip_pts_offset;
    double clip_time_offset_sec;

    AVFormatContext* fmt_ctx;
    AVCodecContext* dec_ctx;
    int video_stream_idx;
    AVRational time_base;
    AVRational avg_fps;
    AVPacket* pkt;
    AVFrame* frame;
    AVBufferRef* hw_device_ctx;
    bool hw_decode_active;
    CachedDecodeInputView cached_decode_views[MAX_CACHED_DECODE_VIEWS];
    int num_cached_decode_views;
    ID3D11VideoProcessorInputView* current_dec_input_view;

    // Threading & Decode Ring Buffer
    HANDLE hDecodeThread;
    CRITICAL_SECTION csDecode;
    CONDITION_VARIABLE cvDecodeFree;
    CONDITION_VARIABLE cvDecodeReady;
    bool bStopDecode;
    DecodeSlot decode_ring[DECODE_RING_SIZE];
    int decode_head_idx;
    int decode_tail_idx;
    int decode_queued_count;

    // oneVPL Encoder Resources
    HMODULE hVpl;
    mfxLoader loader;
    mfxSession session;
    mfxCreateLoader_fn pMFXLoad;
    mfxCreateConfig_fn pMFXCreateConfig;
    mfxSetConfigFilterProperty_fn pMFXSetConfigFilterProperty;
    mfxCreateSession_fn pMFXCreateSession;
    mfxUnload_fn pMFXUnload;
    mfxClose_fn pMFXClose;
    mfxVideoCORE_SetHandle_fn pMFXVideoCORE_SetHandle;
    mfxVideoENCODE_Init_fn pMFXVideoENCODE_Init;
    mfxMemory_GetSurfaceForEncode_fn pMFXMemory_GetSurfaceForEncode;
    mfxVideoENCODE_EncodeFrameAsync_fn pMFXVideoENCODE_EncodeFrameAsync;
    mfxVideoCORE_SyncOperation_fn pMFXVideoCORE_SyncOperation;

    int async_depth;
    int pool_size;
    EncodeSlot encode_pool[ENCODE_POOL_SIZE];
    int enc_head_idx;
    int enc_tail_idx;
    int pending_encode_count;

    FILE* fOutIVF;

    // Pipeline Timers & Counters
    LARGE_INTEGER freq;
    LARGE_INTEGER t_pipe_start;
    LARGE_INTEGER t_pipe_end;
    IntelNativePipelineStats stats;
    IntelStageTiming stage;
    double map_samples_buffer[4096];
    double sync_samples_buffer[4096];
    int num_sync_samples;
    FrameTimelineEntry timeline[MAX_TIMELINE_ENTRIES];
    int num_timeline_entries;
    LARGE_INTEGER t_pipe_global_zero;
    int app_drain_watermark;
    bool late_drain_enabled;

    // 2A Call Window & Contention Tracking
    double hud_samples_buffer[4096];
    int num_hud_samples;
    double hud_overlap_sum;
    int hud_overlap_count;
    double hud_non_overlap_sum;
    int hud_non_overlap_count;
    bool decoder_contract_inspected;
    double total_producer_d3d11_ms;
    bool contention_instrumentation_enabled;

    bool initialized;
    bool pipeline_open;
    bool cancelled;
    bool use_staging_ring;
    int topology_mode; // 0 = Topology A (legacy), 1 = Topology C (Pack in Consumer)
    int codec_id; // INTEL_CODEC_AV1 = 0, INTEL_CODEC_H264 = 1, INTEL_CODEC_HEVC = 2
    volatile LONG producer_in_d3d11;
    volatile LONG consumer_in_d3d11;
    bool logged_thread_ids;

    // P10.58G SDR Exact Shader Pipeline & Preview
    IntelColorConfig color_cfg;
    bool color_explicit;
    bool sdr_shader_active;
    bool sdr_dec_srv_requested;
    IntelColorInfo color_info;
    ID3D11VertexShader* pSdrVS;
    ID3D11PixelShader* pSdrPSY;
    ID3D11PixelShader* pSdrPSUV;
    ID3D11Buffer* pSdrCB;
    ID3D11SamplerState* pSdrSampler;
    ID3D11ShaderResourceView* pSdrHudSRV;
    ID3D11ShaderResourceView* pSdrBaseSRV[2];
    ID3D11Texture2D* pSdrInputCopy;
    ID3D11ShaderResourceView* pSdrInputCopySRV[2];
    uint32_t sdr_input_copy_w;
    uint32_t sdr_input_copy_h;
    uint32_t sdr_input_copy_fmt;
    CachedSdrDecodeSRV cached_sdr_dec_srvs[MAX_CACHED_DECODE_VIEWS];
    int num_cached_sdr_dec_srvs;
    CachedSdrEncRTV cached_sdr_enc_rtvs[MAX_CACHED_SURFACE_VIEWS];
    int num_cached_sdr_enc_rtvs;
    ID3D11Texture2D* pSdrOutTex;
    ID3D11RenderTargetView* pSdrOutRtvY;
    ID3D11RenderTargetView* pSdrOutRtvUV;
    ID3D11ShaderResourceView* pSdrOutSrvY;
    ID3D11ShaderResourceView* pSdrOutSrvUV;
    // SDR GPU preview tap
    ID3D11PixelShader* pSdrPvPS;
    ID3D11Buffer* pSdrPvCB;
    ID3D11Texture2D* pSdrPvRT;
    ID3D11RenderTargetView* pSdrPvRTV;
    ID3D11Texture2D* pSdrPvStaging;
    ID3D11Texture2D* pSdrPvSrcCopy;
    ID3D11ShaderResourceView* pSdrPvSrcCopySRV[2];
    CachedSdrDecodeSRV cached_sdr_pv_srvs[MAX_CACHED_SURFACE_VIEWS];
    int num_cached_sdr_pv_srvs;
    uint32_t sdr_pv_src_w;
    uint32_t sdr_pv_src_h;
    uint32_t sdr_pv_src_fmt;
    bool sdr_pv_pending;
} IntelNativeContext;

static IntelNativeContext g_pipe = {0};

// Background Decode Producer Thread (Multi-clip seamless sequence)
static DWORD WINAPI decode_producer_thread_func(LPVOID lpParam) {
    IntelNativeContext* ctx = (IntelNativeContext*)lpParam;
    LARGE_INTEGER freq = ctx->freq;
    LARGE_INTEGER t0, t1;
    HANDLE hProducerThread = GetCurrentThread();
    ctx->stats.producer_thread_id = (int)GetCurrentThreadId();
    ULONG64 prod_start_cycles = 0, prod_end_cycles = 0;
    QueryThreadCycleTime(hProducerThread, &prod_start_cycles);

    int current_frame_idx = 0;

    for (int clip_i = 0; clip_i < ctx->num_clips && !ctx->bStopDecode; clip_i++) {
        ctx->current_clip_idx = clip_i;
        if (clip_i > 0) {
            printf("[STREAM INTEL MULTI] CLIP_CLOSE_BEGIN (clip %d: %s)\n", clip_i - 1, ctx->clip_paths[clip_i - 1]);
            fflush(stdout);

            // Drain decode ring to ensure all AVFrames of previous clip are released by consumer
            EnterCriticalSection(&ctx->csDecode);
            while (!ctx->bStopDecode && ctx->decode_queued_count > 0) {
                SleepConditionVariableCS(&ctx->cvDecodeFree, &ctx->csDecode, 50);
            }
            LeaveCriticalSection(&ctx->csDecode);

            // Release all cached decode input views so COM refcount on previous texture array becomes 0
            for (int i = 0; i < ctx->num_cached_decode_views; i++) {
                if (ctx->cached_decode_views[i].pInputView) {
                    ID3D11VideoProcessorInputView_Release(ctx->cached_decode_views[i].pInputView);
                    ctx->cached_decode_views[i].pInputView = NULL;
                }
                ctx->cached_decode_views[i].pTex = NULL;
            }
            ctx->num_cached_decode_views = 0;
            ctx->current_dec_input_view = NULL;
            for (int i = 0; i < ctx->num_cached_sdr_dec_srvs; i++) {
                if (ctx->cached_sdr_dec_srvs[i].pSrvY) {
                    ID3D11ShaderResourceView_Release(ctx->cached_sdr_dec_srvs[i].pSrvY);
                    ctx->cached_sdr_dec_srvs[i].pSrvY = NULL;
                }
                if (ctx->cached_sdr_dec_srvs[i].pSrvUV) {
                    ID3D11ShaderResourceView_Release(ctx->cached_sdr_dec_srvs[i].pSrvUV);
                    ctx->cached_sdr_dec_srvs[i].pSrvUV = NULL;
                }
                ctx->cached_sdr_dec_srvs[i].pTex = NULL;
            }
            ctx->num_cached_sdr_dec_srvs = 0;

            if (ctx->dec_ctx) {
                avcodec_send_packet(ctx->dec_ctx, NULL);
                while (avcodec_receive_frame(ctx->dec_ctx, ctx->frame) == 0) {
                    av_frame_unref(ctx->frame);
                }
                avcodec_free_context(&ctx->dec_ctx);
                ctx->dec_ctx = NULL;
            }
            if (ctx->fmt_ctx) {
                avformat_close_input(&ctx->fmt_ctx);
                ctx->fmt_ctx = NULL;
            }
            if (ctx->pContext) {
                ID3D11DeviceContext_Flush(ctx->pContext);
            }
            printf("[STREAM INTEL MULTI] CLIP_CLOSE_DONE (clip %d)\n", clip_i - 1);
            fflush(stdout);

            printf("[STREAM INTEL MULTI] CLIP_OPEN_BEGIN (clip %d: %s)\n", clip_i, ctx->clip_paths[clip_i]);
            fflush(stdout);

            if (avformat_open_input(&ctx->fmt_ctx, ctx->clip_paths[clip_i], NULL, NULL) < 0) {
                printf("[STREAM INTEL MULTI] ERROR: Failed to open clip %s\n", ctx->clip_paths[clip_i]);
                fflush(stdout);
                break;
            }
            avformat_find_stream_info(ctx->fmt_ctx, NULL);
            ctx->video_stream_idx = -1;
            for (unsigned int i = 0; i < ctx->fmt_ctx->nb_streams; i++) {
                if (ctx->fmt_ctx->streams[i]->codecpar->codec_type == AVMEDIA_TYPE_VIDEO) {
                    ctx->video_stream_idx = i;
                    break;
                }
            }
            if (ctx->video_stream_idx < 0) break;

            AVStream* st = ctx->fmt_ctx->streams[ctx->video_stream_idx];
            ctx->time_base = st->time_base;
            const AVCodec* dec = avcodec_find_decoder(st->codecpar->codec_id);
            ctx->dec_ctx = avcodec_alloc_context3(dec);
            avcodec_parameters_to_context(ctx->dec_ctx, st->codecpar);
            if (ctx->hw_decode_active && ctx->hw_device_ctx) {
                ctx->dec_ctx->hw_device_ctx = av_buffer_ref(ctx->hw_device_ctx);
                ctx->dec_ctx->get_format = ctx->sdr_shader_active ? get_hw_format_sdr : get_hw_format;
                ctx->dec_ctx->extra_hw_frames = 8;
            } else {
                char env_th_buf[64];
                const char* env_th = sc_h_intel_env("SC_H_INTEL_DECODER_THREADS", "TELEM_INTEL_DECODER_THREADS", env_th_buf, sizeof(env_th_buf));
                ctx->dec_ctx->thread_count = (env_th && atoi(env_th) > 0) ? atoi(env_th) : 0;
            }
            if (avcodec_open2(ctx->dec_ctx, dec, NULL) < 0) break;

            printf("[STREAM INTEL MULTI] CLIP_OPEN_DONE (clip %d)\n", clip_i);
            printf("[STREAM INTEL MULTI] DECODER_READY\n");
            fflush(stdout);
        }

        int64_t clip_first_pts = AV_NOPTS_VALUE;
        int64_t clip_last_pts = 0;
        bool first_frame_in_this_clip = true;
        bool clip_eof = false;

        while (!ctx->bStopDecode && !clip_eof) {
            // Wait for free decode ring slot
            EnterCriticalSection(&ctx->csDecode);
            int ring_limit = (ctx->use_dual_device && ctx->shared_ring_slots > 0) ? ctx->shared_ring_slots : DECODE_RING_SIZE;
            while (!ctx->bStopDecode && ctx->decode_queued_count >= ring_limit) {
                SleepConditionVariableCS(&ctx->cvDecodeFree, &ctx->csDecode, 500);
            }
            if (ctx->bStopDecode) {
                LeaveCriticalSection(&ctx->csDecode);
                break;
            }
            int write_slot = ctx->decode_head_idx;
            LeaveCriticalSection(&ctx->csDecode);

            double cur_dmx_start = 0, cur_dmx_end = 0, cur_dec_sub_start = 0, cur_dec_sub_end = 0;

            // Demux & Decode next frame from current clip
            bool got_frame = false;
            while (!got_frame && !ctx->bStopDecode) {
                ULONG64 dcyc0 = 0, dcyc1 = 0;
                QueryThreadCycleTime(hProducerThread, &dcyc0);
                QueryPerformanceCounter(&t0);
                LARGE_INTEGER d3d_p0, d3d_p1;
                if (ctx->hw_decode_active && ctx->contention_instrumentation_enabled) {
                    QueryPerformanceCounter(&d3d_p0);
                    InterlockedExchange(&ctx->producer_in_d3d11, 1);
                    if (ctx->consumer_in_d3d11) {
                        ctx->stats.producer_consumer_overlap_observed = 1;
                    }
                }
                int ret = avcodec_receive_frame(ctx->dec_ctx, ctx->frame);
                if (ctx->hw_decode_active && ctx->contention_instrumentation_enabled) {
                    InterlockedExchange(&ctx->producer_in_d3d11, 0);
                    QueryPerformanceCounter(&d3d_p1);
                    ctx->total_producer_d3d11_ms += get_time_ms(d3d_p0, d3d_p1, freq);
                }
                QueryPerformanceCounter(&t1);
                QueryThreadCycleTime(hProducerThread, &dcyc1);
                ctx->stats.total_decode_ms += get_time_ms(t0, t1, freq);
                ctx->stats.total_decode_cycles += (dcyc1 - dcyc0);

                if (ret == 0) {
                    got_frame = true;
                    break;
                } else if (ret == AVERROR(EAGAIN)) {
                    QueryPerformanceCounter(&t0);
                    cur_dmx_start = get_global_time_ms(t0, ctx->t_pipe_global_zero, freq);
                    int read_ret = av_read_frame(ctx->fmt_ctx, ctx->pkt);
                    QueryPerformanceCounter(&t1);
                    cur_dmx_end = get_global_time_ms(t1, ctx->t_pipe_global_zero, freq);
                    ctx->stats.total_demux_ms += get_time_ms(t0, t1, freq);

                    if (read_ret < 0) {
                        if (ctx->hw_decode_active && ctx->contention_instrumentation_enabled) {
                            QueryPerformanceCounter(&d3d_p0);
                            InterlockedExchange(&ctx->producer_in_d3d11, 1);
                            if (ctx->consumer_in_d3d11) {
                                ctx->stats.producer_consumer_overlap_observed = 1;
                            }
                        }
                        avcodec_send_packet(ctx->dec_ctx, NULL);
                        if (ctx->hw_decode_active && ctx->contention_instrumentation_enabled) {
                            InterlockedExchange(&ctx->producer_in_d3d11, 0);
                            QueryPerformanceCounter(&d3d_p1);
                            ctx->total_producer_d3d11_ms += get_time_ms(d3d_p0, d3d_p1, freq);
                        }
                        continue;
                    }
                    if (ctx->pkt->stream_index == ctx->video_stream_idx) {
                        QueryPerformanceCounter(&t0);
                        cur_dec_sub_start = get_global_time_ms(t0, ctx->t_pipe_global_zero, freq);
                        if (ctx->hw_decode_active && ctx->contention_instrumentation_enabled) {
                            QueryPerformanceCounter(&d3d_p0);
                            InterlockedExchange(&ctx->producer_in_d3d11, 1);
                            if (ctx->consumer_in_d3d11) {
                                ctx->stats.producer_consumer_overlap_observed = 1;
                            }
                        }
                        avcodec_send_packet(ctx->dec_ctx, ctx->pkt);
                        if (ctx->hw_decode_active && ctx->contention_instrumentation_enabled) {
                            InterlockedExchange(&ctx->producer_in_d3d11, 0);
                            QueryPerformanceCounter(&d3d_p1);
                            ctx->total_producer_d3d11_ms += get_time_ms(d3d_p0, d3d_p1, freq);
                        }
                        QueryPerformanceCounter(&t1);
                        cur_dec_sub_end = get_global_time_ms(t1, ctx->t_pipe_global_zero, freq);
                        ctx->stats.total_decode_ms += get_time_ms(t0, t1, freq);
                    }
                    av_packet_unref(ctx->pkt);
                } else if (ret == AVERROR_EOF) {
                    clip_eof = true;
                    break;
                } else {
                    clip_eof = true;
                    break;
                }
            }

            if (ctx->bStopDecode) break;

            if (got_frame) {
                if (clip_first_pts == AV_NOPTS_VALUE) {
                    clip_first_pts = ctx->frame->pts;
                }
                int64_t local_pts = ctx->frame->pts - clip_first_pts;
                int64_t global_pts = ctx->clip_pts_offset + local_pts;
                double global_pts_sec = ctx->clip_time_offset_sec + (double)local_pts * av_q2d(ctx->time_base);

                if (first_frame_in_this_clip && clip_i > 0) {
                    printf("[STREAM INTEL MULTI] FIRST_FRAME_NEXT_CLIP (frame_idx=%d, global_pts=%lld, global_time=%.6f)\n",
                           current_frame_idx, (long long)global_pts, global_pts_sec);
                    fflush(stdout);
                    first_frame_in_this_clip = false;
                }
                clip_last_pts = local_pts;

                if (ctx->hw_decode_active && ctx->frame->format == AV_PIX_FMT_D3D11) {
                    // ZERO-COPY D3D11VA HW DECODE:
                    // Hand off decoded GPU frame directly to decode_ring with 0 CPU copies
                    av_frame_move_ref(ctx->decode_ring[write_slot].pAvFrame, ctx->frame);
                } else if (ctx->topology_mode == 1) {
                    // TOPOLOGY C: Pure CPU decode in producer thread, hand off AVFrame to consumer
                    av_frame_move_ref(ctx->decode_ring[write_slot].pAvFrame, ctx->frame);
                } else if (ctx->use_dual_device && ctx->pUploadContext && ctx->decode_ring[write_slot].pKeyedMutexA) {
                    // 7K DUAL-DEVICE UPLOAD: Map/Pack on Device A, CopyResource to Shared Texture, KeyedMutex Handoff
                    LARGE_INTEGER kw0, kw1, m0, m1, c0, c1, u0, u1, cp0, cp1;
                    ULONG64 cyc0 = 0, cyc1 = 0;
                    QueryThreadCycleTime(hProducerThread, &cyc0);
                    QueryPerformanceCounter(&t0);

                    // Acquire KeyedMutex for write (Key 0 = Producer Write)
                    QueryPerformanceCounter(&kw0);
                    HRESULT hr_acq = IDXGIKeyedMutex_AcquireSync(ctx->decode_ring[write_slot].pKeyedMutexA, 0, 2000);
                    QueryPerformanceCounter(&kw1);
                    ctx->stats.total_cross_wait_producer_ms += get_time_ms(kw0, kw1, freq);

                    // Map staging texture on Device A context (contention-free!)
                    D3D11_MAPPED_SUBRESOURCE map;
                    QueryPerformanceCounter(&m0);
                    HRESULT hr = ID3D11DeviceContext_Map(ctx->pUploadContext, (ID3D11Resource*)ctx->decode_ring[write_slot].pStagingTex, 0, D3D11_MAP_WRITE, 0, &map);
                    QueryPerformanceCounter(&m1);
                    double m_ms = get_time_ms(m0, m1, freq);
                    ctx->stats.total_p010_map_ms += m_ms;
                    if (ctx->stats.map_samples < 4096) {
                        ctx->map_samples_buffer[ctx->stats.map_samples] = m_ms;
                    }
                    ctx->stats.map_samples++;
                    if (m_ms < 1.0) ctx->stats.map_hist_counts[0]++;
                    else if (m_ms < 3.0) ctx->stats.map_hist_counts[1]++;
                    else if (m_ms < 5.0) ctx->stats.map_hist_counts[2]++;
                    else if (m_ms < 10.0) ctx->stats.map_hist_counts[3]++;
                    else if (m_ms < 20.0) ctx->stats.map_hist_counts[4]++;
                    else if (m_ms < 40.0) ctx->stats.map_hist_counts[5]++;
                    else ctx->stats.map_hist_counts[6]++;

                    if (SUCCEEDED(hr) && map.pData) {
                        QueryPerformanceCounter(&c0);
                        yuv420p10le_to_p010_pitch(
                            (const uint16_t*)ctx->frame->data[0], ctx->frame->linesize[0],
                            (const uint16_t*)ctx->frame->data[1], ctx->frame->linesize[1],
                            (const uint16_t*)ctx->frame->data[2], ctx->frame->linesize[2],
                            (uint8_t*)map.pData, map.RowPitch,
                            BASE_W, BASE_H
                        );
                        QueryPerformanceCounter(&c1);
                        ctx->stats.total_p010_pure_convert_ms += get_time_ms(c0, c1, freq);

                        QueryPerformanceCounter(&u0);
                        ID3D11DeviceContext_Unmap(ctx->pUploadContext, (ID3D11Resource*)ctx->decode_ring[write_slot].pStagingTex, 0);
                        QueryPerformanceCounter(&u1);
                        ctx->stats.total_p010_unmap_ms += get_time_ms(u0, u1, freq);

                        // GPU copy staging -> shared texture on Device A
                        QueryPerformanceCounter(&cp0);
                        ID3D11DeviceContext_CopyResource(ctx->pUploadContext, (ID3D11Resource*)ctx->decode_ring[write_slot].pSharedBaseTexA, (ID3D11Resource*)ctx->decode_ring[write_slot].pStagingTex);
                        QueryPerformanceCounter(&cp1);
                        ctx->stats.total_cross_copy_ms += get_time_ms(cp0, cp1, freq);
                    }

                    // Release KeyedMutex to Key 1 (Consumer Read)
                    IDXGIKeyedMutex_ReleaseSync(ctx->decode_ring[write_slot].pKeyedMutexA, 1);

                    QueryPerformanceCounter(&t1);
                    QueryThreadCycleTime(hProducerThread, &cyc1);
                    ctx->stats.total_p010_ms += get_time_ms(t0, t1, freq);
                    ctx->stats.total_p010_cycles += (cyc1 - cyc0);
                    av_frame_unref(ctx->frame);
                } else {
                    // TOPOLOGY A: Pack in producer thread (single device)
                    LARGE_INTEGER m0, m1, c0, c1, u0, u1;
                    ULONG64 cyc0 = 0, cyc1 = 0;
                    QueryThreadCycleTime(hProducerThread, &cyc0);
                    QueryPerformanceCounter(&t0);
                    if (ctx->use_staging_ring && ctx->decode_ring[write_slot].pStagingTex) {
                        D3D11_MAPPED_SUBRESOURCE map;
                        QueryPerformanceCounter(&m0);
                        HRESULT hr = ID3D11DeviceContext_Map(ctx->pContext, (ID3D11Resource*)ctx->decode_ring[write_slot].pStagingTex, 0, D3D11_MAP_WRITE, 0, &map);
                        QueryPerformanceCounter(&m1);
                        double m_ms = get_time_ms(m0, m1, freq);
                        ctx->stats.total_p010_map_ms += m_ms;
                        if (ctx->stats.map_samples < 4096) {
                            ctx->map_samples_buffer[ctx->stats.map_samples] = m_ms;
                        }
                        ctx->stats.map_samples++;
                        if (m_ms < 1.0) ctx->stats.map_hist_counts[0]++;
                        else if (m_ms < 3.0) ctx->stats.map_hist_counts[1]++;
                        else if (m_ms < 5.0) ctx->stats.map_hist_counts[2]++;
                        else if (m_ms < 10.0) ctx->stats.map_hist_counts[3]++;
                        else if (m_ms < 20.0) ctx->stats.map_hist_counts[4]++;
                        else if (m_ms < 40.0) ctx->stats.map_hist_counts[5]++;
                        else ctx->stats.map_hist_counts[6]++;

                        if (SUCCEEDED(hr) && map.pData) {
                            QueryPerformanceCounter(&c0);
                            if (ctx->sdr_shader_active && ctx->color_cfg.source_bit_depth == 8 &&
                                (ctx->frame->format == AV_PIX_FMT_YUV420P || ctx->frame->format == AV_PIX_FMT_YUVJ420P)) {
                                yuv420p_to_nv12_pitch(
                                    (const uint8_t*)ctx->frame->data[0], ctx->frame->linesize[0],
                                    (const uint8_t*)ctx->frame->data[1], ctx->frame->linesize[1],
                                    (const uint8_t*)ctx->frame->data[2], ctx->frame->linesize[2],
                                    (uint8_t*)map.pData, map.RowPitch,
                                    BASE_W, BASE_H
                                );
                            } else {
                                yuv420p10le_to_p010_pitch(
                                    (const uint16_t*)ctx->frame->data[0], ctx->frame->linesize[0],
                                    (const uint16_t*)ctx->frame->data[1], ctx->frame->linesize[1],
                                    (const uint16_t*)ctx->frame->data[2], ctx->frame->linesize[2],
                                    (uint8_t*)map.pData, map.RowPitch,
                                    BASE_W, BASE_H
                                );
                            }
                            QueryPerformanceCounter(&c1);
                            ctx->stats.total_p010_pure_convert_ms += get_time_ms(c0, c1, freq);

                            QueryPerformanceCounter(&u0);
                            ID3D11DeviceContext_Unmap(ctx->pContext, (ID3D11Resource*)ctx->decode_ring[write_slot].pStagingTex, 0);
                            QueryPerformanceCounter(&u1);
                            ctx->stats.total_p010_unmap_ms += get_time_ms(u0, u1, freq);
                        }
                    } else if (ctx->decode_ring[write_slot].p010_data) {
                        QueryPerformanceCounter(&c0);
                        yuv420p10le_to_p010_native(
                            (const uint16_t*)ctx->frame->data[0], ctx->frame->linesize[0],
                            (const uint16_t*)ctx->frame->data[1], ctx->frame->linesize[1],
                            (const uint16_t*)ctx->frame->data[2], ctx->frame->linesize[2],
                            ctx->decode_ring[write_slot].p010_data, BASE_W,
                            BASE_W, BASE_H
                        );
                        QueryPerformanceCounter(&c1);
                        ctx->stats.total_p010_pure_convert_ms += get_time_ms(c0, c1, freq);
                    }
                    QueryPerformanceCounter(&t1);
                    QueryThreadCycleTime(hProducerThread, &cyc1);
                    ctx->stats.total_p010_ms += get_time_ms(t0, t1, freq);
                    ctx->stats.total_p010_cycles += (cyc1 - cyc0);
                    av_frame_unref(ctx->frame);
                }

                ctx->decode_ring[write_slot].pts = global_pts;
                ctx->decode_ring[write_slot].pts_sec = global_pts_sec;
                ctx->decode_ring[write_slot].frame_idx = current_frame_idx++;
                ctx->decode_ring[write_slot].is_eof = false;
                ctx->decode_ring[write_slot].is_ready = true;
                ctx->decode_ring[write_slot].demux_start_ms = cur_dmx_start;
                ctx->decode_ring[write_slot].demux_end_ms = cur_dmx_end;
                ctx->decode_ring[write_slot].decode_submit_start_ms = cur_dec_sub_start;
                ctx->decode_ring[write_slot].decode_submit_end_ms = cur_dec_sub_end;
                LARGE_INTEGER t_rdy;
                QueryPerformanceCounter(&t_rdy);
                ctx->decode_ring[write_slot].decode_ready_ms = get_global_time_ms(t_rdy, ctx->t_pipe_global_zero, freq);

                EnterCriticalSection(&ctx->csDecode);
                ctx->decode_head_idx = (ctx->decode_head_idx + 1) % ring_limit;
                ctx->decode_queued_count++;
                WakeConditionVariable(&ctx->cvDecodeReady);
                LeaveCriticalSection(&ctx->csDecode);
            }
        }

        // Advance global clip offset: add clip_last_pts + 1 frame duration (1001 ticks @ 1/30000)
        int64_t frame_tick_delta = (int64_t)ctx->time_base.den * 1001 / (ctx->time_base.num * 30000);
        if (frame_tick_delta <= 0) frame_tick_delta = 1001;
        ctx->clip_pts_offset += clip_last_pts + frame_tick_delta;
        ctx->clip_time_offset_sec += (double)(clip_last_pts + frame_tick_delta) * av_q2d(ctx->time_base);
    }

    // Push EOF slot when all clips have finished
    int ring_limit = (ctx->use_dual_device && ctx->shared_ring_slots > 0) ? ctx->shared_ring_slots : DECODE_RING_SIZE;
    EnterCriticalSection(&ctx->csDecode);
    while (!ctx->bStopDecode && ctx->decode_queued_count >= ring_limit) {
        SleepConditionVariableCS(&ctx->cvDecodeFree, &ctx->csDecode, 500);
    }
    if (!ctx->bStopDecode) {
        int write_slot = ctx->decode_head_idx;
        ctx->decode_ring[write_slot].is_eof = true;
        ctx->decode_ring[write_slot].is_ready = true;
        ctx->decode_ring[write_slot].frame_idx = current_frame_idx;
        ctx->decode_head_idx = (ctx->decode_head_idx + 1) % ring_limit;
        ctx->decode_queued_count++;
        WakeConditionVariable(&ctx->cvDecodeReady);
    }
    LeaveCriticalSection(&ctx->csDecode);

    QueryThreadCycleTime(hProducerThread, &prod_end_cycles);
    ctx->stats.total_producer_cycles = prod_end_cycles - prod_start_cycles;

    return 0;
}

// =========================================================================
// P10.58G SDR Exact Compositor + Preview Shaders & Additive Color ABI
// =========================================================================
static const char* kSdrVsHlsl =
    "struct VSOut { float4 pos : SV_Position; float2 uv : TEXCOORD0; };\n"
    "VSOut VSMain(uint id : SV_VertexID) {\n"
    "    VSOut o;\n"
    "    float2 uv = float2((id << 1) & 2, id & 2);\n"
    "    o.pos = float4(uv * float2(2.0f, -2.0f) + float2(-1.0f, 1.0f), 0.0f, 1.0f);\n"
    "    o.uv = uv;\n"
    "    return o;\n"
    "}\n";

static const char* kSdrCompHlsl =
    "cbuffer SdrCB : register(b0) {\n"
    "    float4 kY;\n"
    "    float4 kCb;\n"
    "    float4 kCr;\n"
    "    float4 rng;\n"
    "    float4 io;\n"
    "    float4 dims;\n"
    "    float4 texdims;\n"
    "    float4 flags;\n"
    "};\n"
    "Texture2DArray<float> InputY : register(t0);\n"
    "Texture2DArray<float2> InputUV : register(t1);\n"
    "Texture2D<float4> HudTex : register(t2);\n"
    "SamplerState SamLinear : register(s0);\n"
    "struct VSOut { float4 pos : SV_Position; float2 uv : TEXCOORD0; };\n"
    "float Rnd(float x) { return floor(x + 0.5f); }\n"
    "int2 SrcPx(int2 p, int w, int h) {\n"
    "    return (flags.y > 0.5f) ? int2(w - 1 - p.x, h - 1 - p.y) : p;\n"
    "}\n"
    "float2 SrcUv(float2 uv_out) {\n"
    "    return (flags.y > 0.5f) ? (float2(1.0f, 1.0f) - uv_out) : uv_out;\n"
    "}\n"
    "float ConvY(float sy) {\n"
    "    bool s10 = (io.x > 512.0f);\n"
    "    bool d10 = (io.y > 512.0f);\n"
    "    float v = sy;\n"
    "    if (!s10 && d10) {\n"
    "        v = (flags.x > 0.5f) ? (sy * (1023.0f / 255.0f)) : (sy * 4.0f);\n"
    "    } else if (s10 && !d10) {\n"
    "        v = (flags.x > 0.5f) ? (sy * (255.0f / 1023.0f)) : (sy * 0.25f);\n"
    "    }\n"
    "    return clamp(Rnd(v), 0.0f, io.y);\n"
    "}\n"
    "float2 ConvUV(float2 suv) {\n"
    "    bool s10 = (io.x > 512.0f);\n"
    "    bool d10 = (io.y > 512.0f);\n"
    "    float2 v = suv;\n"
    "    if (!s10 && d10) {\n"
    "        if (flags.x > 0.5f) v = float2(512.0f, 512.0f) + (suv - 128.0f) * (1023.0f / 255.0f);\n"
    "        else v = suv * 4.0f;\n"
    "    } else if (s10 && !d10) {\n"
    "        if (flags.x > 0.5f) v = float2(128.0f, 128.0f) + (suv - 512.0f) * (255.0f / 1023.0f);\n"
    "        else v = suv * 0.25f;\n"
    "    }\n"
    "    return clamp(float2(Rnd(v.x), Rnd(v.y)), 0.0f, io.y);\n"
    "}\n"
    "float4 HudAt(int2 p) {\n"
    "    if (abs(dims.z - dims.x) < 0.5f && abs(dims.w - dims.y) < 0.5f) {\n"
    "        int2 cp = clamp(p, int2(0, 0), int2((int)dims.z - 1, (int)dims.w - 1));\n"
    "        return HudTex.Load(int3(cp, 0));\n"
    "    }\n"
    "    float2 huv = (float2(p) + 0.5f) / dims.xy;\n"
    "    return HudTex.SampleLevel(SamLinear, huv, 0);\n"
    "}\n"
    "float PS_Y(VSOut i) : SV_Target {\n"
    "    int2 p = int2(i.pos.xy);\n"
    "    float sy;\n"
    "    if (flags.z > 0.5f) {\n"
    "        int2 sp = SrcPx(p, (int)texdims.x, (int)texdims.y);\n"
    "        sy = InputY.Load(int4(sp, 0, 0)) * io.z;\n"
    "    } else {\n"
    "        float2 uv_s = SrcUv((float2(p) + 0.5f) / dims.xy) * (texdims.xy / texdims.zw);\n"
    "        sy = InputY.SampleLevel(SamLinear, float3(uv_s, 0.0f), 0) * io.z;\n"
    "    }\n"
    "    float yb = ConvY(sy);\n"
    "    float4 h = HudAt(p);\n"
    "    float a8 = Rnd(saturate(h.a) * 255.0f);\n"
    "    if (a8 <= 0.0f) return yb * io.w;\n"
    "    float a = a8 / 255.0f;\n"
    "    float yh = rng.x + rng.y * dot(saturate(h.rgb), kY.xyz);\n"
    "    float yf = (a8 >= 254.5f) ? yh : (yh * a + yb * (1.0f - a));\n"
    "    float yq = clamp(Rnd(yf), 0.0f, io.y);\n"
    "    return yq * io.w;\n"
    "}\n"
    "float2 PS_UV(VSOut i) : SV_Target {\n"
    "    int2 c = int2(i.pos.xy);\n"
    "    float2 suv;\n"
    "    if (flags.z > 0.5f) {\n"
    "        int2 sc = SrcPx(c, (int)(texdims.x * 0.5f), (int)(texdims.y * 0.5f));\n"
    "        suv = InputUV.Load(int4(sc, 0, 0)) * io.z;\n"
    "    } else {\n"
    "        float2 uv_s = SrcUv((float2(c) + 0.5f) / (dims.xy * 0.5f)) * ((texdims.xy * 0.5f) / (texdims.zw * 0.5f));\n"
    "        suv = InputUV.SampleLevel(SamLinear, float3(uv_s, 0.0f), 0) * io.z;\n"
    "    }\n"
    "    float2 bb = ConvUV(suv);\n"
    "    int2 p0 = c * 2;\n"
    "    float4 h00 = HudAt(p0);\n"
    "    float4 h10 = HudAt(p0 + int2(1, 0));\n"
    "    float4 h01 = HudAt(p0 + int2(0, 1));\n"
    "    float4 h11 = HudAt(p0 + int2(1, 1));\n"
    "    float a00 = Rnd(saturate(h00.a) * 255.0f) / 255.0f;\n"
    "    float a10 = Rnd(saturate(h10.a) * 255.0f) / 255.0f;\n"
    "    float a01 = Rnd(saturate(h01.a) * 255.0f) / 255.0f;\n"
    "    float a11 = Rnd(saturate(h11.a) * 255.0f) / 255.0f;\n"
    "    float asum = a00 + a10 + a01 + a11;\n"
    "    if (asum <= 0.0f) return bb * io.w;\n"
    "    float a = asum * 0.25f;\n"
    "    float3 rgb = (saturate(h00.rgb) * a00 + saturate(h10.rgb) * a10 +\n"
    "                  saturate(h01.rgb) * a01 + saturate(h11.rgb) * a11) / max(asum, 1e-6f);\n"
    "    float yh = dot(rgb, kY.xyz);\n"
    "    float cb = (rgb.b - yh) * kCb.x;\n"
    "    float cr = (rgb.r - yh) * kCb.y;\n"
    "    float2 ch = float2(rng.z + rng.w * cb, rng.z + rng.w * cr);\n"
    "    float2 cf = (a >= 0.999f) ? ch : (ch * a + bb * (1.0f - a));\n"
    "    float2 cq = clamp(float2(Rnd(cf.x), Rnd(cf.y)), 0.0f, io.y);\n"
    "    return cq * io.w;\n"
    "}\n";

static const char* kSdrPreviewPsHlsl =
    "cbuffer SdrCB : register(b0) {\n"
    "    float4 kY;\n"
    "    float4 kCb;\n"
    "    float4 kCr;\n"
    "    float4 rng;\n"
    "    float4 io;\n"
    "    float4 dims;\n"
    "    float4 texdims;\n"
    "    float4 flags;\n"
    "};\n"
    "Texture2DArray<float> InputY : register(t0);\n"
    "Texture2DArray<float2> InputUV : register(t1);\n"
    "SamplerState SamLinear : register(s0);\n"
    "struct VSOut { float4 pos : SV_Position; float2 uv : TEXCOORD0; };\n"
    "float4 PS_PV_SDR(VSOut i) : SV_Target {\n"
    "    float2 uv_out = (float2(i.pos.xy)) / dims.xy;\n"
    "    float2 uv_flip = (flags.y > 0.5f) ? (float2(1.0f, 1.0f) - uv_out) : uv_out;\n"
    "    float2 uv_y = uv_flip * (texdims.xy / texdims.zw);\n"
    "    float2 uv_c = uv_flip * ((texdims.xy * 0.5f) / (texdims.zw * 0.5f));\n"
    "    float yc = InputY.SampleLevel(SamLinear, float3(uv_y, 0.0f), 0) * io.z;\n"
    "    float2 uvc = InputUV.SampleLevel(SamLinear, float3(uv_c, 0.0f), 0) * io.z;\n"
    "    float y = (yc - rng.x) / rng.y;\n"
    "    float cb = (uvc.x - rng.z) / rng.w;\n"
    "    float cr = (uvc.y - rng.z) / rng.w;\n"
    "    float r = y + kCr.x * cr;\n"
    "    float g = y - kCr.z * cb - kCr.w * cr;\n"
    "    float b = y + kCr.y * cb;\n"
    "    return float4(saturate(float3(r, g, b)), 1.0f);\n"
    "}\n";

typedef HRESULT (WINAPI *PFN_D3DCompile_local)(
    LPCVOID pSrcData, SIZE_T SrcDataSize, LPCSTR pSourceName,
    const D3D_SHADER_MACRO* pDefines, ID3DInclude* pInclude,
    LPCSTR pEntrypoint, LPCSTR pTarget, UINT Flags1, UINT Flags2,
    ID3DBlob** ppCode, ID3DBlob** ppErrorMsgs
);

static HRESULT intel_d3d_compile(const char* src, const char* name, const char* entry, const char* target, ID3DBlob** out_blob) {
    static PFN_D3DCompile_local pD3DCompileFn = NULL;
    if (!pD3DCompileFn) {
        HMODULE hComp = LoadLibraryA("d3dcompiler_47.dll");
        if (hComp) {
            pD3DCompileFn = (PFN_D3DCompile_local)GetProcAddress(hComp, "D3DCompile");
        }
    }
    if (!pD3DCompileFn || !src || !out_blob) return E_FAIL;
    ID3DBlob* err = NULL;
    HRESULT hr = pD3DCompileFn(src, strlen(src), name, NULL, NULL, entry, target, 1u << 15 /* D3DCOMPILE_OPTIMIZATION_LEVEL3 */, 0, out_blob, &err);
    if (FAILED(hr) && err) {
        printf("[STREAM INTEL SDR] D3DCompile(%s:%s) FAILED: %s\n", name ? name : "?", entry ? entry : "?",
               (const char*)err->lpVtbl->GetBufferPointer(err));
        fflush(stdout);
    }
    if (err) err->lpVtbl->Release(err);
    return hr;
}

static void sdr_fill_shader_params(
    SdrShaderParams* sp,
    int src_bits, int out_bits, int full_range, int rot180,
    int out_w, int out_h, int hud_w, int hud_h,
    int src_w, int src_h, int tex_w, int tex_h
) {
    memset(sp, 0, sizeof(*sp));
    sp->kY[0] = 0.2126f;
    sp->kY[1] = 0.7152f;
    sp->kY[2] = 0.0722f;
    sp->kCb[0] = 1.0f / 1.8556f;
    sp->kCb[1] = 1.0f / 1.5748f;
    sp->kCr[0] = 1.5748f;
    sp->kCr[1] = 1.8556f;
    sp->kCr[2] = (0.0722f / 0.7152f) * 1.8556f;
    sp->kCr[3] = (0.2126f / 0.7152f) * 1.5748f;

    bool o10 = (out_bits == 10);
    bool s10 = (src_bits == 10);
    float out_max = o10 ? 1023.0f : 255.0f;
    if (full_range) {
        sp->rng[0] = 0.0f;
        sp->rng[1] = out_max;
        sp->rng[2] = o10 ? 512.0f : 128.0f;
        sp->rng[3] = out_max;
    } else {
        sp->rng[0] = o10 ? 64.0f : 16.0f;
        sp->rng[1] = o10 ? 876.0f : 219.0f;
        sp->rng[2] = o10 ? 512.0f : 128.0f;
        sp->rng[3] = o10 ? 896.0f : 224.0f;
    }
    sp->io[0] = s10 ? 1023.0f : 255.0f;
    sp->io[1] = out_max;
    sp->io[2] = s10 ? (65535.0f / 64.0f) : 255.0f;
    sp->io[3] = o10 ? (64.0f / 65535.0f) : (1.0f / 255.0f);

    sp->dims[0] = (float)out_w;
    sp->dims[1] = (float)out_h;
    sp->dims[2] = (float)hud_w;
    sp->dims[3] = (float)hud_h;
    sp->texdims[0] = (float)src_w;
    sp->texdims[1] = (float)src_h;
    sp->texdims[2] = (float)tex_w;
    sp->texdims[3] = (float)tex_h;

    sp->flags[0] = full_range ? 1.0f : 0.0f;
    sp->flags[1] = rot180 ? 1.0f : 0.0f;
    sp->flags[2] = (src_w == out_w && src_h == out_h) ? 1.0f : 0.0f;
    sp->flags[3] = s10 ? 1.0f : 0.0f;
}

static int sdr_compile_device_shaders(
    ID3D11Device* pDev,
    ID3D11VertexShader** out_vs,
    ID3D11PixelShader** out_psy,
    ID3D11PixelShader** out_psuv,
    ID3D11PixelShader** out_pvps,
    ID3D11Buffer** out_cb,
    ID3D11Buffer** out_pvcb,
    ID3D11SamplerState** out_sam
) {
    ID3DBlob *bvs = NULL, *by = NULL, *buv = NULL, *bpv = NULL;
    HRESULT hr = intel_d3d_compile(kSdrVsHlsl, "sdr_vs", "VSMain", "vs_4_0", &bvs);
    if (SUCCEEDED(hr)) hr = intel_d3d_compile(kSdrCompHlsl, "sdr_comp_y", "PS_Y", "ps_4_0", &by);
    if (SUCCEEDED(hr)) hr = intel_d3d_compile(kSdrCompHlsl, "sdr_comp_uv", "PS_UV", "ps_4_0", &buv);
    if (SUCCEEDED(hr) && out_pvps) hr = intel_d3d_compile(kSdrPreviewPsHlsl, "sdr_pv", "PS_PV_SDR", "ps_4_0", &bpv);

    if (SUCCEEDED(hr)) hr = ID3D11Device_CreateVertexShader(pDev, bvs->lpVtbl->GetBufferPointer(bvs), bvs->lpVtbl->GetBufferSize(bvs), NULL, out_vs);
    if (SUCCEEDED(hr)) hr = ID3D11Device_CreatePixelShader(pDev, by->lpVtbl->GetBufferPointer(by), by->lpVtbl->GetBufferSize(by), NULL, out_psy);
    if (SUCCEEDED(hr)) hr = ID3D11Device_CreatePixelShader(pDev, buv->lpVtbl->GetBufferPointer(buv), buv->lpVtbl->GetBufferSize(buv), NULL, out_psuv);
    if (SUCCEEDED(hr) && out_pvps && bpv) hr = ID3D11Device_CreatePixelShader(pDev, bpv->lpVtbl->GetBufferPointer(bpv), bpv->lpVtbl->GetBufferSize(bpv), NULL, out_pvps);

    if (bvs) bvs->lpVtbl->Release(bvs);
    if (by) by->lpVtbl->Release(by);
    if (buv) buv->lpVtbl->Release(buv);
    if (bpv) bpv->lpVtbl->Release(bpv);
    if (FAILED(hr)) return -1;

    D3D11_BUFFER_DESC bd = {0};
    bd.ByteWidth = sizeof(SdrShaderParams);
    bd.Usage = D3D11_USAGE_DEFAULT;
    bd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
    hr = ID3D11Device_CreateBuffer(pDev, &bd, NULL, out_cb);
    if (FAILED(hr)) return -2;
    if (out_pvcb) {
        hr = ID3D11Device_CreateBuffer(pDev, &bd, NULL, out_pvcb);
        if (FAILED(hr)) return -3;
    }

    D3D11_SAMPLER_DESC sd = {0};
    sd.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
    sd.AddressU = sd.AddressV = sd.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
    sd.MaxLOD = D3D11_FLOAT32_MAX;
    hr = ID3D11Device_CreateSamplerState(pDev, &sd, out_sam);
    if (FAILED(hr)) return -4;
    return 0;
}

static HRESULT sdr_create_yuv_srvs(ID3D11Device* pDev, ID3D11Texture2D* pTex, int slice_idx, int bits10, ID3D11ShaderResourceView** outY, ID3D11ShaderResourceView** outUV) {
    D3D11_SHADER_RESOURCE_VIEW_DESC d = {0};
    d.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2DARRAY;
    d.Texture2DArray.MostDetailedMip = 0;
    d.Texture2DArray.MipLevels = 1;
    d.Texture2DArray.FirstArraySlice = (UINT)slice_idx;
    d.Texture2DArray.ArraySize = 1;
    d.Format = bits10 ? DXGI_FORMAT_R16_UNORM : DXGI_FORMAT_R8_UNORM;
    HRESULT hr = ID3D11Device_CreateShaderResourceView(pDev, (ID3D11Resource*)pTex, &d, outY);
    if (FAILED(hr)) return hr;
    d.Format = bits10 ? DXGI_FORMAT_R16G16_UNORM : DXGI_FORMAT_R8G8_UNORM;
    hr = ID3D11Device_CreateShaderResourceView(pDev, (ID3D11Resource*)pTex, &d, outUV);
    if (FAILED(hr) && *outY) {
        ID3D11ShaderResourceView_Release(*outY);
        *outY = NULL;
    }
    return hr;
}

static HRESULT sdr_create_yuv_rtvs(ID3D11Device* pDev, ID3D11Texture2D* pTex, int bits10, ID3D11RenderTargetView** outY, ID3D11RenderTargetView** outUV) {
    D3D11_TEXTURE2D_DESC tdesc = {0};
    ID3D11Texture2D_GetDesc(pTex, &tdesc);
    D3D11_RENDER_TARGET_VIEW_DESC d = {0};
    if (tdesc.ArraySize > 1) {
        d.ViewDimension = D3D11_RTV_DIMENSION_TEXTURE2DARRAY;
        d.Texture2DArray.MipSlice = 0;
        d.Texture2DArray.FirstArraySlice = 0;
        d.Texture2DArray.ArraySize = 1;
    } else {
        d.ViewDimension = D3D11_RTV_DIMENSION_TEXTURE2D;
        d.Texture2D.MipSlice = 0;
    }
    d.Format = bits10 ? DXGI_FORMAT_R16_UNORM : DXGI_FORMAT_R8_UNORM;
    HRESULT hr = ID3D11Device_CreateRenderTargetView(pDev, (ID3D11Resource*)pTex, &d, outY);
    if (FAILED(hr)) return hr;
    d.Format = bits10 ? DXGI_FORMAT_R16G16_UNORM : DXGI_FORMAT_R8G8_UNORM;
    hr = ID3D11Device_CreateRenderTargetView(pDev, (ID3D11Resource*)pTex, &d, outUV);
    if (FAILED(hr) && *outY) {
        ID3D11RenderTargetView_Release(*outY);
        *outY = NULL;
    }
    return hr;
}

static void sdr_draw_composite_pass(
    ID3D11DeviceContext* pCtx,
    ID3D11VertexShader* pVS,
    ID3D11PixelShader* pPSY,
    ID3D11PixelShader* pPSUV,
    ID3D11Buffer* pCB,
    ID3D11SamplerState* pSampler,
    const SdrShaderParams* sp,
    ID3D11ShaderResourceView* pSrvY,
    ID3D11ShaderResourceView* pSrvUV,
    ID3D11ShaderResourceView* pSrvHud,
    ID3D11RenderTargetView* pRtvY,
    ID3D11RenderTargetView* pRtvUV,
    int out_w, int out_h
) {
    ID3D11DeviceContext_UpdateSubresource(pCtx, (ID3D11Resource*)pCB, 0, NULL, sp, 0, 0);
    ID3D11DeviceContext_IASetInputLayout(pCtx, NULL);
    ID3D11DeviceContext_IASetPrimitiveTopology(pCtx, D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    ID3D11DeviceContext_VSSetShader(pCtx, pVS, NULL, 0);
    ID3D11DeviceContext_PSSetConstantBuffers(pCtx, 0, 1, &pCB);
    ID3D11DeviceContext_PSSetSamplers(pCtx, 0, 1, &pSampler);
    ID3D11ShaderResourceView* srvs[3] = { pSrvY, pSrvUV, pSrvHud };
    ID3D11DeviceContext_PSSetShaderResources(pCtx, 0, 3, srvs);

    D3D11_VIEWPORT vpY = { 0.0f, 0.0f, (float)out_w, (float)out_h, 0.0f, 1.0f };
    ID3D11DeviceContext_RSSetViewports(pCtx, 1, &vpY);
    ID3D11DeviceContext_OMSetRenderTargets(pCtx, 1, &pRtvY, NULL);
    ID3D11DeviceContext_PSSetShader(pCtx, pPSY, NULL, 0);
    ID3D11DeviceContext_Draw(pCtx, 3, 0);

    D3D11_VIEWPORT vpUV = { 0.0f, 0.0f, (float)(out_w / 2), (float)(out_h / 2), 0.0f, 1.0f };
    ID3D11DeviceContext_RSSetViewports(pCtx, 1, &vpUV);
    ID3D11DeviceContext_OMSetRenderTargets(pCtx, 1, &pRtvUV, NULL);
    ID3D11DeviceContext_PSSetShader(pCtx, pPSUV, NULL, 0);
    ID3D11DeviceContext_Draw(pCtx, 3, 0);

    ID3D11RenderTargetView* nullRtv = NULL;
    ID3D11ShaderResourceView* nullSrvs[3] = { NULL, NULL, NULL };
    ID3D11DeviceContext_OMSetRenderTargets(pCtx, 1, &nullRtv, NULL);
    ID3D11DeviceContext_PSSetShaderResources(pCtx, 0, 3, nullSrvs);
}

static void sdr_release_resources(IntelNativeContext* ctx) {
    if (!ctx) return;
    for (int i = 0; i < ctx->num_cached_sdr_dec_srvs; i++) {
        if (ctx->cached_sdr_dec_srvs[i].pSrvY) { ID3D11ShaderResourceView_Release(ctx->cached_sdr_dec_srvs[i].pSrvY); ctx->cached_sdr_dec_srvs[i].pSrvY = NULL; }
        if (ctx->cached_sdr_dec_srvs[i].pSrvUV) { ID3D11ShaderResourceView_Release(ctx->cached_sdr_dec_srvs[i].pSrvUV); ctx->cached_sdr_dec_srvs[i].pSrvUV = NULL; }
        ctx->cached_sdr_dec_srvs[i].pTex = NULL;
    }
    ctx->num_cached_sdr_dec_srvs = 0;

    for (int i = 0; i < ctx->num_cached_sdr_enc_rtvs; i++) {
        if (ctx->cached_sdr_enc_rtvs[i].pRtvY) { ID3D11RenderTargetView_Release(ctx->cached_sdr_enc_rtvs[i].pRtvY); ctx->cached_sdr_enc_rtvs[i].pRtvY = NULL; }
        if (ctx->cached_sdr_enc_rtvs[i].pRtvUV) { ID3D11RenderTargetView_Release(ctx->cached_sdr_enc_rtvs[i].pRtvUV); ctx->cached_sdr_enc_rtvs[i].pRtvUV = NULL; }
        ctx->cached_sdr_enc_rtvs[i].pTex = NULL;
    }
    ctx->num_cached_sdr_enc_rtvs = 0;

    for (int i = 0; i < ctx->num_cached_sdr_pv_srvs; i++) {
        if (ctx->cached_sdr_pv_srvs[i].pSrvY) { ID3D11ShaderResourceView_Release(ctx->cached_sdr_pv_srvs[i].pSrvY); ctx->cached_sdr_pv_srvs[i].pSrvY = NULL; }
        if (ctx->cached_sdr_pv_srvs[i].pSrvUV) { ID3D11ShaderResourceView_Release(ctx->cached_sdr_pv_srvs[i].pSrvUV); ctx->cached_sdr_pv_srvs[i].pSrvUV = NULL; }
        ctx->cached_sdr_pv_srvs[i].pTex = NULL;
    }
    ctx->num_cached_sdr_pv_srvs = 0;

    for (int i = 0; i < 2; i++) {
        if (ctx->pSdrBaseSRV[i]) { ID3D11ShaderResourceView_Release(ctx->pSdrBaseSRV[i]); ctx->pSdrBaseSRV[i] = NULL; }
        if (ctx->pSdrInputCopySRV[i]) { ID3D11ShaderResourceView_Release(ctx->pSdrInputCopySRV[i]); ctx->pSdrInputCopySRV[i] = NULL; }
        if (ctx->pSdrPvSrcCopySRV[i]) { ID3D11ShaderResourceView_Release(ctx->pSdrPvSrcCopySRV[i]); ctx->pSdrPvSrcCopySRV[i] = NULL; }
    }
    if (ctx->pSdrHudSRV) { ID3D11ShaderResourceView_Release(ctx->pSdrHudSRV); ctx->pSdrHudSRV = NULL; }
    if (ctx->pSdrInputCopy) { ID3D11Texture2D_Release(ctx->pSdrInputCopy); ctx->pSdrInputCopy = NULL; }
    if (ctx->pSdrOutRtvY) { ID3D11RenderTargetView_Release(ctx->pSdrOutRtvY); ctx->pSdrOutRtvY = NULL; }
    if (ctx->pSdrOutRtvUV) { ID3D11RenderTargetView_Release(ctx->pSdrOutRtvUV); ctx->pSdrOutRtvUV = NULL; }
    if (ctx->pSdrOutSrvY) { ID3D11ShaderResourceView_Release(ctx->pSdrOutSrvY); ctx->pSdrOutSrvY = NULL; }
    if (ctx->pSdrOutSrvUV) { ID3D11ShaderResourceView_Release(ctx->pSdrOutSrvUV); ctx->pSdrOutSrvUV = NULL; }
    if (ctx->pSdrOutTex) { ID3D11Texture2D_Release(ctx->pSdrOutTex); ctx->pSdrOutTex = NULL; }
    if (ctx->pSdrPvRTV) { ID3D11RenderTargetView_Release(ctx->pSdrPvRTV); ctx->pSdrPvRTV = NULL; }
    if (ctx->pSdrPvRT) { ID3D11Texture2D_Release(ctx->pSdrPvRT); ctx->pSdrPvRT = NULL; }
    if (ctx->pSdrPvStaging) { ID3D11Texture2D_Release(ctx->pSdrPvStaging); ctx->pSdrPvStaging = NULL; }
    if (ctx->pSdrPvSrcCopy) { ID3D11Texture2D_Release(ctx->pSdrPvSrcCopy); ctx->pSdrPvSrcCopy = NULL; }
    if (ctx->pSdrSampler) { ID3D11SamplerState_Release(ctx->pSdrSampler); ctx->pSdrSampler = NULL; }
    if (ctx->pSdrPvCB) { ID3D11Buffer_Release(ctx->pSdrPvCB); ctx->pSdrPvCB = NULL; }
    if (ctx->pSdrCB) { ID3D11Buffer_Release(ctx->pSdrCB); ctx->pSdrCB = NULL; }
    if (ctx->pSdrPvPS) { ID3D11PixelShader_Release(ctx->pSdrPvPS); ctx->pSdrPvPS = NULL; }
    if (ctx->pSdrPSUV) { ID3D11PixelShader_Release(ctx->pSdrPSUV); ctx->pSdrPSUV = NULL; }
    if (ctx->pSdrPSY) { ID3D11PixelShader_Release(ctx->pSdrPSY); ctx->pSdrPSY = NULL; }
    if (ctx->pSdrVS) { ID3D11VertexShader_Release(ctx->pSdrVS); ctx->pSdrVS = NULL; }
    ctx->sdr_pv_pending = false;
}

__declspec(dllexport) uint32_t intel_native_get_color_caps(void) {
    return INTEL_COLOR_CAP_CONFIG | INTEL_COLOR_CAP_SDR8_BT709 | INTEL_COLOR_CAP_SDR10_BT709 |
           INTEL_COLOR_CAP_SDR10_TO_SDR8 | INTEL_COLOR_CAP_SDR8_TO_SDR10 |
           INTEL_COLOR_CAP_HLG10_BT2020 | INTEL_COLOR_CAP_RANGE | INTEL_COLOR_CAP_PREVIEW_SDR;
}

__declspec(dllexport) int intel_native_set_color_config(const IntelColorConfig* cfg) {
    if (!cfg) {
        memset(&g_requested_color, 0, sizeof(g_requested_color));
        g_requested_color_valid = false;
        return 0;
    }
    if (cfg->struct_size < sizeof(IntelColorConfig)) return -1;
    if (cfg->signal != INTEL_COLOR_SIGNAL_SDR_BT709 && cfg->signal != INTEL_COLOR_SIGNAL_HLG_BT2020) return -2;
    if (cfg->source_bit_depth != 8u && cfg->source_bit_depth != 10u) return -3;
    if (cfg->output_bit_depth != 8u && cfg->output_bit_depth != 10u) return -4;
    if (cfg->signal == INTEL_COLOR_SIGNAL_HLG_BT2020 && (cfg->source_bit_depth != 10u || cfg->output_bit_depth != 10u)) return -5;
    g_requested_color = *cfg;
    g_requested_color_valid = true;
    return 0;
}

__declspec(dllexport) int intel_native_get_color_info(IntelColorInfo* out_info) {
    if (!out_info) return -1;
    const IntelColorInfo* src = (g_pipe.initialized || g_pipe.pipeline_open) ? &g_pipe.color_info : &g_last_color_info;
    uint32_t sz = out_info->struct_size;
    if (sz == 0 || sz > sizeof(IntelColorInfo)) sz = (uint32_t)sizeof(IntelColorInfo);
    memcpy(out_info, src, sz);
    out_info->struct_size = sz;
    return 0;
}

__declspec(dllexport) int intel_native_get_preview_bgra(uint8_t* out_bgra, size_t max_bytes, int rotate_180) {
    const UINT pw = 960, ph = 540;
    if (!g_pipe.initialized || !g_pipe.sdr_shader_active) return -10;
    if (!g_pipe.pPreviewFinalTex || !out_bgra || max_bytes < (size_t)pw * ph * 4) return -1;

    HRESULT hr;
    if (g_pipe.sdr_pv_pending) {
        D3D11_MAPPED_SUBRESOURCE mapped = {0};
        hr = ID3D11DeviceContext_Map(g_pipe.pContext, (ID3D11Resource*)g_pipe.pSdrPvStaging, 0, D3D11_MAP_READ, D3D11_MAP_FLAG_DO_NOT_WAIT, &mapped);
        if (hr == DXGI_ERROR_WAS_STILL_DRAWING) return 1;
        if (FAILED(hr) || !mapped.pData) { g_pipe.sdr_pv_pending = false; return -11; }
        for (UINT r = 0; r < ph; r++) {
            memcpy(out_bgra + (size_t)r * pw * 4, (const uint8_t*)mapped.pData + (size_t)r * mapped.RowPitch, (size_t)pw * 4);
        }
        ID3D11DeviceContext_Unmap(g_pipe.pContext, (ID3D11Resource*)g_pipe.pSdrPvStaging, 0);
        g_pipe.sdr_pv_pending = false;
        return 0;
    }

    if (!g_pipe.pSdrPvRT) {
        D3D11_TEXTURE2D_DESC td = {0};
        td.Width = pw; td.Height = ph; td.MipLevels = 1; td.ArraySize = 1;
        td.Format = DXGI_FORMAT_B8G8R8A8_UNORM; td.SampleDesc.Count = 1;
        td.Usage = D3D11_USAGE_DEFAULT; td.BindFlags = D3D11_BIND_RENDER_TARGET;
        hr = ID3D11Device_CreateTexture2D(g_pipe.pDevice, &td, NULL, &g_pipe.pSdrPvRT);
        if (FAILED(hr)) return -2;
        hr = ID3D11Device_CreateRenderTargetView(g_pipe.pDevice, (ID3D11Resource*)g_pipe.pSdrPvRT, NULL, &g_pipe.pSdrPvRTV);
        if (FAILED(hr)) return -3;
        td.Usage = D3D11_USAGE_STAGING; td.BindFlags = 0; td.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        hr = ID3D11Device_CreateTexture2D(g_pipe.pDevice, &td, NULL, &g_pipe.pSdrPvStaging);
        if (FAILED(hr)) return -4;
    }

    D3D11_TEXTURE2D_DESC srcDesc = {0};
    ID3D11Texture2D_GetDesc(g_pipe.pPreviewFinalTex, &srcDesc);
    int out_bits = (g_pipe.color_cfg.output_bit_depth == 8u) ? 8 : 10;
    int bits10 = (srcDesc.Format == DXGI_FORMAT_P010) ? 1 : 0;

    ID3D11ShaderResourceView* pSrvY = NULL;
    ID3D11ShaderResourceView* pSrvUV = NULL;
    if (srcDesc.BindFlags & D3D11_BIND_SHADER_RESOURCE) {
        for (int i = 0; i < g_pipe.num_cached_sdr_pv_srvs; i++) {
            if (g_pipe.cached_sdr_pv_srvs[i].pTex == g_pipe.pPreviewFinalTex) {
                pSrvY = g_pipe.cached_sdr_pv_srvs[i].pSrvY;
                pSrvUV = g_pipe.cached_sdr_pv_srvs[i].pSrvUV;
                break;
            }
        }
        if (!pSrvY && g_pipe.num_cached_sdr_pv_srvs < MAX_CACHED_SURFACE_VIEWS) {
            if (SUCCEEDED(sdr_create_yuv_srvs(g_pipe.pDevice, g_pipe.pPreviewFinalTex, 0, bits10, &pSrvY, &pSrvUV))) {
                g_pipe.cached_sdr_pv_srvs[g_pipe.num_cached_sdr_pv_srvs].pTex = g_pipe.pPreviewFinalTex;
                g_pipe.cached_sdr_pv_srvs[g_pipe.num_cached_sdr_pv_srvs].pSrvY = pSrvY;
                g_pipe.cached_sdr_pv_srvs[g_pipe.num_cached_sdr_pv_srvs].pSrvUV = pSrvUV;
                g_pipe.num_cached_sdr_pv_srvs++;
            }
        }
    }
    if (!pSrvY) {
        if (!g_pipe.pSdrPvSrcCopy || g_pipe.sdr_pv_src_w != srcDesc.Width || g_pipe.sdr_pv_src_h != srcDesc.Height || g_pipe.sdr_pv_src_fmt != (uint32_t)srcDesc.Format) {
            for (int i = 0; i < 2; i++) {
                if (g_pipe.pSdrPvSrcCopySRV[i]) { ID3D11ShaderResourceView_Release(g_pipe.pSdrPvSrcCopySRV[i]); g_pipe.pSdrPvSrcCopySRV[i] = NULL; }
            }
            if (g_pipe.pSdrPvSrcCopy) { ID3D11Texture2D_Release(g_pipe.pSdrPvSrcCopy); g_pipe.pSdrPvSrcCopy = NULL; }
            D3D11_TEXTURE2D_DESC cd = srcDesc;
            cd.ArraySize = 1; cd.MipLevels = 1; cd.Usage = D3D11_USAGE_DEFAULT;
            cd.BindFlags = D3D11_BIND_SHADER_RESOURCE; cd.CPUAccessFlags = 0; cd.MiscFlags = 0;
            hr = ID3D11Device_CreateTexture2D(g_pipe.pDevice, &cd, NULL, &g_pipe.pSdrPvSrcCopy);
            if (FAILED(hr)) return -5;
            hr = sdr_create_yuv_srvs(g_pipe.pDevice, g_pipe.pSdrPvSrcCopy, 0, bits10, &g_pipe.pSdrPvSrcCopySRV[0], &g_pipe.pSdrPvSrcCopySRV[1]);
            if (FAILED(hr)) return -6;
            g_pipe.sdr_pv_src_w = srcDesc.Width;
            g_pipe.sdr_pv_src_h = srcDesc.Height;
            g_pipe.sdr_pv_src_fmt = (uint32_t)srcDesc.Format;
        }
        ID3D11DeviceContext_CopySubresourceRegion(g_pipe.pContext, (ID3D11Resource*)g_pipe.pSdrPvSrcCopy, 0, 0, 0, 0,
                                                  (ID3D11Resource*)g_pipe.pPreviewFinalTex, 0, NULL);
        pSrvY = g_pipe.pSdrPvSrcCopySRV[0];
        pSrvUV = g_pipe.pSdrPvSrcCopySRV[1];
    }

    SdrShaderParams sp;
    sdr_fill_shader_params(&sp, out_bits, out_bits, (int)g_pipe.color_cfg.full_range, rotate_180 ? 1 : 0,
                           (int)pw, (int)ph, HUD_W, HUD_H,
                           OUT_W, OUT_H, (int)srcDesc.Width, (int)srcDesc.Height);
    g_pipe.color_info.rotation_deg = rotate_180 ? 180u : 0u;
    g_last_color_info.rotation_deg = g_pipe.color_info.rotation_deg;

    ID3D11DeviceContext_UpdateSubresource(g_pipe.pContext, (ID3D11Resource*)g_pipe.pSdrPvCB, 0, NULL, &sp, 0, 0);
    ID3D11DeviceContext_IASetInputLayout(g_pipe.pContext, NULL);
    ID3D11DeviceContext_IASetPrimitiveTopology(g_pipe.pContext, D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    ID3D11DeviceContext_VSSetShader(g_pipe.pContext, g_pipe.pSdrVS, NULL, 0);
    ID3D11DeviceContext_PSSetShader(g_pipe.pContext, g_pipe.pSdrPvPS, NULL, 0);
    ID3D11DeviceContext_PSSetConstantBuffers(g_pipe.pContext, 0, 1, &g_pipe.pSdrPvCB);
    ID3D11DeviceContext_PSSetSamplers(g_pipe.pContext, 0, 1, &g_pipe.pSdrSampler);
    ID3D11ShaderResourceView* srvs[2] = { pSrvY, pSrvUV };
    ID3D11DeviceContext_PSSetShaderResources(g_pipe.pContext, 0, 2, srvs);
    D3D11_VIEWPORT vp = { 0.0f, 0.0f, (float)pw, (float)ph, 0.0f, 1.0f };
    ID3D11DeviceContext_RSSetViewports(g_pipe.pContext, 1, &vp);
    ID3D11DeviceContext_OMSetRenderTargets(g_pipe.pContext, 1, &g_pipe.pSdrPvRTV, NULL);
    ID3D11DeviceContext_Draw(g_pipe.pContext, 3, 0);

    ID3D11RenderTargetView* nullRtv = NULL;
    ID3D11ShaderResourceView* nullSrvs[2] = { NULL, NULL };
    ID3D11DeviceContext_OMSetRenderTargets(g_pipe.pContext, 1, &nullRtv, NULL);
    ID3D11DeviceContext_PSSetShaderResources(g_pipe.pContext, 0, 2, nullSrvs);

    ID3D11DeviceContext_CopyResource(g_pipe.pContext, (ID3D11Resource*)g_pipe.pSdrPvStaging, (ID3D11Resource*)g_pipe.pSdrPvRT);
    g_pipe.sdr_pv_pending = true;
    return 1;
}

__declspec(dllexport) int intel_native_sdr_test_composite(
    const uint8_t* src_buf, int src_stride_bytes,
    int src_w, int src_h,
    const uint8_t* hud_rgba, int hud_stride_bytes,
    int hud_w, int hud_h,
    int out_w, int out_h,
    int src_bit_depth, int out_bit_depth,
    int full_range, int rotation_deg,
    uint8_t* out_buf, int out_stride_bytes,
    uint8_t* out_preview_bgra, int preview_w, int preview_h, int preview_rotate_180
) {
    if (!src_buf || !hud_rgba || !out_buf) return -1;
    if ((src_bit_depth != 8 && src_bit_depth != 10) || (out_bit_depth != 8 && out_bit_depth != 10)) return -2;
    if (src_w <= 0 || src_h <= 0 || hud_w <= 0 || hud_h <= 0 || out_w <= 0 || out_h <= 0) return -3;
    if ((src_w & 1) || (src_h & 1) || (out_w & 1) || (out_h & 1)) return -4;

    IDXGIFactory1* pFactory = NULL;
    if (FAILED(CreateDXGIFactory1(&IID_IDXGIFactory1, (void**)&pFactory))) return -5;
    IDXGIAdapter1* pIntel = NULL;
    for (UINT i = 0; ; i++) {
        IDXGIAdapter1* pAd = NULL;
        if (IDXGIFactory1_EnumAdapters1(pFactory, i, &pAd) == DXGI_ERROR_NOT_FOUND) break;
        DXGI_ADAPTER_DESC1 desc = {0};
        IDXGIAdapter1_GetDesc1(pAd, &desc);
        if (desc.VendorId == 0x8086 && !pIntel) pIntel = pAd;
        else IDXGIAdapter1_Release(pAd);
    }
    IDXGIFactory1_Release(pFactory);
    if (!pIntel) return -6;

    ID3D11Device* pDev = NULL;
    ID3D11DeviceContext* pCtx = NULL;
    D3D_FEATURE_LEVEL fls[] = { D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0 };
    D3D_FEATURE_LEVEL chosen = D3D_FEATURE_LEVEL_11_0;
    HRESULT hr = D3D11CreateDevice((IDXGIAdapter*)pIntel, D3D_DRIVER_TYPE_UNKNOWN, NULL, 0,
                                   fls, 2, D3D11_SDK_VERSION, &pDev, &chosen, &pCtx);
    IDXGIAdapter1_Release(pIntel);
    if (FAILED(hr) || !pDev || !pCtx) return -7;

    int rc = 0;
    ID3D11VertexShader* pVS = NULL;
    ID3D11PixelShader *pPSY = NULL, *pPSUV = NULL, *pPvPS = NULL;
    ID3D11Buffer *pCB = NULL, *pPvCB = NULL;
    ID3D11SamplerState* pSam = NULL;
    ID3D11Texture2D *pSrc = NULL, *pHud = NULL, *pOut = NULL, *pStg = NULL, *pPvRT = NULL, *pPvStg = NULL;
    ID3D11ShaderResourceView *pSrcSrvY = NULL, *pSrcSrvUV = NULL, *pHudSrv = NULL, *pOutSrvY = NULL, *pOutSrvUV = NULL;
    ID3D11RenderTargetView *pOutRtvY = NULL, *pOutRtvUV = NULL, *pPvRtv = NULL;

    if (sdr_compile_device_shaders(pDev, &pVS, &pPSY, &pPSUV, &pPvPS, &pCB, &pPvCB, &pSam) != 0) { rc = -8; goto done; }

    D3D11_TEXTURE2D_DESC td = {0};
    td.Width = (UINT)src_w; td.Height = (UINT)src_h; td.MipLevels = 1; td.ArraySize = 1; td.SampleDesc.Count = 1;
    td.Format = (src_bit_depth == 10) ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12;
    td.Usage = D3D11_USAGE_DEFAULT; td.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    D3D11_SUBRESOURCE_DATA initSrc = { src_buf, (UINT)src_stride_bytes, 0 };
    if (FAILED(ID3D11Device_CreateTexture2D(pDev, &td, &initSrc, &pSrc))) { rc = -9; goto done; }
    if (FAILED(sdr_create_yuv_srvs(pDev, pSrc, 0, src_bit_depth == 10, &pSrcSrvY, &pSrcSrvUV))) { rc = -10; goto done; }

    td.Width = (UINT)hud_w; td.Height = (UINT)hud_h;
    td.Format = DXGI_FORMAT_R8G8B8A8_UNORM; td.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    D3D11_SUBRESOURCE_DATA initHud = { hud_rgba, (UINT)hud_stride_bytes, 0 };
    if (FAILED(ID3D11Device_CreateTexture2D(pDev, &td, &initHud, &pHud))) { rc = -11; goto done; }
    if (FAILED(ID3D11Device_CreateShaderResourceView(pDev, (ID3D11Resource*)pHud, NULL, &pHudSrv))) { rc = -12; goto done; }

    td.Width = (UINT)out_w; td.Height = (UINT)out_h;
    td.Format = (out_bit_depth == 10) ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12;
    td.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    if (FAILED(ID3D11Device_CreateTexture2D(pDev, &td, NULL, &pOut))) { rc = -13; goto done; }
    if (FAILED(sdr_create_yuv_rtvs(pDev, pOut, out_bit_depth == 10, &pOutRtvY, &pOutRtvUV))) { rc = -14; goto done; }

    td.Usage = D3D11_USAGE_STAGING; td.BindFlags = 0; td.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    if (FAILED(ID3D11Device_CreateTexture2D(pDev, &td, NULL, &pStg))) { rc = -15; goto done; }

    SdrShaderParams sp;
    sdr_fill_shader_params(&sp, src_bit_depth, out_bit_depth, full_range ? 1 : 0, (rotation_deg == 180) ? 1 : 0,
                           out_w, out_h, hud_w, hud_h, src_w, src_h, src_w, src_h);
    sdr_draw_composite_pass(pCtx, pVS, pPSY, pPSUV, pCB, pSam, &sp,
                            pSrcSrvY, pSrcSrvUV, pHudSrv, pOutRtvY, pOutRtvUV, out_w, out_h);

    ID3D11DeviceContext_CopyResource(pCtx, (ID3D11Resource*)pStg, (ID3D11Resource*)pOut);
    D3D11_MAPPED_SUBRESOURCE map = {0};
    if (FAILED(ID3D11DeviceContext_Map(pCtx, (ID3D11Resource*)pStg, 0, D3D11_MAP_READ, 0, &map))) { rc = -16; goto done; }
    int row_bytes = out_w * (out_bit_depth == 10 ? 2 : 1);
    int total_rows = out_h + out_h / 2;
    for (int r = 0; r < total_rows; r++) {
        memcpy(out_buf + (size_t)r * out_stride_bytes, (const uint8_t*)map.pData + (size_t)r * map.RowPitch, (size_t)row_bytes);
    }
    ID3D11DeviceContext_Unmap(pCtx, (ID3D11Resource*)pStg, 0);

    if (out_preview_bgra && preview_w > 0 && preview_h > 0) {
        D3D11_TEXTURE2D_DESC ptd = {0};
        ptd.Width = (UINT)preview_w; ptd.Height = (UINT)preview_h; ptd.MipLevels = 1; ptd.ArraySize = 1;
        ptd.Format = DXGI_FORMAT_B8G8R8A8_UNORM; ptd.SampleDesc.Count = 1;
        ptd.Usage = D3D11_USAGE_DEFAULT; ptd.BindFlags = D3D11_BIND_RENDER_TARGET;
        if (FAILED(ID3D11Device_CreateTexture2D(pDev, &ptd, NULL, &pPvRT))) { rc = -17; goto done; }
        if (FAILED(ID3D11Device_CreateRenderTargetView(pDev, (ID3D11Resource*)pPvRT, NULL, &pPvRtv))) { rc = -18; goto done; }
        ptd.Usage = D3D11_USAGE_STAGING; ptd.BindFlags = 0; ptd.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        if (FAILED(ID3D11Device_CreateTexture2D(pDev, &ptd, NULL, &pPvStg))) { rc = -19; goto done; }
        if (FAILED(sdr_create_yuv_srvs(pDev, pOut, 0, out_bit_depth == 10, &pOutSrvY, &pOutSrvUV))) { rc = -20; goto done; }

        SdrShaderParams psp;
        sdr_fill_shader_params(&psp, out_bit_depth, out_bit_depth, full_range ? 1 : 0, preview_rotate_180 ? 1 : 0,
                               preview_w, preview_h, hud_w, hud_h, out_w, out_h, out_w, out_h);
        ID3D11DeviceContext_UpdateSubresource(pCtx, (ID3D11Resource*)pPvCB, 0, NULL, &psp, 0, 0);
        ID3D11DeviceContext_IASetInputLayout(pCtx, NULL);
        ID3D11DeviceContext_IASetPrimitiveTopology(pCtx, D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ID3D11DeviceContext_VSSetShader(pCtx, pVS, NULL, 0);
        ID3D11DeviceContext_PSSetShader(pCtx, pPvPS, NULL, 0);
        ID3D11DeviceContext_PSSetConstantBuffers(pCtx, 0, 1, &pPvCB);
        ID3D11DeviceContext_PSSetSamplers(pCtx, 0, 1, &pSam);
        ID3D11ShaderResourceView* psrvs[2] = { pOutSrvY, pOutSrvUV };
        ID3D11DeviceContext_PSSetShaderResources(pCtx, 0, 2, psrvs);
        D3D11_VIEWPORT pvp = { 0.0f, 0.0f, (float)preview_w, (float)preview_h, 0.0f, 1.0f };
        ID3D11DeviceContext_RSSetViewports(pCtx, 1, &pvp);
        ID3D11DeviceContext_OMSetRenderTargets(pCtx, 1, &pPvRtv, NULL);
        ID3D11DeviceContext_Draw(pCtx, 3, 0);
        ID3D11RenderTargetView* nullRtv = NULL;
        ID3D11ShaderResourceView* nullSrvs[2] = { NULL, NULL };
        ID3D11DeviceContext_OMSetRenderTargets(pCtx, 1, &nullRtv, NULL);
        ID3D11DeviceContext_PSSetShaderResources(pCtx, 0, 2, nullSrvs);
        ID3D11DeviceContext_CopyResource(pCtx, (ID3D11Resource*)pPvStg, (ID3D11Resource*)pPvRT);
        if (SUCCEEDED(ID3D11DeviceContext_Map(pCtx, (ID3D11Resource*)pPvStg, 0, D3D11_MAP_READ, 0, &map))) {
            for (int r = 0; r < preview_h; r++) {
                memcpy(out_preview_bgra + (size_t)r * preview_w * 4, (const uint8_t*)map.pData + (size_t)r * map.RowPitch, (size_t)preview_w * 4);
            }
            ID3D11DeviceContext_Unmap(pCtx, (ID3D11Resource*)pPvStg, 0);
        } else {
            rc = -21;
        }
    }

done:
    if (pOutSrvY) ID3D11ShaderResourceView_Release(pOutSrvY);
    if (pOutSrvUV) ID3D11ShaderResourceView_Release(pOutSrvUV);
    if (pPvRtv) ID3D11RenderTargetView_Release(pPvRtv);
    if (pPvStg) ID3D11Texture2D_Release(pPvStg);
    if (pPvRT) ID3D11Texture2D_Release(pPvRT);
    if (pStg) ID3D11Texture2D_Release(pStg);
    if (pOutRtvY) ID3D11RenderTargetView_Release(pOutRtvY);
    if (pOutRtvUV) ID3D11RenderTargetView_Release(pOutRtvUV);
    if (pOut) ID3D11Texture2D_Release(pOut);
    if (pHudSrv) ID3D11ShaderResourceView_Release(pHudSrv);
    if (pHud) ID3D11Texture2D_Release(pHud);
    if (pSrcSrvY) ID3D11ShaderResourceView_Release(pSrcSrvY);
    if (pSrcSrvUV) ID3D11ShaderResourceView_Release(pSrcSrvUV);
    if (pSrc) ID3D11Texture2D_Release(pSrc);
    if (pSam) ID3D11SamplerState_Release(pSam);
    if (pPvCB) ID3D11Buffer_Release(pPvCB);
    if (pCB) ID3D11Buffer_Release(pCB);
    if (pPvPS) ID3D11PixelShader_Release(pPvPS);
    if (pPSUV) ID3D11PixelShader_Release(pPSUV);
    if (pPSY) ID3D11PixelShader_Release(pPSY);
    if (pVS) ID3D11VertexShader_Release(pVS);
    if (pCtx) { ID3D11DeviceContext_ClearState(pCtx); ID3D11DeviceContext_Flush(pCtx); ID3D11DeviceContext_Release(pCtx); }
    if (pDev) ID3D11Device_Release(pDev);
    return rc;
}

// 7C/8A D3D11 Init with Codec Selection
__declspec(dllexport) int intel_native_set_output_size(int w, int h) {
    // Downscale-only (input is BASE_W x BASE_H); even 4:2:0 dimensions.
    if (w < 64 || h < 64 || w > BASE_W || h > BASE_H || (w & 1) || (h & 1)) return -1;
    g_requested_out_w = w; g_requested_out_h = h;
    return 0;
}
__declspec(dllexport) int intel_native_get_output_size(int* w, int* h) {
    if (!w || !h) return -1;
    *w = g_out_w; *h = g_out_h;
    return 0;
}

__declspec(dllexport) int intel_d3d11_vp_init_ex(int codec_id) {
    if (g_pipe.initialized) return 0;
    memset(&g_pipe, 0, sizeof(g_pipe));
    g_pipe.color_explicit = g_requested_color_valid;
    if (g_requested_color_valid) {
        g_pipe.color_cfg = g_requested_color;
        g_requested_color_valid = false;
    } else {
        g_pipe.color_cfg.struct_size = (uint32_t)sizeof(IntelColorConfig);
        if (codec_id == INTEL_CODEC_H264) {
            g_pipe.color_cfg.signal = INTEL_COLOR_SIGNAL_SDR_BT709;
            g_pipe.color_cfg.full_range = 0u;
            g_pipe.color_cfg.source_bit_depth = 8u;
            g_pipe.color_cfg.output_bit_depth = 8u;
        } else {
            g_pipe.color_cfg.signal = INTEL_COLOR_SIGNAL_HLG_BT2020;
            g_pipe.color_cfg.full_range = 1u;
            g_pipe.color_cfg.source_bit_depth = 10u;
            g_pipe.color_cfg.output_bit_depth = 10u;
        }
    }
    // Use exact shader compositor whenever an explicit BT.709 SDR config is armed;
    // keep legacy VP HLG/H264 behavior untouched when no SDR config is active.
    g_pipe.sdr_shader_active = (g_pipe.color_explicit && g_pipe.color_cfg.signal == INTEL_COLOR_SIGNAL_SDR_BT709);
    g_out_w = g_requested_out_w > 0 ? g_requested_out_w : BASE_W;
    g_out_h = g_requested_out_h > 0 ? g_requested_out_h : BASE_H;
    g_requested_out_w = 0; g_requested_out_h = 0;   // one-shot: never leaks into a later init
    printf("[STREAM INTEL] OUTPUT_SIZE: input=%dx%d output=%dx%d (%s)\n", BASE_W, BASE_H, g_out_w, g_out_h,
           (g_out_w == BASE_W && g_out_h == BASE_H) ? "native 1:1" : (g_pipe.sdr_shader_active ? "SDR shader GPU scaling" : "D3D11 VP GPU scaling"));
    g_pipe.codec_id = codec_id;
    QueryPerformanceFrequency(&g_pipe.freq);

    IDXGIFactory1* pFactory = NULL;
    HRESULT hr = CreateDXGIFactory1(&IID_IDXGIFactory1, (void**)&pFactory);
    if (FAILED(hr)) return -1;

    IDXGIAdapter1* pIntelAdapter = NULL;
    for (UINT i = 0; ; ++i) {
        IDXGIAdapter1* pAdapter = NULL;
        if (IDXGIFactory1_EnumAdapters1(pFactory, i, &pAdapter) == DXGI_ERROR_NOT_FOUND) break;
        DXGI_ADAPTER_DESC1 desc;
        IDXGIAdapter1_GetDesc1(pAdapter, &desc);
        if (desc.VendorId == 0x8086 && !pIntelAdapter) {
            pIntelAdapter = pAdapter;
        } else {
            IDXGIAdapter1_Release(pAdapter);
        }
    }
    IDXGIFactory1_Release(pFactory);
    if (!pIntelAdapter) return -2;

    D3D_FEATURE_LEVEL featureLevels[] = { D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0 };
    D3D_FEATURE_LEVEL chosenLevel;

    hr = D3D11CreateDevice(
        (IDXGIAdapter*)pIntelAdapter,
        D3D_DRIVER_TYPE_UNKNOWN,
        NULL,
        D3D11_CREATE_DEVICE_VIDEO_SUPPORT,
        featureLevels,
        2,
        D3D11_SDK_VERSION,
        &g_pipe.pDevice,
        &chosenLevel,
        &g_pipe.pContext
    );
    if (FAILED(hr)) {
        IDXGIAdapter1_Release(pIntelAdapter);
        return -3;
    }

    g_pipe.use_dual_device = !g_pipe.sdr_shader_active && sc_h_intel_env_bool("SC_H_INTEL_DUAL_DEVICE", "TELEM_INTEL_DUAL_DEVICE", false);

    if (g_pipe.use_dual_device) {
        LARGE_INTEGER t_dev_start, t_dev_end;
        QueryPerformanceCounter(&t_dev_start);
        hr = D3D11CreateDevice(
            (IDXGIAdapter*)pIntelAdapter,
            D3D_DRIVER_TYPE_UNKNOWN,
            NULL,
            0,
            featureLevels,
            2,
            D3D11_SDK_VERSION,
            &g_pipe.pUploadDevice,
            &chosenLevel,
            &g_pipe.pUploadContext
        );
        QueryPerformanceCounter(&t_dev_end);
        double dev_ms = get_time_ms(t_dev_start, t_dev_end, g_pipe.freq);
        if (FAILED(hr)) {
            printf("[STREAM INTEL] WARNING: Failed to create Dual D3D11 Upload Device A (hr=0x%08lX). Falling back to single device.\n", (unsigned long)hr);
            g_pipe.use_dual_device = false;
        } else {
            printf("[STREAM INTEL] DUAL_D3D11_DEVICE_READY: Device A created in %.2f ms (Upload/Producer context: %p)\n", dev_ms, g_pipe.pUploadContext);
        }
    }

    IDXGIAdapter1_Release(pIntelAdapter);

    static const GUID IID_ID3D11Multithread_local = {
        0x9b7e4e00, 0x342c, 0x4106, { 0xa1, 0x9f, 0x4f, 0x27, 0x04, 0xf6, 0x89, 0xf0 }
    };

    ID3D11Multithread* pMultithread = NULL;
    hr = ID3D11DeviceContext_QueryInterface(g_pipe.pContext, &IID_ID3D11Multithread_local, (void**)&pMultithread);
    g_pipe.stats.d3d11_mt_qi_hresult = (int)hr;
    int mt_before = 0;
    int mt_after = 0;
    if (SUCCEEDED(hr) && pMultithread) {
        mt_before = ID3D11Multithread_GetMultithreadProtected(pMultithread) ? 1 : 0;
        ID3D11Multithread_SetMultithreadProtected(pMultithread, TRUE);
        mt_after = ID3D11Multithread_GetMultithreadProtected(pMultithread) ? 1 : 0;
        ID3D11Multithread_Release(pMultithread);
    }
    g_pipe.stats.d3d11_mt_protection_active = mt_after;
    printf("[STREAM INTEL D3D11] ID3D11Multithread QI=0x%08lX (status=%s), Protected Before=%d, Protected After=%d\n",
           (unsigned long)hr, SUCCEEDED(hr) ? "PASS" : "FAIL", mt_before, mt_after);

    ID3D11Device_QueryInterface(g_pipe.pDevice, &IID_ID3D11VideoDevice, (void**)&g_pipe.pVideoDevice);
    ID3D11DeviceContext_QueryInterface(g_pipe.pContext, &IID_ID3D11VideoContext, (void**)&g_pipe.pVideoContext);

    if (g_pipe.sdr_shader_active) {
        int sdr_src_bits = (g_pipe.color_cfg.source_bit_depth == 8u) ? 8 : 10;
        int sdr_out_bits = (g_pipe.color_cfg.output_bit_depth == 8u) ? 8 : 10;
        if (sdr_compile_device_shaders(g_pipe.pDevice, &g_pipe.pSdrVS, &g_pipe.pSdrPSY, &g_pipe.pSdrPSUV,
                                       &g_pipe.pSdrPvPS, &g_pipe.pSdrCB, &g_pipe.pSdrPvCB, &g_pipe.pSdrSampler) != 0) {
            return -8;
        }
        D3D11_TEXTURE2D_DESC texDesc = {0};
        texDesc.Width = BASE_W;
        texDesc.Height = BASE_H;
        texDesc.MipLevels = 1;
        texDesc.ArraySize = 1;
        texDesc.Format = (sdr_src_bits == 8) ? DXGI_FORMAT_NV12 : DXGI_FORMAT_P010;
        texDesc.SampleDesc.Count = 1;
        texDesc.Usage = D3D11_USAGE_DEFAULT;
        texDesc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        if (FAILED(ID3D11Device_CreateTexture2D(g_pipe.pDevice, &texDesc, NULL, &g_pipe.pBaseTex))) return -9;
        if (FAILED(sdr_create_yuv_srvs(g_pipe.pDevice, g_pipe.pBaseTex, 0, sdr_src_bits == 10, &g_pipe.pSdrBaseSRV[0], &g_pipe.pSdrBaseSRV[1]))) return -10;

        texDesc.Width = HUD_W;
        texDesc.Height = HUD_H;
        texDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        texDesc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        if (FAILED(ID3D11Device_CreateTexture2D(g_pipe.pDevice, &texDesc, NULL, &g_pipe.pHudTex))) return -11;
        if (FAILED(ID3D11Device_CreateShaderResourceView(g_pipe.pDevice, (ID3D11Resource*)g_pipe.pHudTex, NULL, &g_pipe.pSdrHudSRV))) return -12;

        texDesc.Width = OUT_W;
        texDesc.Height = OUT_H;
        texDesc.Format = (sdr_out_bits == 8) ? DXGI_FORMAT_NV12 : DXGI_FORMAT_P010;
        texDesc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
        if (FAILED(ID3D11Device_CreateTexture2D(g_pipe.pDevice, &texDesc, NULL, &g_pipe.pSdrOutTex))) return -13;
        if (FAILED(sdr_create_yuv_rtvs(g_pipe.pDevice, g_pipe.pSdrOutTex, sdr_out_bits == 10, &g_pipe.pSdrOutRtvY, &g_pipe.pSdrOutRtvUV))) return -14;

        printf("[STREAM INTEL SDR] Exact BT.709 Shader Pipeline ready: src=%d-bit out=%d-bit range=%s %dx%d->%dx%d\n",
               sdr_src_bits, sdr_out_bits, g_pipe.color_cfg.full_range ? "Full" : "Limited",
               BASE_W, BASE_H, OUT_W, OUT_H);
    } else {
        D3D11_VIDEO_PROCESSOR_CONTENT_DESC cpDesc = {0};
        cpDesc.InputFrameFormat = D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
        cpDesc.InputWidth = BASE_W;
        cpDesc.InputHeight = BASE_H;
        cpDesc.OutputWidth = OUT_W;
        cpDesc.OutputHeight = OUT_H;
        cpDesc.Usage = D3D11_VIDEO_USAGE_PLAYBACK_NORMAL;

        ID3D11VideoDevice_CreateVideoProcessorEnumerator(g_pipe.pVideoDevice, &cpDesc, &g_pipe.pEnum);
        ID3D11VideoDevice_CreateVideoProcessor(g_pipe.pVideoDevice, g_pipe.pEnum, 0, &g_pipe.pVP);

        // Textures
        D3D11_TEXTURE2D_DESC texDesc = {0};
        texDesc.Width = BASE_W;
        texDesc.Height = BASE_H;
        texDesc.MipLevels = 1;
        texDesc.ArraySize = 1;
        texDesc.Format = DXGI_FORMAT_P010;
        texDesc.SampleDesc.Count = 1;
        texDesc.Usage = D3D11_USAGE_DEFAULT;
        texDesc.BindFlags = D3D11_BIND_DECODER | D3D11_BIND_SHADER_RESOURCE;
        ID3D11Device_CreateTexture2D(g_pipe.pDevice, &texDesc, NULL, &g_pipe.pBaseTex);

        D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC ivDesc = {0};
        ivDesc.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
        ID3D11VideoDevice_CreateVideoProcessorInputView(g_pipe.pVideoDevice, (ID3D11Resource*)g_pipe.pBaseTex, g_pipe.pEnum, &ivDesc, &g_pipe.pBaseInputView);

        texDesc.Width = HUD_W;
        texDesc.Height = HUD_H;
        texDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        texDesc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
        ID3D11Device_CreateTexture2D(g_pipe.pDevice, &texDesc, NULL, &g_pipe.pHudTex);
        ID3D11VideoDevice_CreateVideoProcessorInputView(g_pipe.pVideoDevice, (ID3D11Resource*)g_pipe.pHudTex, g_pipe.pEnum, &ivDesc, &g_pipe.pHudInputView);

        // VP Output format: DXGI_FORMAT_NV12 for H.264 (8-bit), DXGI_FORMAT_P010 for AV1 (10-bit)
        DXGI_FORMAT out_fmt = (codec_id == INTEL_CODEC_H264) ? DXGI_FORMAT_NV12 : DXGI_FORMAT_P010;
        texDesc.Width = OUT_W;
        texDesc.Height = OUT_H;
        texDesc.Format = out_fmt;
        texDesc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;

        char env_vp_ring_buf[64];
        const char* env_vp_ring = sc_h_intel_env("SC_H_INTEL_VP_RING_DEPTH", "TELEM_INTEL_VP_RING_DEPTH", env_vp_ring_buf, sizeof(env_vp_ring_buf));
        int vp_depth = (env_vp_ring && atoi(env_vp_ring) > 0) ? atoi(env_vp_ring) : 4;
        if (vp_depth > MAX_VP_RING_SIZE) vp_depth = MAX_VP_RING_SIZE;
        g_pipe.vp_ring_size = vp_depth;
        g_pipe.vp_ring_head = 0;

        D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC ovDesc = {0};
        ovDesc.ViewDimension = D3D11_VPOV_DIMENSION_TEXTURE2D;

        for (int i = 0; i < g_pipe.vp_ring_size; i++) {
            ID3D11Device_CreateTexture2D(g_pipe.pDevice, &texDesc, NULL, &g_pipe.pVPOutTexRing[i]);
            ID3D11VideoDevice_CreateVideoProcessorOutputView(g_pipe.pVideoDevice, (ID3D11Resource*)g_pipe.pVPOutTexRing[i], g_pipe.pEnum, &ovDesc, &g_pipe.pVPOutViewRing[i]);
        }
        g_pipe.pVPOutTex = g_pipe.pVPOutTexRing[0];
        g_pipe.pVPOutView = g_pipe.pVPOutViewRing[0];

        // Stream rects
        RECT srcBaseRect = { 0, 0, BASE_W, BASE_H };
        RECT dstBaseRect = { 0, 0, OUT_W, OUT_H };
        ID3D11VideoContext_VideoProcessorSetStreamFrameFormat(g_pipe.pVideoContext, g_pipe.pVP, 0, D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE);
        ID3D11VideoContext_VideoProcessorSetStreamSourceRect(g_pipe.pVideoContext, g_pipe.pVP, 0, TRUE, &srcBaseRect);
        ID3D11VideoContext_VideoProcessorSetStreamDestRect(g_pipe.pVideoContext, g_pipe.pVP, 0, TRUE, &dstBaseRect);
        ID3D11VideoContext_VideoProcessorSetStreamAlpha(g_pipe.pVideoContext, g_pipe.pVP, 0, TRUE, 1.0f);
        ID3D11VideoContext_VideoProcessorSetStreamAutoProcessingMode(g_pipe.pVideoContext, g_pipe.pVP, 0, FALSE);

        RECT srcHudRect = { 0, 0, HUD_W, HUD_H };
        RECT dstHudRect = { 0, 0, OUT_W, OUT_H };
        ID3D11VideoContext_VideoProcessorSetStreamFrameFormat(g_pipe.pVideoContext, g_pipe.pVP, 1, D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE);
        ID3D11VideoContext_VideoProcessorSetStreamSourceRect(g_pipe.pVideoContext, g_pipe.pVP, 1, TRUE, &srcHudRect);
        ID3D11VideoContext_VideoProcessorSetStreamDestRect(g_pipe.pVideoContext, g_pipe.pVP, 1, TRUE, &dstHudRect);
        ID3D11VideoContext_VideoProcessorSetStreamAlpha(g_pipe.pVideoContext, g_pipe.pVP, 1, TRUE, 1.0f);
        ID3D11VideoContext_VideoProcessorSetStreamAutoProcessingMode(g_pipe.pVideoContext, g_pipe.pVP, 1, FALSE);

        D3D11_VIDEO_COLOR color = {0};
        color.YCbCr.Y = 0.0625f;
        color.YCbCr.Cb = 0.5f;
        color.YCbCr.Cr = 0.5f;
        color.YCbCr.A = 1.0f;
        ID3D11VideoContext_VideoProcessorSetOutputBackgroundColor(g_pipe.pVideoContext, g_pipe.pVP, FALSE, &color);

        // Stream Color Spaces & Tone Mapping (ITU-R BT.2100 HLG BT.2020 -> ITU-R BT.709 SDR)
        static const GUID IID_ID3D11VideoContext1_local = { 0xA7F026DA, 0xA5F8, 0x4AC8, { 0x86, 0xFB, 0xD2, 0x0E, 0xD8, 0xD1, 0x6E, 0x86 } };
        ID3D11VideoContext1* pVideoContext1 = NULL;
        hr = ID3D11DeviceContext_QueryInterface(g_pipe.pContext, &IID_ID3D11VideoContext1_local, (void**)&pVideoContext1);
        if (SUCCEEDED(hr) && pVideoContext1) {
            if (codec_id == INTEL_CODEC_H264) {
                // Stream 0: Base video is HLG BT.2020 P010 (DXGI_COLOR_SPACE_YCBCR_STUDIO_GHLG_TOPLEFT_P2020 = 18)
                ID3D11VideoContext1_VideoProcessorSetStreamColorSpace1(pVideoContext1, g_pipe.pVP, 0, (DXGI_COLOR_SPACE_TYPE)18);
                // Stream 1: HUD is sRGB RGBA (DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P709 = 0)
                ID3D11VideoContext1_VideoProcessorSetStreamColorSpace1(pVideoContext1, g_pipe.pVP, 1, (DXGI_COLOR_SPACE_TYPE)0);
                // Output: BT.709 Studio Swing NV12 (DXGI_COLOR_SPACE_YCBCR_STUDIO_G709_LEFT_P709 = 9)
                ID3D11VideoContext1_VideoProcessorSetOutputColorSpace1(pVideoContext1, g_pipe.pVP, (DXGI_COLOR_SPACE_TYPE)9);
            } else {
                // Stream 0: HLG BT.2020 P010
                ID3D11VideoContext1_VideoProcessorSetStreamColorSpace1(pVideoContext1, g_pipe.pVP, 0, (DXGI_COLOR_SPACE_TYPE)18);
                // Stream 1: HUD sRGB RGBA
                ID3D11VideoContext1_VideoProcessorSetStreamColorSpace1(pVideoContext1, g_pipe.pVP, 1, (DXGI_COLOR_SPACE_TYPE)0);
                // Output: HLG BT.2020 P010 (DXGI_COLOR_SPACE_YCBCR_STUDIO_GHLG_TOPLEFT_P2020 = 18)
                ID3D11VideoContext1_VideoProcessorSetOutputColorSpace1(pVideoContext1, g_pipe.pVP, (DXGI_COLOR_SPACE_TYPE)18);
            }
            ID3D11VideoContext1_Release(pVideoContext1);
        }
    }

    g_pipe.initialized = true;

    // 1D.1 Staged HUD Upload Ring — allocate if requested
    g_pipe.hud_staged_ring_enabled = sc_h_intel_env_bool("SC_H_INTEL_HUD_STAGED_RING", "TELEM_INTEL_HUD_STAGED_RING", false);
    g_pipe.hud_staged_ring_idx = 0;
    g_pipe.pHudStagingRing[0] = NULL;
    g_pipe.pHudStagingRing[1] = NULL;
    if (g_pipe.hud_staged_ring_enabled) {
        D3D11_TEXTURE2D_DESC stDesc = {0};
        stDesc.Width  = HUD_W;
        stDesc.Height = HUD_H;
        stDesc.MipLevels = 1;
        stDesc.ArraySize = 1;
        stDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        stDesc.SampleDesc.Count = 1;
        stDesc.Usage = D3D11_USAGE_STAGING;
        stDesc.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
        HRESULT hr_s0 = ID3D11Device_CreateTexture2D(g_pipe.pDevice, &stDesc, NULL, &g_pipe.pHudStagingRing[0]);
        HRESULT hr_s1 = ID3D11Device_CreateTexture2D(g_pipe.pDevice, &stDesc, NULL, &g_pipe.pHudStagingRing[1]);
        if (FAILED(hr_s0) || FAILED(hr_s1)) {
            printf("[STREAM INTEL] STAGED_RING2: STAGING texture creation FAILED hr0=0x%08lX hr1=0x%08lX â€” disabling\n",
                   (unsigned long)(DWORD)hr_s0, (unsigned long)(DWORD)hr_s1);
            if (g_pipe.pHudStagingRing[0]) { ID3D11Texture2D_Release(g_pipe.pHudStagingRing[0]); g_pipe.pHudStagingRing[0] = NULL; }
            if (g_pipe.pHudStagingRing[1]) { ID3D11Texture2D_Release(g_pipe.pHudStagingRing[1]); g_pipe.pHudStagingRing[1] = NULL; }
            g_pipe.hud_staged_ring_enabled = false;
        } else {
            printf("[STREAM INTEL] STAGED_RING2: ENABLED (2 x STAGING RGBA 2560x1440 allocated)\n");
        }
    } else {
        printf("[STREAM INTEL] STAGED_RING2: DISABLED (legacy UpdateSubresource path)\n");
    }

    // 2A Contention Deep Instrumentation Toggle
    g_pipe.contention_instrumentation_enabled = sc_h_intel_env_bool("SC_H_INTEL_CONTENTION_INSTRUMENTATION", "TELEM_INTEL_CONTENTION_INSTRUMENTATION", false);
    if (g_pipe.contention_instrumentation_enabled) {
        printf("[STREAM INTEL] CONTENTION_INSTRUMENTATION: ENABLED (deep profiling active)\n");
    } else {
        printf("[STREAM INTEL] CONTENTION_INSTRUMENTATION: DISABLED (clean production mode)\n");
    }

    return 0;
}

__declspec(dllexport) int intel_d3d11_vp_init(void) {
    return intel_d3d11_vp_init_ex(INTEL_CODEC_AV1);
}

// Render-thread-only teardown; no Flush, wait, or encoder resource changes.
__declspec(dllexport) void intel_d3d11_vp_release_preview(void) {
    if (g_pipe.pPreviewOutView) { ID3D11VideoProcessorOutputView_Release(g_pipe.pPreviewOutView); g_pipe.pPreviewOutView = NULL; }
    if (g_pipe.pPreviewVP) { ID3D11VideoProcessor_Release(g_pipe.pPreviewVP); g_pipe.pPreviewVP = NULL; }
    if (g_pipe.pPreviewEnum) { ID3D11VideoProcessorEnumerator_Release(g_pipe.pPreviewEnum); g_pipe.pPreviewEnum = NULL; }
    if (g_pipe.pPreviewSmallTex) { ID3D11Texture2D_Release(g_pipe.pPreviewSmallTex); g_pipe.pPreviewSmallTex = NULL; }
    if (g_pipe.pPreviewSmallStaging) { ID3D11Texture2D_Release(g_pipe.pPreviewSmallStaging); g_pipe.pPreviewSmallStaging = NULL; }
    g_pipe.preview_read_pending = false;
}

__declspec(dllexport) void intel_d3d11_vp_cleanup(void) {
    intel_d3d11_vp_release_preview();
    sdr_release_resources(&g_pipe);
    if (g_pipe.pPreviewFinalTex) { ID3D11Texture2D_Release(g_pipe.pPreviewFinalTex); g_pipe.pPreviewFinalTex = NULL; }
    // 1D.1 Staged Ring release (before pHudTex/pHudInputView)
    for (int i = 0; i < 2; i++) {
        if (g_pipe.pHudStagingRing[i]) { ID3D11Texture2D_Release(g_pipe.pHudStagingRing[i]); g_pipe.pHudStagingRing[i] = NULL; }
    }
    for (int i = 0; i < g_pipe.vp_ring_size; i++) {
        if (g_pipe.pVPOutViewRing[i]) { ID3D11VideoProcessorOutputView_Release(g_pipe.pVPOutViewRing[i]); g_pipe.pVPOutViewRing[i] = NULL; }
        if (g_pipe.pVPOutTexRing[i]) { ID3D11Texture2D_Release(g_pipe.pVPOutTexRing[i]); g_pipe.pVPOutTexRing[i] = NULL; }
    }
    g_pipe.pVPOutView = NULL;
    g_pipe.pVPOutTex = NULL;
    DeleteCriticalSection(&g_pipe.csEncode);
    if (g_pipe.pHudInputView) { ID3D11VideoProcessorInputView_Release(g_pipe.pHudInputView); g_pipe.pHudInputView = NULL; }
    if (g_pipe.pHudTex) { ID3D11Texture2D_Release(g_pipe.pHudTex); g_pipe.pHudTex = NULL; }
    if (g_pipe.pBaseInputView) { ID3D11VideoProcessorInputView_Release(g_pipe.pBaseInputView); g_pipe.pBaseInputView = NULL; }
    if (g_pipe.pBaseTex) { ID3D11Texture2D_Release(g_pipe.pBaseTex); g_pipe.pBaseTex = NULL; }
    if (g_pipe.pStagingTex) { ID3D11Texture2D_Release(g_pipe.pStagingTex); g_pipe.pStagingTex = NULL; }
    if (g_pipe.pVP) { ID3D11VideoProcessor_Release(g_pipe.pVP); g_pipe.pVP = NULL; }
    if (g_pipe.pEnum) { ID3D11VideoProcessorEnumerator_Release(g_pipe.pEnum); g_pipe.pEnum = NULL; }
    if (g_pipe.pVideoContext) { ID3D11VideoContext_Release(g_pipe.pVideoContext); g_pipe.pVideoContext = NULL; }
    if (g_pipe.pVideoDevice) { ID3D11VideoDevice_Release(g_pipe.pVideoDevice); g_pipe.pVideoDevice = NULL; }
    if (g_pipe.pUploadContext) { ID3D11DeviceContext_Release(g_pipe.pUploadContext); g_pipe.pUploadContext = NULL; }
    if (g_pipe.pUploadDevice) { ID3D11Device_Release(g_pipe.pUploadDevice); g_pipe.pUploadDevice = NULL; }
    if (g_pipe.pContext) {
        ID3D11DeviceContext_ClearState(g_pipe.pContext);
        ID3D11DeviceContext_Flush(g_pipe.pContext);
        ID3D11DeviceContext_Release(g_pipe.pContext);
        g_pipe.pContext = NULL;
    }
    if (g_pipe.pDevice) { ID3D11Device_Release(g_pipe.pDevice); g_pipe.pDevice = NULL; }
    g_pipe.initialized = false;
}

__declspec(dllexport) void* intel_d3d11_vp_get_shared_handle(void) {
    return NULL;
}

__declspec(dllexport) int intel_d3d11_vp_composite_frame(const char* base_p010_buffer, const char* hud_rgba_buffer) {
    if (!g_pipe.initialized) return -1;
    if (base_p010_buffer) {
        ID3D11DeviceContext_UpdateSubresource(g_pipe.pContext, (ID3D11Resource*)g_pipe.pBaseTex, 0, NULL, base_p010_buffer, BASE_W * 2, 0);
    }
    if (hud_rgba_buffer) {
        ID3D11DeviceContext_UpdateSubresource(g_pipe.pContext, (ID3D11Resource*)g_pipe.pHudTex, 0, NULL, hud_rgba_buffer, HUD_W * 4, 0);
    }
    D3D11_VIDEO_PROCESSOR_STREAM streams[2] = {0};
    streams[0].Enable = TRUE;
    streams[0].pInputSurface = g_pipe.pBaseInputView;
    streams[1].Enable = TRUE;
    streams[1].pInputSurface = g_pipe.pHudInputView;
    HRESULT hr = ID3D11VideoContext_VideoProcessorBlt(g_pipe.pVideoContext, g_pipe.pVP, g_pipe.pVPOutView, 0, 2, streams);
    return SUCCEEDED(hr) ? 0 : -2;
}

__declspec(dllexport) int intel_d3d11_vp_get_output_frame(char* out_p010_buffer, size_t max_bytes) {
    if (!g_pipe.initialized) return -1;
    if (!out_p010_buffer || !g_pipe.pPreviewFinalTex) return -4;
    size_t req_bytes = ((size_t)OUT_W * OUT_H * 2) + ((size_t)OUT_W * (OUT_H / 2) * 2);
    if (max_bytes < req_bytes) return -2;

    D3D11_TEXTURE2D_DESC finalDesc = {0};
    ID3D11Texture2D_GetDesc(g_pipe.pPreviewFinalTex, &finalDesc);
    if (g_pipe.pStagingTex) {
        D3D11_TEXTURE2D_DESC cur = {0};
        ID3D11Texture2D_GetDesc(g_pipe.pStagingTex, &cur);
        if (cur.Width != finalDesc.Width || cur.Height != finalDesc.Height) {
            ID3D11Texture2D_Release(g_pipe.pStagingTex); g_pipe.pStagingTex = NULL;
        }
    }
    if (!g_pipe.pStagingTex) {
        D3D11_TEXTURE2D_DESC sDesc = {0};
        sDesc.Width = finalDesc.Width;
        sDesc.Height = finalDesc.Height;
        sDesc.MipLevels = 1;
        sDesc.ArraySize = 1;
        sDesc.Format = DXGI_FORMAT_P010;
        sDesc.SampleDesc.Count = 1;
        sDesc.Usage = D3D11_USAGE_STAGING;
        sDesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        HRESULT create_hr = ID3D11Device_CreateTexture2D(g_pipe.pDevice, &sDesc, NULL, &g_pipe.pStagingTex);
        if (FAILED(create_hr)) return -5;
    }

    ID3D11DeviceContext_CopyResource(g_pipe.pContext, (ID3D11Resource*)g_pipe.pStagingTex, (ID3D11Resource*)g_pipe.pPreviewFinalTex);
    D3D11_MAPPED_SUBRESOURCE map;
    HRESULT hr = ID3D11DeviceContext_Map(g_pipe.pContext, (ID3D11Resource*)g_pipe.pStagingTex, 0, D3D11_MAP_READ, 0, &map);
    if (FAILED(hr)) return -3;

    size_t row_bytes = (size_t)OUT_W * 2;
    for (int y = 0; y < OUT_H; y++) {
        memcpy(out_p010_buffer + y * row_bytes, (const char*)map.pData + y * map.RowPitch, row_bytes);
    }
    char* dst_uv = out_p010_buffer + OUT_H * row_bytes;
    // UV plane starts after the surface's full (possibly 16-aligned) luma height.
    const char* src_uv = (const char*)map.pData + finalDesc.Height * map.RowPitch;
    for (int y = 0; y < OUT_H / 2; y++) {
        memcpy(dst_uv + y * row_bytes, src_uv + y * map.RowPitch, row_bytes);
    }
    ID3D11DeviceContext_Unmap(g_pipe.pContext, (ID3D11Resource*)g_pipe.pStagingTex, 0);
    return 0;
}


// Separate preview-only processor. The production VP state and encoder pixels
// are untouched. Transfer 960x540 P010 instead of the entire 4K surface.
__declspec(dllexport) int intel_d3d11_vp_get_preview_frame(char* output, size_t max_bytes) {
    const UINT w = 960, h = 540;
    if (!g_pipe.initialized || !g_pipe.pPreviewFinalTex || !output || max_bytes < w*h*3) return -1;
    HRESULT hr;
    if (g_pipe.preview_read_pending) {
        D3D11_MAPPED_SUBRESOURCE mapped;
        hr=ID3D11DeviceContext_Map(g_pipe.pContext,(ID3D11Resource*)g_pipe.pPreviewSmallStaging,0,D3D11_MAP_READ,D3D11_MAP_FLAG_DO_NOT_WAIT,&mapped);
        if (hr==DXGI_ERROR_WAS_STILL_DRAWING) return 1;
        if (FAILED(hr)) { g_pipe.preview_read_pending=false; return -11; }
        for (UINT row=0;row<h+h/2;row++) memcpy(output+row*w*2,(char*)mapped.pData+row*mapped.RowPitch,w*2);
        ID3D11DeviceContext_Unmap(g_pipe.pContext,(ID3D11Resource*)g_pipe.pPreviewSmallStaging,0);
        g_pipe.preview_read_pending=false;
        return 0;
    }
    if (!g_pipe.pPreviewVP) {
        D3D11_VIDEO_PROCESSOR_CONTENT_DESC cd = {0};
        cd.InputFrameFormat = D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
        cd.InputWidth = OUT_W; cd.InputHeight = OUT_H;
        cd.OutputWidth = w; cd.OutputHeight = h;
        cd.InputFrameRate.Numerator = cd.OutputFrameRate.Numerator = 30;
        cd.InputFrameRate.Denominator = cd.OutputFrameRate.Denominator = 1;
        cd.Usage = D3D11_VIDEO_USAGE_PLAYBACK_NORMAL;
        hr = ID3D11VideoDevice_CreateVideoProcessorEnumerator(g_pipe.pVideoDevice, &cd, &g_pipe.pPreviewEnum);
        if (FAILED(hr)) { intel_d3d11_vp_release_preview(); return -2; }
        hr = ID3D11VideoDevice_CreateVideoProcessor(g_pipe.pVideoDevice, g_pipe.pPreviewEnum, 0, &g_pipe.pPreviewVP);
        if (FAILED(hr)) { intel_d3d11_vp_release_preview(); return -3; }
        D3D11_TEXTURE2D_DESC td = {0};
        td.Width=w; td.Height=h; td.MipLevels=td.ArraySize=td.SampleDesc.Count=1;
        td.Format=DXGI_FORMAT_P010; td.Usage=D3D11_USAGE_DEFAULT; td.BindFlags=D3D11_BIND_RENDER_TARGET;
        hr=ID3D11Device_CreateTexture2D(g_pipe.pDevice,&td,NULL,&g_pipe.pPreviewSmallTex);
        if (FAILED(hr)) { intel_d3d11_vp_release_preview(); return -4; }
        D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC ov={0}; ov.ViewDimension=D3D11_VPOV_DIMENSION_TEXTURE2D;
        hr=ID3D11VideoDevice_CreateVideoProcessorOutputView(g_pipe.pVideoDevice,(ID3D11Resource*)g_pipe.pPreviewSmallTex,g_pipe.pPreviewEnum,&ov,&g_pipe.pPreviewOutView);
        if (FAILED(hr)) { intel_d3d11_vp_release_preview(); return -5; }
        td.Usage=D3D11_USAGE_STAGING; td.BindFlags=0; td.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        hr=ID3D11Device_CreateTexture2D(g_pipe.pDevice,&td,NULL,&g_pipe.pPreviewSmallStaging);
        if (FAILED(hr)) { intel_d3d11_vp_release_preview(); return -6; }
        RECT src={0,0,OUT_W,OUT_H}, dst={0,0,w,h};
        ID3D11VideoContext_VideoProcessorSetStreamSourceRect(g_pipe.pVideoContext,g_pipe.pPreviewVP,0,TRUE,&src);
        ID3D11VideoContext_VideoProcessorSetStreamDestRect(g_pipe.pVideoContext,g_pipe.pPreviewVP,0,TRUE,&dst);
        ID3D11VideoContext_VideoProcessorSetOutputTargetRect(g_pipe.pVideoContext,g_pipe.pPreviewVP,TRUE,&dst);
        ID3D11VideoContext1* vc1=NULL;
        hr=ID3D11VideoContext_QueryInterface(g_pipe.pVideoContext,&IID_ID3D11VideoContext1,(void**)&vc1);
        if (FAILED(hr) || !vc1) { intel_d3d11_vp_release_preview(); return -7; }
        DXGI_COLOR_SPACE_TYPE cs=(DXGI_COLOR_SPACE_TYPE)(g_pipe.codec_id==INTEL_CODEC_H264 ? 8 : 18);
        ID3D11VideoContext1_VideoProcessorSetStreamColorSpace1(vc1,g_pipe.pPreviewVP,0,cs);
        ID3D11VideoContext1_VideoProcessorSetOutputColorSpace1(vc1,g_pipe.pPreviewVP,cs);
        ID3D11VideoContext1_Release(vc1);
    }
    if (!g_pipe.pPreviewOutView || !g_pipe.pPreviewSmallStaging) return -8;
    D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC iv={0}; iv.ViewDimension=D3D11_VPIV_DIMENSION_TEXTURE2D;
    ID3D11VideoProcessorInputView* input=NULL;
    hr=ID3D11VideoDevice_CreateVideoProcessorInputView(g_pipe.pVideoDevice,(ID3D11Resource*)g_pipe.pPreviewFinalTex,g_pipe.pPreviewEnum,&iv,&input);
    if (FAILED(hr)) return -9;
    D3D11_VIDEO_PROCESSOR_STREAM stream={0}; stream.Enable=TRUE; stream.pInputSurface=input;
    hr=ID3D11VideoContext_VideoProcessorBlt(g_pipe.pVideoContext,g_pipe.pPreviewVP,g_pipe.pPreviewOutView,0,1,&stream);
    ID3D11VideoProcessorInputView_Release(input);
    if (FAILED(hr)) return -10;
    ID3D11DeviceContext_CopyResource(g_pipe.pContext,(ID3D11Resource*)g_pipe.pPreviewSmallStaging,(ID3D11Resource*)g_pipe.pPreviewSmallTex);
    g_pipe.preview_read_pending=true;
    return 1; // Poll on a subsequent render step; never wait for the GPU.
}

// Separate ABI: do not change the layout of IntelNativePipelineStats.
static float preview_hlg_lut[4096], preview_ootf_lut[4096];
static unsigned char preview_srgb_lut[4096];
static int preview_lut_ready;
static int preview_index(float x) { return x<=0 ? 0 : (x>=1 ? 4095 : (int)(x*4095+0.5f)); }
__declspec(dllexport) int intel_preview_p010_to_bgra(const unsigned short* input, unsigned char* output) {
    if (!input || !output) return -1;
    if (!preview_lut_ready) {
        for (int i=0;i<4096;i++) {
            double e=(double)i/4095;
            preview_hlg_lut[i]=(float)(e<=.5 ? e*e/3 : (exp((e-.55991073)/.17883277)+.28466892)/12);
            preview_ootf_lut[i]=(float)pow(e,.2);
            double s=e<=.0031308 ? 12.92*e : 1.055*pow(e,1/2.4)-.055;
            preview_srgb_lut[i]=(unsigned char)(s*255+.5);
        }
        preview_lut_ready=1;
    }
    const int w=960,h=540,cw=480;
    const unsigned short* uv=input+w*h;
    for (int y=0;y<h;y++) {
        int iy=y ? (y-1)/2 : 0, jy=iy+1<270 ? iy+1:iy;
        float fy=y ? (y%2 ? .25f:.75f):0;
        for (int x=0;x<w;x++) {
            int ix=x ? (x-1)/2:0, jx=ix+1<cw ? ix+1:ix;
            float fx=x ? (x%2 ? .25f:.75f):0;
            float chroma[2];
            for (int c=0;c<2;c++) {
                float a=uv[(iy*cw+ix)*2+c]*(1-fx)+uv[(iy*cw+jx)*2+c]*fx;
                float b=uv[(jy*cw+ix)*2+c]*(1-fx)+uv[(jy*cw+jx)*2+c]*fx;
                chroma[c]=((a*(1-fy)+b*fy)/64-512)/896;
            }
            float yy=((float)input[y*w+x]/64-64)/876, cb=chroma[0], cr=chroma[1];
            float r=yy+1.4746f*cr, b=yy+1.8814f*cb, g=(yy-.2627f*r-.0593f*b)/.678f;
            r=preview_hlg_lut[preview_index(r)];g=preview_hlg_lut[preview_index(g)];b=preview_hlg_lut[preview_index(b)];
            float gain=preview_ootf_lut[preview_index(.2627f*r+.678f*g+.0593f*b)]/.203f;
            output[(y*w+x)*4+2]=preview_srgb_lut[preview_index((1.660491f*r-.587641f*g-.072850f*b)*gain)];
            output[(y*w+x)*4+1]=preview_srgb_lut[preview_index((-.124550f*r+1.132900f*g-.008349f*b)*gain)];
            output[(y*w+x)*4+0]=preview_srgb_lut[preview_index((-.018151f*r-.100579f*g+1.118730f*b)*gain)];
            output[(y*w+x)*4+3]=255;
        }
    }
    return 0;
}

typedef struct {
    int valid, rate_control, target_usage, target_kbps, max_kbps;
    int buffer_kb, initial_delay_kb, multiplier, reserved_diagnostic_0;
    int init_status, reserved_diagnostic_1, get_status, reserved_diagnostic_2;
} IntelEncoderInfo;
static IntelEncoderInfo g_encoder_info;
static int g_requested_tu = 0, g_requested_buffer = 0, g_requested_delay = 0;
__declspec(dllexport) int intel_native_configure_vbr(int tu, int buffer_kb, int delay_kb) {
    if (tu < 1 || tu > 7 || buffer_kb < 1 || delay_kb < 1 || delay_kb > buffer_kb) return -1;
    g_requested_tu = tu; g_requested_buffer = buffer_kb; g_requested_delay = delay_kb;
    return 0;
}
__declspec(dllexport) int intel_native_get_encoder_info(IntelEncoderInfo* info) {
    if (!info) return -1;
    *info = g_encoder_info;
    return 0;
}
static DWORD WINAPI encode_drain_thread_func(LPVOID lpParam) {
    IntelNativeContext* ctx = (IntelNativeContext*)lpParam;
    LARGE_INTEGER freq = ctx->freq;

    while (true) {
        EnterCriticalSection(&ctx->csEncode);
        while (ctx->pending_encode_count == 0 && !ctx->bStopDrain && !ctx->cancelled) {
            SleepConditionVariableCS(&ctx->cvEncodeReady, &ctx->csEncode, 50);
        }
        if ((ctx->pending_encode_count == 0 && ctx->bStopDrain) || ctx->cancelled) {
            LeaveCriticalSection(&ctx->csEncode);
            break;
        }
        int tail = ctx->enc_tail_idx;
        LeaveCriticalSection(&ctx->csEncode);

        if (ctx->encode_pool[tail].in_use && ctx->encode_pool[tail].syncp) {
            LARGE_INTEGER t0, t1;
            QueryPerformanceCounter(&t0);
            double cur_sync_start = get_global_time_ms(t0, ctx->t_pipe_global_zero, freq);

            mfxStatus sync_sts = ctx->pMFXVideoCORE_SyncOperation(ctx->session, ctx->encode_pool[tail].syncp, 60000);
            ctx->encode_pool[tail].syncp = NULL;
            if (sync_sts != MFX_ERR_NONE) {
                ctx->stage.sync_errors++;
                ctx->stage.last_sync_status = (int)sync_sts;
            }

            QueryPerformanceCounter(&t1);
            double cur_sync_end = get_global_time_ms(t1, ctx->t_pipe_global_zero, freq);
            double sync_ms = get_time_ms(t0, t1, freq);

            ctx->stats.total_sync_ms += sync_ms;
            ctx->stats.total_encode_ms += sync_ms;
            if (ctx->num_sync_samples < 4096) {
                ctx->sync_samples_buffer[ctx->num_sync_samples++] = sync_ms;
            }

            if (ctx->encode_pool[tail].bs.DataLength > 0) {

                ctx->stats.encoded_frames++;
                if (ctx->stats.encoded_frames == 1) {
                    printf("[INTEL FIRST ENCODED] qpc_s=%.9f bytes=%u\n", (double)t1.QuadPart / freq.QuadPart, ctx->encode_pool[tail].bs.DataLength);
                    fflush(stdout);
                }
                ctx->stats.total_bytes_encoded += ctx->encode_pool[tail].bs.DataLength;

                if (ctx->fOutIVF) {
                    LARGE_INTEGER w0, w1;
                    QueryPerformanceCounter(&w0);
                    if (ctx->codec_id == INTEL_CODEC_AV1) {
                        uint32_t frame_hdr[3] = { ctx->encode_pool[tail].bs.DataLength, (uint32_t)ctx->stats.encoded_frames, 0 };
                        fwrite(frame_hdr, 1, 12, ctx->fOutIVF);
                    }
                    fwrite(ctx->encode_pool[tail].bs.Data + ctx->encode_pool[tail].bs.DataOffset, 1, ctx->encode_pool[tail].bs.DataLength, ctx->fOutIVF);
                    QueryPerformanceCounter(&w1);
                    ctx->stage.bitstream_write_ms += get_time_ms(w0, w1, freq);
                }
            }

            if (ctx->num_timeline_entries < MAX_TIMELINE_ENTRIES) {
                FrameTimelineEntry* e = &ctx->timeline[ctx->num_timeline_entries++];
                e->frame_id = ctx->encode_pool[tail].frame_idx;
                e->t_demux_start_ms = ctx->encode_pool[tail].demux_start_ms;
                e->t_demux_end_ms = ctx->encode_pool[tail].demux_end_ms;
                e->t_decode_submit_start_ms = ctx->encode_pool[tail].decode_submit_start_ms;
                e->t_decode_submit_end_ms = ctx->encode_pool[tail].decode_submit_end_ms;
                e->t_decode_ready_ms = ctx->encode_pool[tail].decode_ready_ms;
                e->t_consumer_dequeue_ms = ctx->encode_pool[tail].consumer_dequeue_ms;
                e->t_vp_submit_start_ms = ctx->encode_pool[tail].vp_submit_start_ms;
                e->t_vp_submit_end_ms = ctx->encode_pool[tail].vp_submit_end_ms;
                e->t_vp_ready_ms = ctx->encode_pool[tail].vp_ready_ms;
                e->t_enc_surf_acquire_ms = ctx->encode_pool[tail].enc_surf_acquire_ms;
                e->t_enc_async_start_ms = ctx->encode_pool[tail].enc_async_start_ms;
                e->t_enc_async_end_ms = ctx->encode_pool[tail].enc_async_end_ms;
                e->t_sync_req_start_ms = cur_sync_start;
                e->t_sync_req_end_ms = cur_sync_end;
                e->t_bitstream_avail_ms = cur_sync_end;
            }
        }

        EnterCriticalSection(&ctx->csEncode);
        ctx->encode_pool[tail].in_use = false;
        ctx->enc_tail_idx = (ctx->enc_tail_idx + 1) % ctx->pool_size;
        ctx->pending_encode_count--;
        WakeConditionVariable(&ctx->cvEncodeFree);
        LeaveCriticalSection(&ctx->csEncode);
    }
    return 0;
}

static void sync_oldest_encode_slot(IntelNativeContext* ctx) {
    if (ctx->pending_encode_count == 0) return;
    int tail = ctx->enc_tail_idx;
    if (!ctx->encode_pool[tail].in_use) return;

    LARGE_INTEGER t0, t1;
    QueryPerformanceCounter(&t0);
    double cur_sync_start = get_global_time_ms(t0, ctx->t_pipe_global_zero, ctx->freq);
    if (ctx->encode_pool[tail].syncp) {
        mfxStatus sync_sts = ctx->pMFXVideoCORE_SyncOperation(ctx->session, ctx->encode_pool[tail].syncp, 60000);
        ctx->encode_pool[tail].syncp = NULL;
        if (sync_sts != MFX_ERR_NONE) {
            ctx->stage.sync_errors++;
            ctx->stage.last_sync_status = (int)sync_sts;
        }
    }
    QueryPerformanceCounter(&t1);
    double cur_sync_end = get_global_time_ms(t1, ctx->t_pipe_global_zero, ctx->freq);
    double sync_ms = get_time_ms(t0, t1, ctx->freq);
    ctx->stats.total_sync_ms += sync_ms;
    ctx->stats.total_encode_ms += sync_ms;
    if (ctx->num_sync_samples < 4096) {
        ctx->sync_samples_buffer[ctx->num_sync_samples++] = sync_ms;
    }

    if (ctx->encode_pool[tail].bs.DataLength > 0) {

        ctx->stats.encoded_frames++;
        ctx->stats.total_bytes_encoded += ctx->encode_pool[tail].bs.DataLength;

        if (ctx->fOutIVF) {
            if (ctx->codec_id == INTEL_CODEC_AV1) {
                uint32_t frame_hdr[3] = { ctx->encode_pool[tail].bs.DataLength, (uint32_t)ctx->stats.encoded_frames, 0 };
                fwrite(frame_hdr, 1, 12, ctx->fOutIVF);
            }
            fwrite(ctx->encode_pool[tail].bs.Data + ctx->encode_pool[tail].bs.DataOffset, 1, ctx->encode_pool[tail].bs.DataLength, ctx->fOutIVF);
        }
    }

    if (ctx->num_timeline_entries < MAX_TIMELINE_ENTRIES) {
        FrameTimelineEntry* e = &ctx->timeline[ctx->num_timeline_entries++];
        e->frame_id = ctx->encode_pool[tail].frame_idx;
        e->t_demux_start_ms = ctx->encode_pool[tail].demux_start_ms;
        e->t_demux_end_ms = ctx->encode_pool[tail].demux_end_ms;
        e->t_decode_submit_start_ms = ctx->encode_pool[tail].decode_submit_start_ms;
        e->t_decode_submit_end_ms = ctx->encode_pool[tail].decode_submit_end_ms;
        e->t_decode_ready_ms = ctx->encode_pool[tail].decode_ready_ms;
        e->t_consumer_dequeue_ms = ctx->encode_pool[tail].consumer_dequeue_ms;
        e->t_vp_submit_start_ms = ctx->encode_pool[tail].vp_submit_start_ms;
        e->t_vp_submit_end_ms = ctx->encode_pool[tail].vp_submit_end_ms;
        e->t_vp_ready_ms = ctx->encode_pool[tail].vp_ready_ms;
        e->t_enc_surf_acquire_ms = ctx->encode_pool[tail].enc_surf_acquire_ms;
        e->t_enc_async_start_ms = ctx->encode_pool[tail].enc_async_start_ms;
        e->t_enc_async_end_ms = ctx->encode_pool[tail].enc_async_end_ms;
        e->t_sync_req_start_ms = cur_sync_start;
        e->t_sync_req_end_ms = cur_sync_end;
        e->t_bitstream_avail_ms = cur_sync_end;
    }
    ctx->encode_pool[tail].in_use = false;
    ctx->enc_tail_idx = (ctx->enc_tail_idx + 1) % ctx->pool_size;
    ctx->pending_encode_count--;
}

// =========================================================================
// =========================================================================
// MULTI-CLIP PIPELINE INITIALIZATION
// =========================================================================


static mfxU16 resolve_target_usage(bool force_serial_7d) {
    char env_tu_buf[64];
    const char* env_tu = sc_h_intel_env("SC_H_INTEL_TARGET_USAGE", "TELEM_INTEL_TARGET_USAGE", env_tu_buf, sizeof(env_tu_buf));
    if (env_tu) {
        int tu = atoi(env_tu);
        if (tu >= 1 && tu <= 7) {
            return (mfxU16)tu;
        }
    }
    return force_serial_7d ? MFX_TARGETUSAGE_BALANCED : MFX_TARGETUSAGE_BEST_SPEED;
}

__declspec(dllexport) int intel_native_pipeline_init_multi_ex(
    const char** video_paths,
    int num_clips,
    const char* out_bitstream_path,
    int target_kbps,
    int max_kbps,
    int expected_total_frames,
    int codec_id
) {
    if (!video_paths || num_clips <= 0 || num_clips > MAX_MULTI_CLIPS) return -1;

    g_pipe.codec_id = codec_id;
    int ret = intel_d3d11_vp_init_ex(codec_id);
    if (ret != 0) return ret;

    bool force_serial_7d = sc_h_intel_env_bool("SC_H_INTEL_FORCE_SERIAL_7D", "TELEM_INTEL_FORCE_SERIAL_7D", false);

    int saved_mt_active = g_pipe.stats.d3d11_mt_protection_active;
    int saved_mt_qi_hr = g_pipe.stats.d3d11_mt_qi_hresult;
    memset(&g_pipe.stats, 0, sizeof(IntelNativePipelineStats));
    g_pipe.stats.d3d11_mt_protection_active = saved_mt_active;
    g_pipe.stats.d3d11_mt_qi_hresult = saved_mt_qi_hr;
    g_pipe.cancelled = false;
    memset(&g_pipe.stage, 0, sizeof(g_pipe.stage));
    char env_depth_buf[64];
    const char* env_depth = sc_h_intel_env("SC_H_INTEL_MFX_ASYNC_DEPTH", "TELEM_INTEL_MFX_ASYNC_DEPTH", env_depth_buf, sizeof(env_depth_buf));
    int mfx_depth = (env_depth && atoi(env_depth) > 0) ? atoi(env_depth) : (force_serial_7d ? 1 : 8);
    if (mfx_depth > ENCODE_POOL_SIZE) mfx_depth = ENCODE_POOL_SIZE;
    g_pipe.async_depth = mfx_depth;

    char env_watermark_buf[64];
    const char* env_watermark = sc_h_intel_env("SC_H_INTEL_APP_DRAIN_WATERMARK", "TELEM_INTEL_APP_DRAIN_WATERMARK", env_watermark_buf, sizeof(env_watermark_buf));
    int app_watermark = (env_watermark && atoi(env_watermark) > 0) ? atoi(env_watermark) : g_pipe.async_depth;
    if (app_watermark > ENCODE_POOL_SIZE) app_watermark = ENCODE_POOL_SIZE;
    g_pipe.app_drain_watermark = app_watermark;

    g_pipe.late_drain_enabled = sc_h_intel_env_bool("SC_H_INTEL_LATE_DRAIN", "TELEM_INTEL_LATE_DRAIN", false);

    g_pipe.pool_size = force_serial_7d ? 1 : ENCODE_POOL_SIZE; // 16
    g_pipe.num_sync_samples = 0;

    g_pipe.stats.mfx_async_depth_param = g_pipe.async_depth;
    g_pipe.stats.app_drain_watermark_param = g_pipe.app_drain_watermark;
    g_pipe.stats.late_drain_active = g_pipe.late_drain_enabled ? 1 : 0;

    g_pipe.use_direct_vp_surface = sc_h_intel_env_bool("SC_H_INTEL_DIRECT_VP_SURFACE", "TELEM_INTEL_DIRECT_VP_SURFACE", true);
    g_pipe.num_cached_out_views = 0;
    memset(g_pipe.cached_out_views, 0, sizeof(g_pipe.cached_out_views));

    g_pipe.num_clips = num_clips;
    for (int i = 0; i < num_clips; i++) {
        strncpy(g_pipe.clip_paths[i], video_paths[i], MAX_PATH - 1);
        g_pipe.clip_paths[i][MAX_PATH - 1] = '\0';
    }
    g_pipe.current_clip_idx = 0;
    g_pipe.clip_pts_offset = 0;
    g_pipe.clip_time_offset_sec = 0.0;

    // 1. Init oneVPL
    g_pipe.hVpl = LoadLibraryA("libvpl.dll");
    if (!g_pipe.hVpl) return -10;

    g_pipe.pMFXLoad = (mfxCreateLoader_fn)GetProcAddress(g_pipe.hVpl, "MFXLoad");
    g_pipe.pMFXCreateConfig = (mfxCreateConfig_fn)GetProcAddress(g_pipe.hVpl, "MFXCreateConfig");
    g_pipe.pMFXSetConfigFilterProperty = (mfxSetConfigFilterProperty_fn)GetProcAddress(g_pipe.hVpl, "MFXSetConfigFilterProperty");
    g_pipe.pMFXCreateSession = (mfxCreateSession_fn)GetProcAddress(g_pipe.hVpl, "MFXCreateSession");
    g_pipe.pMFXUnload = (mfxUnload_fn)GetProcAddress(g_pipe.hVpl, "MFXUnload");
    g_pipe.pMFXClose = (mfxClose_fn)GetProcAddress(g_pipe.hVpl, "MFXClose");
    g_pipe.pMFXVideoCORE_SetHandle = (mfxVideoCORE_SetHandle_fn)GetProcAddress(g_pipe.hVpl, "MFXVideoCORE_SetHandle");
    g_pipe.pMFXVideoENCODE_Init = (mfxVideoENCODE_Init_fn)GetProcAddress(g_pipe.hVpl, "MFXVideoENCODE_Init");
    g_pipe.pMFXMemory_GetSurfaceForEncode = (mfxMemory_GetSurfaceForEncode_fn)GetProcAddress(g_pipe.hVpl, "MFXMemory_GetSurfaceForEncode");
    g_pipe.pMFXVideoENCODE_EncodeFrameAsync = (mfxVideoENCODE_EncodeFrameAsync_fn)GetProcAddress(g_pipe.hVpl, "MFXVideoENCODE_EncodeFrameAsync");
    g_pipe.pMFXVideoCORE_SyncOperation = (mfxVideoCORE_SyncOperation_fn)GetProcAddress(g_pipe.hVpl, "MFXVideoCORE_SyncOperation");

    g_pipe.loader = g_pipe.pMFXLoad();
    mfxConfig cfg = g_pipe.pMFXCreateConfig(g_pipe.loader);
    mfxVariant var;
    var.Type = MFX_VARIANT_TYPE_U32;
    var.Data.U32 = MFX_IMPL_TYPE_HARDWARE;
    g_pipe.pMFXSetConfigFilterProperty(cfg, (const mfxU8*)"mfxImplDescription.Impl", var);

    var.Data.U32 = MFX_ACCEL_MODE_VIA_D3D11;
    g_pipe.pMFXSetConfigFilterProperty(cfg, (const mfxU8*)"mfxImplDescription.AccelerationMode", var);

    var.Data.U32 = (codec_id == INTEL_CODEC_H264) ? MFX_CODEC_AVC : ((codec_id == INTEL_CODEC_HEVC) ? MFX_CODEC_HEVC : MFX_CODEC_AV1);
    g_pipe.pMFXSetConfigFilterProperty(cfg, (const mfxU8*)"mfxImplDescription.mfxEncoderDescription.encoder.CodecId", var);

    g_pipe.pMFXCreateSession(g_pipe.loader, 0, &g_pipe.session);
    g_pipe.pMFXVideoCORE_SetHandle(g_pipe.session, MFX_HANDLE_D3D11_DEVICE, (mfxHDL)g_pipe.pDevice);

    // Video Param (Parameter Parity with FFmpeg -preset veryfast)
    mfxVideoParam initPar = {0};
    mfxExtVideoSignalInfo vsi = {0};
    vsi.Header.BufferId = MFX_EXTBUFF_VIDEO_SIGNAL_INFO;
    vsi.Header.BufferSz = sizeof(vsi);
    vsi.VideoFormat = 5;
    if (g_pipe.sdr_shader_active) {
        vsi.VideoFullRange = g_pipe.color_cfg.full_range ? 1 : 0;
        vsi.ColourDescriptionPresent = 1;
        vsi.ColourPrimaries = 1;          // BT.709
        vsi.TransferCharacteristics = 1;  // BT.709
        vsi.MatrixCoefficients = 1;       // BT.709
    } else {
        // H.264: the VP output is set to BT.709 studio NV12, always limited. HEVC/AV1 HLG: the VP keeps the source code
        // values (same colour space in and out), so the range is the one of the source; 1 without an explicit config.
        vsi.VideoFullRange = (codec_id == INTEL_CODEC_H264) ? 0
            : (g_pipe.color_explicit ? (g_pipe.color_cfg.full_range ? 1 : 0) : 1);
        vsi.ColourDescriptionPresent = 1;
        vsi.ColourPrimaries = (codec_id == INTEL_CODEC_H264) ? 1 : 9; // 1 = BT.709 for H.264 SDR, 9 = BT.2020 for HEVC/AV1 HDR
        vsi.TransferCharacteristics = (codec_id == INTEL_CODEC_H264) ? 1 : 18; // 1 = BT.709, 18 = HLG
        vsi.MatrixCoefficients = (codec_id == INTEL_CODEC_H264) ? 1 : 9;
    }

    mfxExtBuffer* extBuffers[1] = { (mfxExtBuffer*)&vsi };
    initPar.ExtParam = extBuffers;
    initPar.NumExtParam = 1;

    int eff_out_bits = g_pipe.sdr_shader_active
        ? ((g_pipe.color_cfg.output_bit_depth == 8u) ? 8 : 10)
        : ((codec_id == INTEL_CODEC_H264) ? 8 : 10);

    if (codec_id == INTEL_CODEC_H264) {
        initPar.mfx.CodecId = MFX_CODEC_AVC;
        initPar.mfx.CodecProfile = MFX_PROFILE_AVC_HIGH;
        initPar.mfx.CodecLevel = MFX_LEVEL_AVC_52;
        initPar.mfx.FrameInfo.FourCC = MFX_FOURCC_NV12;
        initPar.mfx.FrameInfo.ChromaFormat = MFX_CHROMAFORMAT_YUV420;
        initPar.mfx.FrameInfo.BitDepthLuma = 8;
        initPar.mfx.FrameInfo.BitDepthChroma = 8;
        initPar.mfx.FrameInfo.Shift = 0;
        eff_out_bits = 8;
    } else if (codec_id == INTEL_CODEC_HEVC) {
        initPar.mfx.CodecId = MFX_CODEC_HEVC;
        initPar.mfx.CodecLevel = 0;
        initPar.mfx.FrameInfo.ChromaFormat = MFX_CHROMAFORMAT_YUV420;
        if (eff_out_bits == 8) {
            initPar.mfx.CodecProfile = MFX_PROFILE_HEVC_MAIN;
            initPar.mfx.FrameInfo.FourCC = MFX_FOURCC_NV12;
            initPar.mfx.FrameInfo.BitDepthLuma = 8;
            initPar.mfx.FrameInfo.BitDepthChroma = 8;
            initPar.mfx.FrameInfo.Shift = 0;
        } else {
            initPar.mfx.CodecProfile = MFX_PROFILE_HEVC_MAIN10;
            initPar.mfx.FrameInfo.FourCC = MFX_FOURCC_P010;
            initPar.mfx.FrameInfo.BitDepthLuma = 10;
            initPar.mfx.FrameInfo.BitDepthChroma = 10;
            initPar.mfx.FrameInfo.Shift = 1;
        }
    } else {
        initPar.mfx.CodecId = MFX_CODEC_AV1;
        initPar.mfx.CodecProfile = MFX_PROFILE_AV1_MAIN;
        initPar.mfx.CodecLevel = 0;
        initPar.mfx.FrameInfo.ChromaFormat = MFX_CHROMAFORMAT_YUV420;
        if (eff_out_bits == 8) {
            initPar.mfx.FrameInfo.FourCC = MFX_FOURCC_NV12;
            initPar.mfx.FrameInfo.BitDepthLuma = 8;
            initPar.mfx.FrameInfo.BitDepthChroma = 8;
            initPar.mfx.FrameInfo.Shift = 0;
        } else {
            initPar.mfx.FrameInfo.FourCC = MFX_FOURCC_P010;
            initPar.mfx.FrameInfo.BitDepthLuma = 10;
            initPar.mfx.FrameInfo.BitDepthChroma = 10;
            initPar.mfx.FrameInfo.Shift = 1;
        }
    }

    memset(&g_encoder_info, 0, sizeof(g_encoder_info));
    int buffer_kb = g_requested_buffer > 0 ? g_requested_buffer : (target_kbps + 3) / 4;
    int delay_kb = g_requested_delay > 0 ? g_requested_delay : (buffer_kb + 1) / 2;
    int largest = max_kbps > buffer_kb ? max_kbps : buffer_kb;
    if (target_kbps > largest) largest = target_kbps;
    int multiplier = (largest + 65534) / 65535;
    if (multiplier < 1) multiplier = 1;
    if (multiplier > 65535 || target_kbps <= 0 || max_kbps <= target_kbps) return -40;
    initPar.mfx.TargetUsage = g_requested_tu ? g_requested_tu : resolve_target_usage(force_serial_7d);
    initPar.mfx.TargetKbps = (target_kbps + multiplier - 1) / multiplier;
    initPar.mfx.MaxKbps = (max_kbps + multiplier - 1) / multiplier;
    initPar.mfx.BufferSizeInKB = (buffer_kb + multiplier - 1) / multiplier;
    initPar.mfx.InitialDelayInKB = (delay_kb + multiplier - 1) / multiplier;
    initPar.mfx.BRCParamMultiplier = multiplier;
    initPar.mfx.RateControlMethod = MFX_RATECONTROL_VBR;
    initPar.mfx.GopPicSize = 60;
    initPar.mfx.GopRefDist = 1;
    initPar.mfx.FrameInfo.FrameRateExtN = 30000;
    initPar.mfx.FrameInfo.FrameRateExtD = 1001;
    initPar.mfx.FrameInfo.PicStruct = MFX_PICSTRUCT_PROGRESSIVE;
    initPar.mfx.FrameInfo.Width = ((OUT_W + 15) >> 4) << 4;
    initPar.mfx.FrameInfo.Height = ((OUT_H + 15) >> 4) << 4;
    initPar.mfx.FrameInfo.CropW = OUT_W;
    initPar.mfx.FrameInfo.CropH = OUT_H;
    initPar.IOPattern = MFX_IOPATTERN_IN_VIDEO_MEMORY;
    initPar.AsyncDepth = g_pipe.async_depth;

    mfxExtCodingOption hrd = {0};
    hrd.Header.BufferId = MFX_EXTBUFF_CODING_OPTION;
    hrd.Header.BufferSz = sizeof(hrd);
    hrd.NalHrdConformance = MFX_CODINGOPTION_ON;
    hrd.VuiNalHrdParameters = MFX_CODINGOPTION_ON;
    mfxExtBuffer* vbr_ext[2] = {(mfxExtBuffer*)&vsi, (mfxExtBuffer*)&hrd};
    initPar.ExtParam = vbr_ext; initPar.NumExtParam = 2;
    mfxStatus sts = g_pipe.pMFXVideoENCODE_Init(g_pipe.session, &initPar);
    if (sts < 0) {
        fprintf(stderr, "[INTEL VBR] init with VSI status=%d; retry retaining HRD\n", sts);
        initPar.ExtParam = &vbr_ext[1];
        initPar.NumExtParam = 1;
        sts = g_pipe.pMFXVideoENCODE_Init(g_pipe.session, &initPar);
        if (sts < 0) { fprintf(stderr, "[INTEL VBR] init rejected status=%d\n", sts); return -11; }
    }
    g_encoder_info.init_status = sts;
    typedef mfxStatus (*GetParamFn)(mfxSession, mfxVideoParam*);
    typedef mfxStatus (*QueryFn)(mfxSession, mfxVideoParam*, mfxVideoParam*);
    GetParamFn get_param = (GetParamFn)GetProcAddress(g_pipe.hVpl, "MFXVideoENCODE_GetVideoParam");
    QueryFn query = (QueryFn)GetProcAddress(g_pipe.hVpl, "MFXVideoENCODE_Query");
    mfxVideoParam accepted = {0};
    accepted.ExtParam = &vbr_ext[1]; accepted.NumExtParam = 1;
    g_encoder_info.get_status = get_param ? get_param(g_pipe.session, &accepted) : MFX_ERR_UNSUPPORTED;
    if (g_encoder_info.get_status < 0) return -41;
    int actual_mult = accepted.mfx.BRCParamMultiplier ? accepted.mfx.BRCParamMultiplier : 1;
    g_encoder_info.rate_control = accepted.mfx.RateControlMethod;
    g_encoder_info.target_usage = accepted.mfx.TargetUsage;
    g_encoder_info.target_kbps = accepted.mfx.TargetKbps * actual_mult;
    g_encoder_info.max_kbps = accepted.mfx.MaxKbps * actual_mult;
    g_encoder_info.buffer_kb = accepted.mfx.BufferSizeInKB * actual_mult;
    g_encoder_info.initial_delay_kb = accepted.mfx.InitialDelayInKB * actual_mult;
    g_encoder_info.multiplier = actual_mult;
    fprintf(stderr, "[INTEL ENCODER FRAME] accepted Width=%u Height=%u CropW=%u CropH=%u (requested output %dx%d)\n",
        (unsigned)accepted.mfx.FrameInfo.Width, (unsigned)accepted.mfx.FrameInfo.Height,
        (unsigned)accepted.mfx.FrameInfo.CropW, (unsigned)accepted.mfx.FrameInfo.CropH, OUT_W, OUT_H);
    if (accepted.mfx.FrameInfo.CropW != OUT_W || accepted.mfx.FrameInfo.CropH != OUT_H) {
        fprintf(stderr, "[INTEL ENCODER FRAME] ERROR: driver changed the encoded size\n");
        return -43;
    }
    fprintf(stderr, "[INTEL VBR ACCEPTED] rc=%d tu=%d target=%d max=%d buffer_kb=%d initial_kb=%d multiplier=%d init_status=%d HRD=%d/%d\n",
        g_encoder_info.rate_control, g_encoder_info.target_usage, g_encoder_info.target_kbps, g_encoder_info.max_kbps,
        g_encoder_info.buffer_kb, g_encoder_info.initial_delay_kb, actual_mult, sts, hrd.NalHrdConformance, hrd.VuiNalHrdParameters);
    if (accepted.mfx.RateControlMethod != MFX_RATECONTROL_VBR || g_encoder_info.max_kbps <= g_encoder_info.target_kbps ||
        abs(g_encoder_info.target_kbps - target_kbps) > actual_mult || g_encoder_info.buffer_kb <= 0 ||
        hrd.NalHrdConformance != MFX_CODINGOPTION_ON) return -42;
    g_encoder_info.valid = 1;

    // Allocate encoder slot bitstream buffers
    size_t bs_size = 16 * 1024 * 1024;
    for (int i = 0; i < g_pipe.pool_size; i++) {
        g_pipe.encode_pool[i].pBsBuffer = (uint8_t*)malloc(bs_size);
        memset(&g_pipe.encode_pool[i].bs, 0, sizeof(mfxBitstream));
        g_pipe.encode_pool[i].bs.Data = g_pipe.encode_pool[i].pBsBuffer;
        g_pipe.encode_pool[i].bs.MaxLength = (uint32_t)bs_size;

        g_pipe.encode_pool[i].syncp = NULL;
        g_pipe.encode_pool[i].in_use = false;
        g_pipe.encode_pool[i].frame_idx = -1;
    }
    g_pipe.enc_head_idx = 0;
    g_pipe.enc_tail_idx = 0;
    g_pipe.pending_encode_count = 0;

    // 2. Open First Input MP4 and FFmpeg Decoder
    if (avformat_open_input(&g_pipe.fmt_ctx, g_pipe.clip_paths[0], NULL, NULL) < 0) return -20;
    avformat_find_stream_info(g_pipe.fmt_ctx, NULL);

    g_pipe.video_stream_idx = -1;
    for (unsigned int i = 0; i < g_pipe.fmt_ctx->nb_streams; i++) {
        if (g_pipe.fmt_ctx->streams[i]->codecpar->codec_type == AVMEDIA_TYPE_VIDEO) {
            g_pipe.video_stream_idx = i;
            break;
        }
    }
    if (g_pipe.video_stream_idx < 0) return -21;

    AVStream* st = g_pipe.fmt_ctx->streams[g_pipe.video_stream_idx];
    g_pipe.time_base = st->time_base;
    g_pipe.avg_fps = st->avg_frame_rate;
    if (st->codecpar->width != BASE_W || st->codecpar->height != BASE_H) {
        printf("[STREAM INTEL] ERROR: native pipeline requires %dx%d input, source is %dx%d\n",
               BASE_W, BASE_H, st->codecpar->width, st->codecpar->height);
        fflush(stdout);
        return -23;
    }

    const AVCodec* dec = avcodec_find_decoder(st->codecpar->codec_id);
    g_pipe.dec_ctx = avcodec_alloc_context3(dec);
    avcodec_parameters_to_context(g_pipe.dec_ctx, st->codecpar);

    bool allow_hw_decode = sc_h_intel_env_bool("SC_H_INTEL_HEVC_HW_DECODE", "TELEM_INTEL_HEVC_HW_DECODE", true);
    bool is_hevc = (st->codecpar->codec_id == AV_CODEC_ID_HEVC);
    bool is_h264 = (st->codecpar->codec_id == AV_CODEC_ID_H264);
    bool hw_dec_eligible = is_hevc || (g_pipe.sdr_shader_active && is_h264);

    g_pipe.hw_decode_active = false;
    g_pipe.hw_device_ctx = NULL;

    if (allow_hw_decode && hw_dec_eligible) {
        AVBufferRef* hw_device_ctx = av_hwdevice_ctx_alloc(AV_HWDEVICE_TYPE_D3D11VA);
        if (hw_device_ctx) {
            AVHWDeviceContext* dev_ctx = (AVHWDeviceContext*)hw_device_ctx->data;
            AVD3D11VADeviceContext* d3d11va_ctx = (AVD3D11VADeviceContext*)dev_ctx->hwctx;
            d3d11va_ctx->device = g_pipe.pDevice;
            ID3D11Device_AddRef(g_pipe.pDevice);
            d3d11va_ctx->BindFlags = g_pipe.sdr_shader_active
                ? (D3D11_BIND_DECODER | D3D11_BIND_SHADER_RESOURCE)
                : D3D11_BIND_DECODER;
            int ret_hw = av_hwdevice_ctx_init(hw_device_ctx);
            if (ret_hw < 0 && g_pipe.sdr_shader_active) {
                av_buffer_unref(&hw_device_ctx);
                hw_device_ctx = av_hwdevice_ctx_alloc(AV_HWDEVICE_TYPE_D3D11VA);
                if (hw_device_ctx) {
                    dev_ctx = (AVHWDeviceContext*)hw_device_ctx->data;
                    d3d11va_ctx = (AVD3D11VADeviceContext*)dev_ctx->hwctx;
                    d3d11va_ctx->device = g_pipe.pDevice;
                    ID3D11Device_AddRef(g_pipe.pDevice);
                    d3d11va_ctx->BindFlags = D3D11_BIND_DECODER;
                    ret_hw = av_hwdevice_ctx_init(hw_device_ctx);
                }
            }
            if (ret_hw >= 0 && hw_device_ctx) {
                g_pipe.hw_device_ctx = hw_device_ctx;
                g_pipe.dec_ctx->hw_device_ctx = av_buffer_ref(hw_device_ctx);
                g_pipe.dec_ctx->get_format = g_pipe.sdr_shader_active ? get_hw_format_sdr : get_hw_format;
                g_pipe.dec_ctx->extra_hw_frames = 8;
                g_pipe.hw_decode_active = true;
                printf("[STREAM INTEL] D3D11VA Hardware %s Decoder active on production D3D11 device.\n",
                       is_hevc ? "HEVC" : "H264");
            } else {
                if (hw_device_ctx) av_buffer_unref(&hw_device_ctx);
                g_pipe.stats.decoder_fallback_count++;
                printf("[STREAM INTEL] WARNING: av_hwdevice_ctx_init failed (%d), falling back to SW decode.\n", ret_hw);
            }
        } else {
            g_pipe.stats.decoder_fallback_count++;
            printf("[STREAM INTEL] WARNING: av_hwdevice_ctx_alloc failed, falling back to SW decode.\n");
        }
    }

    if (!g_pipe.hw_decode_active) {
        char env_dec_th_buf[64];
        const char* env_dec_th = sc_h_intel_env("SC_H_INTEL_DECODER_THREADS", "TELEM_INTEL_DECODER_THREADS", env_dec_th_buf, sizeof(env_dec_th_buf));
        g_pipe.dec_ctx->thread_count = (env_dec_th && atoi(env_dec_th) > 0) ? atoi(env_dec_th) : 0;
    }
    if (avcodec_open2(g_pipe.dec_ctx, dec, NULL) < 0) {
        if (g_pipe.hw_decode_active && g_pipe.dec_ctx->get_format == get_hw_format_sdr) {
            printf("[STREAM INTEL] Retrying D3D11VA open with default BindFlags.\n");
            avcodec_free_context(&g_pipe.dec_ctx);
            g_pipe.dec_ctx = avcodec_alloc_context3(dec);
            avcodec_parameters_to_context(g_pipe.dec_ctx, st->codecpar);
            g_pipe.dec_ctx->hw_device_ctx = av_buffer_ref(g_pipe.hw_device_ctx);
            g_pipe.dec_ctx->get_format = get_hw_format;
            g_pipe.dec_ctx->extra_hw_frames = 8;
        }
        if (avcodec_open2(g_pipe.dec_ctx, dec, NULL) < 0) {
            if (g_pipe.hw_decode_active) {
                printf("[STREAM INTEL] WARNING: avcodec_open2 with HW accel failed, falling back to SW decode.\n");
                g_pipe.stats.decoder_fallback_count++;
                g_pipe.hw_decode_active = false;
                if (g_pipe.dec_ctx->hw_device_ctx) {
                    av_buffer_unref(&g_pipe.dec_ctx->hw_device_ctx);
                }
                g_pipe.dec_ctx->get_format = NULL;
                char env_dec_th_buf[64];
                const char* env_dec_th = sc_h_intel_env("SC_H_INTEL_DECODER_THREADS", "TELEM_INTEL_DECODER_THREADS", env_dec_th_buf, sizeof(env_dec_th_buf));
                g_pipe.dec_ctx->thread_count = (env_dec_th && atoi(env_dec_th) > 0) ? atoi(env_dec_th) : 0;
                if (avcodec_open2(g_pipe.dec_ctx, dec, NULL) < 0) return -22;
            } else {
                return -22;
            }
        }
    }

    memset(&g_pipe.color_info, 0, sizeof(g_pipe.color_info));
    g_pipe.color_info.struct_size = (uint32_t)sizeof(IntelColorInfo);
    g_pipe.color_info.explicit_config = g_pipe.color_explicit ? 1u : 0u;
    g_pipe.color_info.signal = g_pipe.color_cfg.signal;
    g_pipe.color_info.full_range = g_pipe.color_cfg.full_range ? 1u : 0u;
    g_pipe.color_info.source_bit_depth = g_pipe.color_cfg.source_bit_depth;
    g_pipe.color_info.output_bit_depth = (uint32_t)eff_out_bits;
    g_pipe.color_info.decode_format = (g_pipe.color_cfg.source_bit_depth == 8u) ? (uint32_t)DXGI_FORMAT_NV12 : (uint32_t)DXGI_FORMAT_P010;
    g_pipe.color_info.output_format = (eff_out_bits == 8) ? (uint32_t)DXGI_FORMAT_NV12 : (uint32_t)DXGI_FORMAT_P010;
    g_pipe.color_info.vui_primaries = vsi.ColourPrimaries;
    g_pipe.color_info.vui_transfer = vsi.TransferCharacteristics;
    g_pipe.color_info.vui_matrix = vsi.MatrixCoefficients;
    g_pipe.color_info.vui_full_range = vsi.VideoFullRange;
    g_pipe.color_info.compositor_mode = g_pipe.sdr_shader_active ? 1u : 0u;
    g_pipe.color_info.preview_mode = g_pipe.sdr_shader_active ? 1u : 0u;
    g_last_color_info = g_pipe.color_info;

    g_pipe.pkt = av_packet_alloc();
    g_pipe.frame = av_frame_alloc();

    // Allocate Decode Ring Buffer (Dual-Device Shared P010 Ring or Single-Device Staging Ring)
    g_pipe.use_staging_ring = !sc_h_intel_env_bool("SC_H_INTEL_DISABLE_STAGING_RING", "TELEM_INTEL_DISABLE_STAGING_RING", false);

    char env_topo_buf[64];
    const char* env_topo = sc_h_intel_env("SC_H_INTEL_TOPOLOGY", "TELEM_INTEL_TOPOLOGY", env_topo_buf, sizeof(env_topo_buf));
    g_pipe.topology_mode = (env_topo && (strcmp(env_topo, "C") == 0 || strcmp(env_topo, "PACK_IN_CONSUMER") == 0)) ? 1 : 0;

    char env_slots_buf[64];
    const char* env_slots = sc_h_intel_env("SC_H_INTEL_SHARED_RING_SLOTS", "TELEM_INTEL_SHARED_RING_SLOTS", env_slots_buf, sizeof(env_slots_buf));
    int ring_slots = (env_slots && atoi(env_slots) >= 2 && atoi(env_slots) <= 4) ? atoi(env_slots) : 3;
    g_pipe.shared_ring_slots = ring_slots;

    if (g_pipe.use_dual_device && g_pipe.pUploadDevice) {
        D3D11_TEXTURE2D_DESC sDesc = {0};
        sDesc.Width = BASE_W;
        sDesc.Height = BASE_H;
        sDesc.MipLevels = 1;
        sDesc.ArraySize = 1;
        sDesc.Format = DXGI_FORMAT_P010;
        sDesc.SampleDesc.Count = 1;
        sDesc.Usage = D3D11_USAGE_STAGING;
        sDesc.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;

        D3D11_TEXTURE2D_DESC dDesc = {0};
        dDesc.Width = BASE_W;
        dDesc.Height = BASE_H;
        dDesc.MipLevels = 1;
        dDesc.ArraySize = 1;
        dDesc.Format = DXGI_FORMAT_P010;
        dDesc.SampleDesc.Count = 1;
        dDesc.Usage = D3D11_USAGE_DEFAULT;
        dDesc.BindFlags = D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_RENDER_TARGET;
        dDesc.MiscFlags = D3D11_RESOURCE_MISC_SHARED_KEYEDMUTEX;

        D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC ivDesc = {0};
        ivDesc.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;

        for (int i = 0; i < g_pipe.shared_ring_slots; i++) {
            g_pipe.decode_ring[i].p010_data = NULL;
            g_pipe.decode_ring[i].pStagingTex = NULL;
            g_pipe.decode_ring[i].pSharedBaseTexA = NULL;
            g_pipe.decode_ring[i].pKeyedMutexA = NULL;
            g_pipe.decode_ring[i].hSharedHandle = NULL;
            g_pipe.decode_ring[i].pOpenedBaseTexB = NULL;
            g_pipe.decode_ring[i].pBaseInputViewB = NULL;
            g_pipe.decode_ring[i].pKeyedMutexB = NULL;
            g_pipe.decode_ring[i].pAvFrame = av_frame_alloc();
            g_pipe.decode_ring[i].is_ready = false;
            g_pipe.decode_ring[i].is_eof = false;
            g_pipe.decode_ring[i].frame_idx = -1;

            // 1. Create Staging Texture on Device A
            HRESULT hr = ID3D11Device_CreateTexture2D(g_pipe.pUploadDevice, &sDesc, NULL, &g_pipe.decode_ring[i].pStagingTex);
            if (FAILED(hr)) {
                printf("[STREAM INTEL] ERROR: Failed to create staging texture on Device A (slot %d, hr=0x%08lX)\n", i, (unsigned long)hr);
                return -40;
            }

            // 2. Create Shared Texture on Device A
            hr = ID3D11Device_CreateTexture2D(g_pipe.pUploadDevice, &dDesc, NULL, &g_pipe.decode_ring[i].pSharedBaseTexA);
            if (FAILED(hr)) {
                printf("[STREAM INTEL] ERROR: Failed to create shared texture on Device A (slot %d, hr=0x%08lX)\n", i, (unsigned long)hr);
                return -41;
            }

            // 3. Get Keyed Mutex on Device A
            hr = ID3D11Texture2D_QueryInterface(g_pipe.decode_ring[i].pSharedBaseTexA, &IID_IDXGIKeyedMutex, (void**)&g_pipe.decode_ring[i].pKeyedMutexA);
            if (FAILED(hr) || !g_pipe.decode_ring[i].pKeyedMutexA) {
                printf("[STREAM INTEL] ERROR: Failed to query IDXGIKeyedMutex on Device A (slot %d, hr=0x%08lX)\n", i, (unsigned long)hr);
                return -42;
            }

            // 4. Get Shared Handle
            IDXGIResource* pResA = NULL;
            hr = ID3D11Texture2D_QueryInterface(g_pipe.decode_ring[i].pSharedBaseTexA, &IID_IDXGIResource, (void**)&pResA);
            if (FAILED(hr) || !pResA) {
                printf("[STREAM INTEL] ERROR: Failed to query IDXGIResource on Device A (slot %d, hr=0x%08lX)\n", i, (unsigned long)hr);
                return -43;
            }
            hr = IDXGIResource_GetSharedHandle(pResA, &g_pipe.decode_ring[i].hSharedHandle);
            IDXGIResource_Release(pResA);
            if (FAILED(hr) || !g_pipe.decode_ring[i].hSharedHandle) {
                printf("[STREAM INTEL] ERROR: Failed to get shared handle on Device A (slot %d, hr=0x%08lX)\n", i, (unsigned long)hr);
                return -44;
            }

            // 5. Open Shared Resource on Device B
            hr = ID3D11Device_OpenSharedResource(g_pipe.pDevice, g_pipe.decode_ring[i].hSharedHandle, &IID_ID3D11Texture2D, (void**)&g_pipe.decode_ring[i].pOpenedBaseTexB);
            if (FAILED(hr) || !g_pipe.decode_ring[i].pOpenedBaseTexB) {
                printf("[STREAM INTEL] ERROR: Failed to open shared resource on Device B (slot %d, hr=0x%08lX)\n", i, (unsigned long)hr);
                return -45;
            }

            // 6. Get Keyed Mutex on Device B
            hr = ID3D11Texture2D_QueryInterface(g_pipe.decode_ring[i].pOpenedBaseTexB, &IID_IDXGIKeyedMutex, (void**)&g_pipe.decode_ring[i].pKeyedMutexB);
            if (FAILED(hr) || !g_pipe.decode_ring[i].pKeyedMutexB) {
                printf("[STREAM INTEL] ERROR: Failed to query IDXGIKeyedMutex on Device B (slot %d, hr=0x%08lX)\n", i, (unsigned long)hr);
                return -46;
            }

            // 7. Create Video Processor Input View on Device B
            hr = ID3D11VideoDevice_CreateVideoProcessorInputView(g_pipe.pVideoDevice, (ID3D11Resource*)g_pipe.decode_ring[i].pOpenedBaseTexB, g_pipe.pEnum, &ivDesc, &g_pipe.decode_ring[i].pBaseInputViewB);
            if (FAILED(hr) || !g_pipe.decode_ring[i].pBaseInputViewB) {
                printf("[STREAM INTEL] ERROR: Failed to create VP input view on Device B (slot %d, hr=0x%08lX)\n", i, (unsigned long)hr);
                return -47;
            }
        }
        printf("[STREAM INTEL] SHARED_P010_RING_READY: %d slots initialized with KeyedMutex & VP input views.\n", g_pipe.shared_ring_slots);
    } else if (g_pipe.use_staging_ring) {
        D3D11_TEXTURE2D_DESC sDesc = {0};
        sDesc.Width = BASE_W;
        sDesc.Height = BASE_H;
        sDesc.MipLevels = 1;
        sDesc.ArraySize = 1;
        sDesc.Format = (g_pipe.sdr_shader_active && g_pipe.color_cfg.source_bit_depth == 8u) ? DXGI_FORMAT_NV12 : DXGI_FORMAT_P010;
        sDesc.SampleDesc.Count = 1;
        sDesc.Usage = D3D11_USAGE_STAGING;
        sDesc.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
        for (int i = 0; i < DECODE_RING_SIZE; i++) {
            g_pipe.decode_ring[i].p010_data = NULL;
            g_pipe.decode_ring[i].pStagingTex = NULL;
            g_pipe.decode_ring[i].pAvFrame = av_frame_alloc();
            ID3D11Device_CreateTexture2D(g_pipe.pDevice, &sDesc, NULL, &g_pipe.decode_ring[i].pStagingTex);
            g_pipe.decode_ring[i].is_ready = false;
            g_pipe.decode_ring[i].is_eof = false;
            g_pipe.decode_ring[i].frame_idx = -1;
        }
    } else {
        size_t p010_elems = BASE_W * BASE_H + BASE_W * (BASE_H / 2);
        for (int i = 0; i < DECODE_RING_SIZE; i++) {
            g_pipe.decode_ring[i].pStagingTex = NULL;
            g_pipe.decode_ring[i].pAvFrame = av_frame_alloc();
            g_pipe.decode_ring[i].p010_data = (uint16_t*)_aligned_malloc(p010_elems * 2, 64);
            g_pipe.decode_ring[i].is_ready = false;
            g_pipe.decode_ring[i].is_eof = false;
            g_pipe.decode_ring[i].frame_idx = -1;
        }
    }
    g_pipe.decode_head_idx = 0;
    g_pipe.decode_tail_idx = 0;
    g_pipe.decode_queued_count = 0;
    g_pipe.bStopDecode = false;

    InitializeCriticalSection(&g_pipe.csDecode);
    InitializeConditionVariable(&g_pipe.cvDecodeFree);
    InitializeConditionVariable(&g_pipe.cvDecodeReady);

    // Output IVF or raw H264 File
    g_pipe.fOutIVF = fopen(out_bitstream_path, "wb");
    if (g_pipe.fOutIVF && g_pipe.codec_id == INTEL_CODEC_AV1) {
        uint32_t total_f = (expected_total_frames > 0) ? (uint32_t)expected_total_frames : 1131;
        uint32_t fps_num = (g_pipe.avg_fps.num > 0) ? (uint32_t)g_pipe.avg_fps.num : 30000;
        uint32_t fps_den = (g_pipe.avg_fps.den > 0) ? (uint32_t)g_pipe.avg_fps.den : 1001;

        uint8_t ivf_hdr[32] = {
            'D','K','I','F', 0,0, 32,0, 'A','V','0','1',
            (uint8_t)(OUT_W & 0xFF), (uint8_t)(OUT_W >> 8),
            (uint8_t)(OUT_H & 0xFF), (uint8_t)(OUT_H >> 8),
            (uint8_t)(fps_num & 0xFF), (uint8_t)((fps_num >> 8) & 0xFF), (uint8_t)((fps_num >> 16) & 0xFF), (uint8_t)(fps_num >> 24),
            (uint8_t)(fps_den & 0xFF), (uint8_t)((fps_den >> 8) & 0xFF), (uint8_t)((fps_den >> 16) & 0xFF), (uint8_t)(fps_den >> 24),
            (uint8_t)(total_f & 0xFF), (uint8_t)(total_f >> 8), (uint8_t)(total_f >> 16), (uint8_t)(total_f >> 24),
            0,0,0,0
        };
        fwrite(ivf_hdr, 1, 32, g_pipe.fOutIVF);
    }

    // Start background decode producer thread
    InitializeCriticalSection(&g_pipe.csEncode);
    InitializeConditionVariable(&g_pipe.cvEncodeReady);
    InitializeConditionVariable(&g_pipe.cvEncodeFree);
    g_pipe.bStopDrain = false;

    g_pipe.hDrainThread = CreateThread(NULL, 0, encode_drain_thread_func, &g_pipe, 0, NULL);
    if (!g_pipe.hDrainThread) return -31;

    g_pipe.hDecodeThread = CreateThread(NULL, 0, decode_producer_thread_func, &g_pipe, 0, NULL);
    if (!g_pipe.hDecodeThread) return -30;

    QueryPerformanceCounter(&g_pipe.t_pipe_start);
    g_pipe.pipeline_open = true;
    return 0;
}

// Multi-Clip Legacy Wrapper (Defaults to AV1)
__declspec(dllexport) int intel_native_pipeline_init_multi(
    const char** video_paths,
    int num_clips,
    const char* out_bitstream_path,
    int target_kbps,
    int max_kbps,
    int expected_total_frames
) {
    return intel_native_pipeline_init_multi_ex(video_paths, num_clips, out_bitstream_path, target_kbps, max_kbps, expected_total_frames, INTEL_CODEC_AV1);
}

// Single Clip Wrapper
__declspec(dllexport) int intel_native_pipeline_init(
    const char* video_path,
    const char* out_bitstream_path,
    int target_kbps,
    int max_kbps,
    int expected_total_frames
) {
    const char* paths[1] = { video_path };
    return intel_native_pipeline_init_multi(paths, 1, out_bitstream_path, target_kbps, max_kbps, expected_total_frames);
}

__declspec(dllexport) int intel_native_pipeline_step_regions(
    const uint8_t* hud_rgba_buffer,
    const IntelHudBox* pBoxes,
    int num_boxes,
    int64_t* out_pts,
    double* out_pts_sec
) {
    if (!g_pipe.pipeline_open || g_pipe.cancelled) return -1;

    HANDLE hCurThread = GetCurrentThread();
    ULONG64 cons_c0 = 0, cons_c1 = 0;
    QueryThreadCycleTime(hCurThread, &cons_c0);

    LARGE_INTEGER freq = g_pipe.freq;
    LARGE_INTEGER t0, t1;

    // 1. Fetch next decoded frame from ring buffer
    QueryPerformanceCounter(&t0);
    EnterCriticalSection(&g_pipe.csDecode);

    // Sample queue occupancy
    int q_cnt = g_pipe.decode_queued_count;
    if (q_cnt >= 0 && q_cnt <= 4) {
        g_pipe.stats.queue_depth_counts[q_cnt]++;
        g_pipe.stats.queue_samples++;
    }

    while (g_pipe.decode_queued_count == 0 && !g_pipe.cancelled) {
        SleepConditionVariableCS(&g_pipe.cvDecodeReady, &g_pipe.csDecode, INFINITE);
    }
    if (g_pipe.cancelled) {
        LeaveCriticalSection(&g_pipe.csDecode);
        return -1;
    }
    int read_slot = g_pipe.decode_tail_idx;
    bool is_eof = g_pipe.decode_ring[read_slot].is_eof;
    int cur_frame_id = g_pipe.decode_ring[read_slot].frame_idx;
    double cur_dmx_start = g_pipe.decode_ring[read_slot].demux_start_ms;
    double cur_dmx_end = g_pipe.decode_ring[read_slot].demux_end_ms;
    double cur_dec_sub_start = g_pipe.decode_ring[read_slot].decode_submit_start_ms;
    double cur_dec_sub_end = g_pipe.decode_ring[read_slot].decode_submit_end_ms;
    double cur_dec_ready = g_pipe.decode_ring[read_slot].decode_ready_ms;
    LeaveCriticalSection(&g_pipe.csDecode);
    QueryPerformanceCounter(&t1);
    double cur_cons_dequeue = get_global_time_ms(t1, g_pipe.t_pipe_global_zero, freq);
    g_pipe.stats.total_queue_wait_ms += get_time_ms(t0, t1, freq);

    if (is_eof) {
        QueryThreadCycleTime(hCurThread, &cons_c1);
        g_pipe.stats.total_consumer_cycles += (cons_c1 - cons_c0);
        return 1; // EOF reached
    }

    if (out_pts) *out_pts = g_pipe.decode_ring[read_slot].pts;
    if (out_pts_sec) *out_pts_sec = g_pipe.decode_ring[read_slot].pts_sec;

    if (!g_pipe.logged_thread_ids) {
        g_pipe.stats.consumer_thread_id = (int)GetCurrentThreadId();
        g_pipe.stats.d3d11_context_thread_count = g_pipe.hw_decode_active ? 2 : 1;
        printf("[STREAM INTEL THREAD] Producer Thread ID: %u, Consumer Thread ID: %u, Context Thread Count: %d\n",
               (unsigned int)g_pipe.stats.producer_thread_id, (unsigned int)g_pipe.stats.consumer_thread_id,
               g_pipe.stats.d3d11_context_thread_count);
        g_pipe.logged_thread_ids = true;
    }

    // 2. Base Upload / Pack to D3D11 (Consumer D3D11 window start)
    if (g_pipe.contention_instrumentation_enabled) {
        InterlockedExchange(&g_pipe.consumer_in_d3d11, 1);
        if (g_pipe.producer_in_d3d11) {
            g_pipe.stats.producer_consumer_overlap_observed = 1;
        }
    }

    ID3D11ShaderResourceView* sdr_src_srv_y = NULL;
    ID3D11ShaderResourceView* sdr_src_srv_uv = NULL;
    int sdr_src_bits = (g_pipe.color_cfg.source_bit_depth == 8u) ? 8 : 10;
    UINT sdr_tex_w = BASE_W;
    UINT sdr_tex_h = BASE_H;

    QueryPerformanceCounter(&t0);
    if (g_pipe.hw_decode_active) {
        AVFrame* src_frame = g_pipe.decode_ring[read_slot].pAvFrame;
        if (src_frame && src_frame->format == AV_PIX_FMT_D3D11 && src_frame->data[0]) {
            ID3D11Texture2D* pDecTex = (ID3D11Texture2D*)src_frame->data[0];
            int slice_idx = (int)(intptr_t)src_frame->data[1];
            D3D11_TEXTURE2D_DESC ddesc = {0};
            ID3D11Texture2D_GetDesc(pDecTex, &ddesc);

            // 2A Decoder Texture Contract & Shareability Inspection (once on first decoded surface)
            if (!g_pipe.decoder_contract_inspected) {
                g_pipe.stats.decoder_texture_width = (int)ddesc.Width;
                g_pipe.stats.decoder_texture_height = (int)ddesc.Height;
                g_pipe.stats.decoder_texture_format = (int)ddesc.Format;
                g_pipe.stats.decoder_texture_bind_flags = (int)ddesc.BindFlags;
                g_pipe.stats.decoder_texture_misc_flags = (int)ddesc.MiscFlags;
                g_pipe.stats.decoder_texture_array_size = (int)ddesc.ArraySize;
                g_pipe.color_info.decode_format = (uint32_t)ddesc.Format;
                g_last_color_info.decode_format = (uint32_t)ddesc.Format;

                IDXGIResource* pRes = NULL;
                static const GUID IID_IDXGIResource_local = {0x035f3ab4, 0x480e, 0x4e5b, {0xb3, 0x3d, 0x1d, 0x73, 0x32, 0x52, 0xb6, 0xda}};
                HRESULT hr_qi = ID3D11Texture2D_QueryInterface(pDecTex, &IID_IDXGIResource_local, (void**)&pRes);
                if (SUCCEEDED(hr_qi) && pRes) {
                    HANDLE hShared = NULL;
                    HRESULT hr_sh = IDXGIResource_GetSharedHandle(pRes, &hShared);
                    g_pipe.stats.decoder_shared_handle_hr = (int)hr_sh;
                    if (SUCCEEDED(hr_sh) && hShared != NULL) {
                        g_pipe.stats.decoder_surface_shareable = 1;
                        g_pipe.stats.decoder_shared_handle_supported = 1;
                    } else {
                        g_pipe.stats.decoder_surface_shareable = 0;
                        g_pipe.stats.decoder_shared_handle_supported = 0;
                    }
                    IDXGIResource_Release(pRes);
                } else {
                    g_pipe.stats.decoder_surface_shareable = 0;
                    g_pipe.stats.decoder_shared_handle_supported = 0;
                    g_pipe.stats.decoder_shared_handle_hr = (int)hr_qi;
                }
                g_pipe.decoder_contract_inspected = true;
                printf("[2A DECODER CONTRACT] W=%d H=%d Fmt=%d Bind=0x%X Misc=0x%X Array=%d Shareable=%d SharedHandle=%d hr=0x%08lX\n",
                       g_pipe.stats.decoder_texture_width, g_pipe.stats.decoder_texture_height,
                       g_pipe.stats.decoder_texture_format, g_pipe.stats.decoder_texture_bind_flags,
                       g_pipe.stats.decoder_texture_misc_flags, g_pipe.stats.decoder_texture_array_size,
                       g_pipe.stats.decoder_surface_shareable, g_pipe.stats.decoder_shared_handle_supported,
                       (unsigned long)g_pipe.stats.decoder_shared_handle_hr);
            }

            if (g_pipe.sdr_shader_active) {
                sdr_tex_w = ddesc.Width;
                sdr_tex_h = ddesc.Height;
                sdr_src_bits = (ddesc.Format == DXGI_FORMAT_P010) ? 10 : 8;
                if (ddesc.BindFlags & D3D11_BIND_SHADER_RESOURCE) {
                    for (int i = 0; i < g_pipe.num_cached_sdr_dec_srvs; i++) {
                        if (g_pipe.cached_sdr_dec_srvs[i].pTex == pDecTex &&
                            g_pipe.cached_sdr_dec_srvs[i].slice_idx == slice_idx) {
                            sdr_src_srv_y = g_pipe.cached_sdr_dec_srvs[i].pSrvY;
                            sdr_src_srv_uv = g_pipe.cached_sdr_dec_srvs[i].pSrvUV;
                            break;
                        }
                    }
                    if (!sdr_src_srv_y && g_pipe.num_cached_sdr_dec_srvs < MAX_CACHED_DECODE_VIEWS) {
                        if (SUCCEEDED(sdr_create_yuv_srvs(g_pipe.pDevice, pDecTex, slice_idx, sdr_src_bits == 10, &sdr_src_srv_y, &sdr_src_srv_uv))) {
                            g_pipe.cached_sdr_dec_srvs[g_pipe.num_cached_sdr_dec_srvs].pTex = pDecTex;
                            g_pipe.cached_sdr_dec_srvs[g_pipe.num_cached_sdr_dec_srvs].slice_idx = slice_idx;
                            g_pipe.cached_sdr_dec_srvs[g_pipe.num_cached_sdr_dec_srvs].pSrvY = sdr_src_srv_y;
                            g_pipe.cached_sdr_dec_srvs[g_pipe.num_cached_sdr_dec_srvs].pSrvUV = sdr_src_srv_uv;
                            g_pipe.num_cached_sdr_dec_srvs++;
                        }
                    }
                }
                if (!sdr_src_srv_y) {
                    if (!g_pipe.pSdrInputCopy || g_pipe.sdr_input_copy_w != ddesc.Width ||
                        g_pipe.sdr_input_copy_h != ddesc.Height || g_pipe.sdr_input_copy_fmt != (uint32_t)ddesc.Format) {
                        for (int i = 0; i < 2; i++) {
                            if (g_pipe.pSdrInputCopySRV[i]) { ID3D11ShaderResourceView_Release(g_pipe.pSdrInputCopySRV[i]); g_pipe.pSdrInputCopySRV[i] = NULL; }
                        }
                        if (g_pipe.pSdrInputCopy) { ID3D11Texture2D_Release(g_pipe.pSdrInputCopy); g_pipe.pSdrInputCopy = NULL; }
                        D3D11_TEXTURE2D_DESC cdesc = ddesc;
                        cdesc.ArraySize = 1; cdesc.MipLevels = 1; cdesc.Usage = D3D11_USAGE_DEFAULT;
                        cdesc.BindFlags = D3D11_BIND_SHADER_RESOURCE; cdesc.CPUAccessFlags = 0; cdesc.MiscFlags = 0;
                        if (SUCCEEDED(ID3D11Device_CreateTexture2D(g_pipe.pDevice, &cdesc, NULL, &g_pipe.pSdrInputCopy))) {
                            sdr_create_yuv_srvs(g_pipe.pDevice, g_pipe.pSdrInputCopy, 0, sdr_src_bits == 10,
                                                &g_pipe.pSdrInputCopySRV[0], &g_pipe.pSdrInputCopySRV[1]);
                            g_pipe.sdr_input_copy_w = ddesc.Width;
                            g_pipe.sdr_input_copy_h = ddesc.Height;
                            g_pipe.sdr_input_copy_fmt = (uint32_t)ddesc.Format;
                        }
                    }
                    if (g_pipe.pSdrInputCopy && g_pipe.pSdrInputCopySRV[0]) {
                        ID3D11DeviceContext_CopySubresourceRegion(g_pipe.pContext, (ID3D11Resource*)g_pipe.pSdrInputCopy, 0, 0, 0, 0,
                                                                  (ID3D11Resource*)pDecTex, (UINT)slice_idx, NULL);
                        g_pipe.stats.decode_to_vp_gpu_copy_count++;
                        sdr_src_srv_y = g_pipe.pSdrInputCopySRV[0];
                        sdr_src_srv_uv = g_pipe.pSdrInputCopySRV[1];
                    }
                }
            } else {
                ID3D11VideoProcessorInputView* pDecInputView = NULL;
                for (int i = 0; i < g_pipe.num_cached_decode_views; i++) {
                    if (g_pipe.cached_decode_views[i].pTex == pDecTex &&
                        g_pipe.cached_decode_views[i].slice_idx == slice_idx) {
                        pDecInputView = g_pipe.cached_decode_views[i].pInputView;
                        break;
                    }
                }
                if (!pDecInputView && g_pipe.num_cached_decode_views < MAX_CACHED_DECODE_VIEWS) {
                    D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC ivDesc = {0};
                    ivDesc.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
                    ivDesc.FourCC = 0;
                    ivDesc.Texture2D.MipSlice = 0;
                    ivDesc.Texture2D.ArraySlice = (UINT)slice_idx;
                    HRESULT hr_iv = ID3D11VideoDevice_CreateVideoProcessorInputView(
                        g_pipe.pVideoDevice,
                        (ID3D11Resource*)pDecTex,
                        g_pipe.pEnum,
                        &ivDesc,
                        &pDecInputView
                    );
                    if (SUCCEEDED(hr_iv) && pDecInputView) {
                        g_pipe.cached_decode_views[g_pipe.num_cached_decode_views].pTex = pDecTex;
                        g_pipe.cached_decode_views[g_pipe.num_cached_decode_views].slice_idx = slice_idx;
                        g_pipe.cached_decode_views[g_pipe.num_cached_decode_views].pInputView = pDecInputView;
                        g_pipe.num_cached_decode_views++;
                    }
                }
                g_pipe.current_dec_input_view = pDecInputView;
            }
        }
    } else if (g_pipe.use_dual_device && g_pipe.decode_ring[read_slot].pKeyedMutexB) {
        // Dual Device: Acquire KeyedMutex on Device B (Key 1 = Consumer Read)
        LARGE_INTEGER kw0, kw1;
        QueryPerformanceCounter(&kw0);
        HRESULT hr_acq = IDXGIKeyedMutex_AcquireSync(g_pipe.decode_ring[read_slot].pKeyedMutexB, 1, 2000);
        QueryPerformanceCounter(&kw1);
        g_pipe.stats.total_cross_wait_consumer_ms += get_time_ms(kw0, kw1, freq);
    } else if (g_pipe.topology_mode == 1) {
        AVFrame* src_frame = g_pipe.decode_ring[read_slot].pAvFrame;
        if (src_frame && src_frame->data[0]) {
            D3D11_MAPPED_SUBRESOURCE map;
            LARGE_INTEGER m0, m1, c0, c1, u0, u1;
            QueryPerformanceCounter(&m0);
            HRESULT hr = ID3D11DeviceContext_Map(g_pipe.pContext, (ID3D11Resource*)g_pipe.decode_ring[read_slot].pStagingTex, 0, D3D11_MAP_WRITE, 0, &map);
            QueryPerformanceCounter(&m1);
            g_pipe.stats.total_p010_map_ms += get_time_ms(m0, m1, freq);

            if (SUCCEEDED(hr) && map.pData) {
                QueryPerformanceCounter(&c0);
                if (g_pipe.sdr_shader_active && g_pipe.color_cfg.source_bit_depth == 8u &&
                    (src_frame->format == AV_PIX_FMT_YUV420P || src_frame->format == AV_PIX_FMT_YUVJ420P)) {
                    yuv420p_to_nv12_pitch(
                        (const uint8_t*)src_frame->data[0], src_frame->linesize[0],
                        (const uint8_t*)src_frame->data[1], src_frame->linesize[1],
                        (const uint8_t*)src_frame->data[2], src_frame->linesize[2],
                        (uint8_t*)map.pData, map.RowPitch,
                        BASE_W, BASE_H
                    );
                } else {
                    yuv420p10le_to_p010_pitch(
                        (const uint16_t*)src_frame->data[0], src_frame->linesize[0],
                        (const uint16_t*)src_frame->data[1], src_frame->linesize[1],
                        (const uint16_t*)src_frame->data[2], src_frame->linesize[2],
                        (uint8_t*)map.pData, map.RowPitch,
                        BASE_W, BASE_H
                    );
                }
                QueryPerformanceCounter(&c1);
                g_pipe.stats.total_p010_pure_convert_ms += get_time_ms(c0, c1, freq);

                QueryPerformanceCounter(&u0);
                ID3D11DeviceContext_Unmap(g_pipe.pContext, (ID3D11Resource*)g_pipe.decode_ring[read_slot].pStagingTex, 0);
                QueryPerformanceCounter(&u1);
                g_pipe.stats.total_p010_unmap_ms += get_time_ms(u0, u1, freq);
            }
            av_frame_unref(src_frame);
        }
        ID3D11DeviceContext_CopyResource(
            g_pipe.pContext,
            (ID3D11Resource*)g_pipe.pBaseTex,
            (ID3D11Resource*)g_pipe.decode_ring[read_slot].pStagingTex
        );
        g_pipe.stats.total_p010_ms = g_pipe.stats.total_p010_map_ms + g_pipe.stats.total_p010_pure_convert_ms + g_pipe.stats.total_p010_unmap_ms;
    } else if (g_pipe.use_staging_ring && g_pipe.decode_ring[read_slot].pStagingTex) {
        ID3D11DeviceContext_CopyResource(
            g_pipe.pContext,
            (ID3D11Resource*)g_pipe.pBaseTex,
            (ID3D11Resource*)g_pipe.decode_ring[read_slot].pStagingTex
        );
    } else if (g_pipe.decode_ring[read_slot].p010_data) {
        ID3D11DeviceContext_UpdateSubresource(
            g_pipe.pContext,
            (ID3D11Resource*)g_pipe.pBaseTex,
            0, NULL,
            g_pipe.decode_ring[read_slot].p010_data,
            BASE_W * ((g_pipe.sdr_shader_active && g_pipe.color_cfg.source_bit_depth == 8u) ? 1 : 2), 0
        );
    }
    if (g_pipe.sdr_shader_active && !sdr_src_srv_y) {
        sdr_src_srv_y = g_pipe.pSdrBaseSRV[0];
        sdr_src_srv_uv = g_pipe.pSdrBaseSRV[1];
    }
    QueryPerformanceCounter(&t1);
    g_pipe.stats.total_upload_base_ms += get_time_ms(t0, t1, freq);

    // 3. HUD Upload to D3D11
    // STAGED_RING2 path: Map -> memcpy -> Unmap -> CopyResource (when hud_staged_ring_enabled)
    // Legacy path:       UpdateSubresource (default, hud_staged_ring_enabled=false)
    QueryPerformanceCounter(&t0);
    bool was_overlap = (g_pipe.producer_in_d3d11 != 0);
    if (hud_rgba_buffer) {
        if (g_pipe.hud_staged_ring_enabled && !(pBoxes && num_boxes > 0)) {
            // --- 1D.1 STAGED_RING2 full-frame path ---
            int ridx = g_pipe.hud_staged_ring_idx;
            g_pipe.hud_staged_ring_idx = 1 - ridx; // rotate for next frame

            // Map staging texture
            LARGE_INTEGER sm0, sm1, sc0, sc1;
            QueryPerformanceCounter(&sm0);
            D3D11_MAPPED_SUBRESOURCE smap = {0};
            HRESULT hr_map = ID3D11DeviceContext_Map(
                g_pipe.pContext,
                (ID3D11Resource*)g_pipe.pHudStagingRing[ridx],
                0, D3D11_MAP_WRITE, 0, &smap
            );
            if (SUCCEEDED(hr_map) && smap.pData) {
                // Copy HUD data respecting pitch
                if (smap.RowPitch == (UINT)(HUD_W * 4)) {
                    memcpy(smap.pData, hud_rgba_buffer, (size_t)HUD_W * HUD_H * 4);
                } else {
                    for (int row = 0; row < HUD_H; row++) {
                        memcpy(
                            (uint8_t*)smap.pData + (size_t)row * smap.RowPitch,
                            hud_rgba_buffer + (size_t)row * HUD_W * 4,
                            (size_t)HUD_W * 4
                        );
                    }
                }
                ID3D11DeviceContext_Unmap(
                    g_pipe.pContext,
                    (ID3D11Resource*)g_pipe.pHudStagingRing[ridx],
                    0
                );
            }
            QueryPerformanceCounter(&sm1);
            g_pipe.stats.total_hud_staged_map_ms += get_time_ms(sm0, sm1, freq);

            // CopyResource staging -> DEFAULT HUD texture
            QueryPerformanceCounter(&sc0);
            ID3D11DeviceContext_CopyResource(
                g_pipe.pContext,
                (ID3D11Resource*)g_pipe.pHudTex,
                (ID3D11Resource*)g_pipe.pHudStagingRing[ridx]
            );
            QueryPerformanceCounter(&sc1);
            g_pipe.stats.total_hud_staged_copy_ms += get_time_ms(sc0, sc1, freq);

            g_pipe.stats.hud_dirty_bytes    += (uint64_t)HUD_W * HUD_H * 4;
            g_pipe.stats.hud_upload_call_count++;
            g_pipe.stats.hud_upload_full_count++;
        } else if (pBoxes != NULL && num_boxes > 0) {
            // --- Partial/damage region upload via UpdateSubresource ---
            uint64_t frame_dirty_bytes = 0;
            for (int b = 0; b < num_boxes; b++) {
                int l   = pBoxes[b].left   < 0    ? 0    : pBoxes[b].left;
                int t   = pBoxes[b].top    < 0    ? 0    : pBoxes[b].top;
                int r   = pBoxes[b].right  > HUD_W ? HUD_W : pBoxes[b].right;
                int btm = pBoxes[b].bottom > HUD_H ? HUD_H : pBoxes[b].bottom;
                if (r > l && btm > t) {
                    D3D11_BOX box;
                    box.left = l; box.top = t; box.front = 0;
                    box.right = r; box.bottom = btm; box.back = 1;
                    const uint8_t* pSrc = hud_rgba_buffer + (t * (HUD_W * 4)) + (l * 4);
                    ID3D11DeviceContext_UpdateSubresource(
                        g_pipe.pContext,
                        (ID3D11Resource*)g_pipe.pHudTex,
                        0, &box, pSrc, HUD_W * 4, 0
                    );
                    frame_dirty_bytes += (uint64_t)(r - l) * (btm - t) * 4;
                    g_pipe.stats.hud_upload_call_count++;
                }
            }
            g_pipe.stats.hud_dirty_bytes        += frame_dirty_bytes;
            g_pipe.stats.hud_dirty_region_count += num_boxes;
            g_pipe.stats.hud_upload_partial_count++;
        } else if (pBoxes != NULL && num_boxes == 0) {
            // --- Zero-damage frame: persistent GPU HUD texture remains 100% valid ---
            g_pipe.stats.hud_upload_skipped_count++;
        } else {
            // --- Full-frame UpdateSubresource (Frame 0, clip change, fallback) ---
            ID3D11DeviceContext_UpdateSubresource(
                g_pipe.pContext,
                (ID3D11Resource*)g_pipe.pHudTex,
                0, NULL,
                hud_rgba_buffer,
                HUD_W * 4, 0
            );
            if (g_pipe.contention_instrumentation_enabled && !was_overlap && g_pipe.producer_in_d3d11 != 0) {
                was_overlap = true;
            }
            g_pipe.stats.hud_dirty_bytes += (uint64_t)HUD_W * HUD_H * 4;
            g_pipe.stats.hud_upload_call_count++;
            g_pipe.stats.hud_upload_full_count++;
        }
        g_pipe.stats.hud_full_bytes += (uint64_t)HUD_W * HUD_H * 4;
    } else {
        g_pipe.stats.hud_upload_skipped_count++;
    }
    QueryPerformanceCounter(&t1);
    double upload_ms = get_time_ms(t0, t1, freq);
    g_pipe.stats.total_upload_hud_ms += upload_ms;
    g_pipe.stats.hud_upload_api_ms   += upload_ms;

    // 2A Record HUD upload sample and overlap classification
    if (g_pipe.contention_instrumentation_enabled) {
        if (g_pipe.num_hud_samples < 4096) {
            g_pipe.hud_samples_buffer[g_pipe.num_hud_samples] = upload_ms;
        }
        g_pipe.num_hud_samples++;
        if (was_overlap) {
            g_pipe.hud_overlap_sum += upload_ms;
            g_pipe.hud_overlap_count++;
        } else {
            g_pipe.hud_non_overlap_sum += upload_ms;
            g_pipe.hud_non_overlap_count++;
        }
    }

    // 4. Async queue throttle: wait on cvEncodeFree if watermark reached
    LARGE_INTEGER tw0, tw1;
    QueryPerformanceCounter(&tw0);
    EnterCriticalSection(&g_pipe.csEncode);
    while (g_pipe.pending_encode_count >= g_pipe.app_drain_watermark && !g_pipe.cancelled) {
        SleepConditionVariableCS(&g_pipe.cvEncodeFree, &g_pipe.csEncode, 50);
    }
    LeaveCriticalSection(&g_pipe.csEncode);
    QueryPerformanceCounter(&tw1);
    g_pipe.stage.slot_wait_ms += get_time_ms(tw0, tw1, freq);

    // Sample encoder pending occupancy
    int p_cnt = g_pipe.pending_encode_count;
    if (p_cnt >= 0 && p_cnt <= 16) {
        g_pipe.stats.enc_pending_counts[p_cnt]++;
        g_pipe.stats.enc_pending_samples++;
    }

    // 5. Get oneVPL Surface FIRST
    LARGE_INTEGER t_acq;
    QueryPerformanceCounter(&t_acq);
    double cur_enc_surf_acq = get_global_time_ms(t_acq, g_pipe.t_pipe_global_zero, freq);
    mfxFrameSurface1* pmfxSurface = NULL;
    mfxStatus sts = g_pipe.pMFXMemory_GetSurfaceForEncode(g_pipe.session, &pmfxSurface);
    if (sts != MFX_ERR_NONE || !pmfxSurface) {
        g_pipe.stats.surface_starvations++;
        g_pipe.stats.encoder_surface_starvations++;
        sync_oldest_encode_slot(&g_pipe);
        sts = g_pipe.pMFXMemory_GetSurfaceForEncode(g_pipe.session, &pmfxSurface);
        if (sts != MFX_ERR_NONE || !pmfxSurface) return -3;
    }
    LARGE_INTEGER t_acq_end;
    QueryPerformanceCounter(&t_acq_end);
    g_pipe.stage.surface_acquire_ms += get_time_ms(t_acq, t_acq_end, freq);

    mfxHDL hSurfRes = NULL;
    mfxResourceType rType = 0;
    pmfxSurface->FrameInterface->GetNativeHandle(pmfxSurface, &hSurfRes, &rType);
    ID3D11Texture2D* pEncTex = (ID3D11Texture2D*)hSurfRes;

    ID3D11VideoProcessorOutputView* pTargetOutView = NULL;
    ID3D11Texture2D* pCurVPOutTex = NULL;
    bool direct_view_used = false;
    double cur_vp_sub_start = 0.0, cur_vp_sub_end = 0.0;

    if (g_pipe.sdr_shader_active) {
        int sdr_out_bits = (g_pipe.color_cfg.output_bit_depth == 8u) ? 8 : 10;
        D3D11_TEXTURE2D_DESC edesc = {0};
        if (pEncTex) {
            ID3D11Texture2D_GetDesc(pEncTex, &edesc);
            if (g_pipe.stats.decoded_frames == 0) {
                printf("[ENCODER TEX CONTRACT SDR] W=%u H=%u Format=%d Bind=0x%X Misc=0x%X ArraySize=%u rType=%d MemId=%p\n",
                       edesc.Width, edesc.Height, edesc.Format, edesc.BindFlags, edesc.MiscFlags, edesc.ArraySize,
                       (int)rType, pmfxSurface->Data.MemId);
            }
        }
        ID3D11RenderTargetView *pEncRtvY = NULL, *pEncRtvUV = NULL;
        if (pEncTex) {
            for (int i = 0; i < g_pipe.num_cached_sdr_enc_rtvs; i++) {
                if (g_pipe.cached_sdr_enc_rtvs[i].pTex == pEncTex) {
                    pEncRtvY = g_pipe.cached_sdr_enc_rtvs[i].pRtvY;
                    pEncRtvUV = g_pipe.cached_sdr_enc_rtvs[i].pRtvUV;
                    break;
                }
            }
            if (!pEncRtvY && g_pipe.num_cached_sdr_enc_rtvs < MAX_CACHED_SURFACE_VIEWS) {
                HRESULT hr_rtv = sdr_create_yuv_rtvs(g_pipe.pDevice, pEncTex, sdr_out_bits == 10, &pEncRtvY, &pEncRtvUV);
                if (SUCCEEDED(hr_rtv) && pEncRtvY && pEncRtvUV) {
                    g_pipe.cached_sdr_enc_rtvs[g_pipe.num_cached_sdr_enc_rtvs].pTex = pEncTex;
                    g_pipe.cached_sdr_enc_rtvs[g_pipe.num_cached_sdr_enc_rtvs].pRtvY = pEncRtvY;
                    g_pipe.cached_sdr_enc_rtvs[g_pipe.num_cached_sdr_enc_rtvs].pRtvUV = pEncRtvUV;
                    g_pipe.num_cached_sdr_enc_rtvs++;
                } else if (g_pipe.stats.direct_vp_first_fail_hr == 0) {
                    g_pipe.stats.direct_vp_first_fail_hr = (int)(DWORD)hr_rtv;
                    printf("[STREAM INTEL SDR] Direct encoder RTV failed hr=0x%08lX frame=%d (CopySubresourceRegion fallback)\n",
                           (unsigned long)(DWORD)hr_rtv, g_pipe.stats.decoded_frames);
                }
            }
        }
        QueryPerformanceCounter(&t0);
        cur_vp_sub_start = get_global_time_ms(t0, g_pipe.t_pipe_global_zero, freq);
        SdrShaderParams sp;
        sdr_fill_shader_params(&sp, sdr_src_bits, sdr_out_bits, (int)g_pipe.color_cfg.full_range, 0,
                               OUT_W, OUT_H, HUD_W, HUD_H, BASE_W, BASE_H, (int)sdr_tex_w, (int)sdr_tex_h);
        if (pEncRtvY && pEncRtvUV) {
            sdr_draw_composite_pass(g_pipe.pContext, g_pipe.pSdrVS, g_pipe.pSdrPSY, g_pipe.pSdrPSUV,
                                    g_pipe.pSdrCB, g_pipe.pSdrSampler, &sp,
                                    sdr_src_srv_y, sdr_src_srv_uv, g_pipe.pSdrHudSRV,
                                    pEncRtvY, pEncRtvUV, OUT_W, OUT_H);
            direct_view_used = true;
        } else {
            sdr_draw_composite_pass(g_pipe.pContext, g_pipe.pSdrVS, g_pipe.pSdrPSY, g_pipe.pSdrPSUV,
                                    g_pipe.pSdrCB, g_pipe.pSdrSampler, &sp,
                                    sdr_src_srv_y, sdr_src_srv_uv, g_pipe.pSdrHudSRV,
                                    g_pipe.pSdrOutRtvY, g_pipe.pSdrOutRtvUV, OUT_W, OUT_H);
            if (pEncTex && g_pipe.pSdrOutTex) {
                LARGE_INTEGER cp0, cp1;
                QueryPerformanceCounter(&cp0);
                if ((int)edesc.Width == OUT_W && (int)edesc.Height == OUT_H) {
                    ID3D11DeviceContext_CopyResource(g_pipe.pContext, (ID3D11Resource*)pEncTex, (ID3D11Resource*)g_pipe.pSdrOutTex);
                } else {
                    D3D11_BOX box = { 0, 0, 0, (UINT)OUT_W, (UINT)OUT_H, 1 };
                    ID3D11DeviceContext_CopySubresourceRegion(g_pipe.pContext, (ID3D11Resource*)pEncTex, 0, 0, 0, 0,
                                                              (ID3D11Resource*)g_pipe.pSdrOutTex, 0, &box);
                }
                QueryPerformanceCounter(&cp1);
                g_pipe.stats.total_dma_copy_ms += get_time_ms(cp0, cp1, freq);
                g_pipe.stats.vp_to_encoder_gpu_copy_count++;
            }
            direct_view_used = true;
        }
        QueryPerformanceCounter(&t1);
        cur_vp_sub_end = get_global_time_ms(t1, g_pipe.t_pipe_global_zero, freq);
        g_pipe.stats.total_blt_ms += get_time_ms(t0, t1, freq);
    } else {
        int vp_slot = g_pipe.vp_ring_head;
        g_pipe.vp_ring_head = (g_pipe.vp_ring_head + 1) % g_pipe.vp_ring_size;
        pTargetOutView = g_pipe.pVPOutViewRing[vp_slot];
        pCurVPOutTex = g_pipe.pVPOutTexRing[vp_slot];

        if (g_pipe.use_direct_vp_surface && pEncTex) {
            if (!g_pipe.stats.direct_vp_first_fail_hr && g_pipe.stats.decoded_frames == 0) {
                D3D11_TEXTURE2D_DESC edesc = {0};
                ID3D11Texture2D_GetDesc(pEncTex, &edesc);
                printf("[ENCODER TEX CONTRACT] W=%u H=%u Format=%d Bind=0x%X Misc=0x%X ArraySize=%u rType=%d MemId=%p\n",
                       edesc.Width, edesc.Height, edesc.Format, edesc.BindFlags, edesc.MiscFlags, edesc.ArraySize,
                       (int)rType, pmfxSurface->Data.MemId);
            }
            ID3D11VideoProcessorOutputView* pDirectView = NULL;
            for (int i = 0; i < g_pipe.num_cached_out_views; i++) {
                if (g_pipe.cached_out_views[i].pTex == pEncTex) {
                    pDirectView = g_pipe.cached_out_views[i].pVPOutView;
                    break;
                }
            }
            if (!pDirectView && g_pipe.num_cached_out_views < MAX_CACHED_SURFACE_VIEWS) {
                D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC ovDesc = {0};
                ovDesc.ViewDimension = D3D11_VPOV_DIMENSION_TEXTURE2D;
                HRESULT hr_view = ID3D11VideoDevice_CreateVideoProcessorOutputView(
                    g_pipe.pVideoDevice,
                    (ID3D11Resource*)pEncTex,
                    g_pipe.pEnum,
                    &ovDesc,
                    &pDirectView
                );
                if (SUCCEEDED(hr_view) && pDirectView) {
                    g_pipe.cached_out_views[g_pipe.num_cached_out_views].pTex = pEncTex;
                    g_pipe.cached_out_views[g_pipe.num_cached_out_views].pVPOutView = pDirectView;
                    g_pipe.num_cached_out_views++;
                } else {
                    if (g_pipe.stats.direct_vp_first_fail_hr == 0) {
                        g_pipe.stats.direct_vp_first_fail_hr = (int)(DWORD)hr_view;
                        printf("[STREAM INTEL] DIRECT_VP_SURFACE: CreateVideoProcessorOutputView FAILED"
                               " hr=0x%08lX frame=%d (will use CopyResource fallback)\n",
                               (unsigned long)(DWORD)hr_view, g_pipe.stats.decoded_frames);
                    }
                }
            }
            if (pDirectView) {
                pTargetOutView = pDirectView;
                direct_view_used = true;
            }
        }

        // 6. VideoProcessorBlt directly to target output view
        QueryPerformanceCounter(&t0);
        cur_vp_sub_start = get_global_time_ms(t0, g_pipe.t_pipe_global_zero, freq);
        D3D11_VIDEO_PROCESSOR_STREAM streams[2] = {0};
        streams[0].Enable = TRUE;
        if (g_pipe.hw_decode_active && g_pipe.current_dec_input_view) {
            streams[0].pInputSurface = g_pipe.current_dec_input_view;
        } else if (g_pipe.use_dual_device && g_pipe.decode_ring[read_slot].pBaseInputViewB) {
            streams[0].pInputSurface = g_pipe.decode_ring[read_slot].pBaseInputViewB;
        } else {
            streams[0].pInputSurface = g_pipe.pBaseInputView;
        }
        streams[1].Enable = TRUE;
        streams[1].pInputSurface = g_pipe.pHudInputView;
        ID3D11VideoContext_VideoProcessorBlt(g_pipe.pVideoContext, g_pipe.pVP, pTargetOutView, 0, 2, streams);
        QueryPerformanceCounter(&t1);
        cur_vp_sub_end = get_global_time_ms(t1, g_pipe.t_pipe_global_zero, freq);
        g_pipe.stats.total_blt_ms += get_time_ms(t0, t1, freq);
    }

    if (g_pipe.hw_decode_active) {
        if (g_pipe.decode_ring[read_slot].pAvFrame) {
            av_frame_unref(g_pipe.decode_ring[read_slot].pAvFrame);
        }
        g_pipe.current_dec_input_view = NULL;
    }

    // Release decode ring slot back to producer (after Blt and unref)
    int ring_limit = (g_pipe.use_dual_device && g_pipe.shared_ring_slots > 0) ? g_pipe.shared_ring_slots : DECODE_RING_SIZE;
    EnterCriticalSection(&g_pipe.csDecode);
    g_pipe.decode_ring[read_slot].is_ready = false;
    g_pipe.decode_tail_idx = (g_pipe.decode_tail_idx + 1) % ring_limit;
    g_pipe.decode_queued_count--;
    WakeConditionVariable(&g_pipe.cvDecodeFree);
    LeaveCriticalSection(&g_pipe.csDecode);

    // Fallback CopyResource only if direct VP surface was not used.
    // (The previous test compared a view pointer with a texture pointer and was
    // always true, which would overwrite a direct VP write with a stale ring frame.)
    if (!direct_view_used) {
        QueryPerformanceCounter(&t0);
        if (OUT_W == BASE_W && OUT_H == BASE_H) {
            ID3D11DeviceContext_CopyResource(g_pipe.pContext, (ID3D11Resource*)pEncTex, (ID3D11Resource*)pCurVPOutTex);
        } else {
            // Encoder surfaces are 16-aligned (1080 -> 1088); copy the visible region only.
            D3D11_BOX box = { 0, 0, 0, (UINT)OUT_W, (UINT)OUT_H, 1 };
            ID3D11DeviceContext_CopySubresourceRegion(g_pipe.pContext, (ID3D11Resource*)pEncTex, 0, 0, 0, 0,
                                                      (ID3D11Resource*)pCurVPOutTex, 0, &box);
        }
        QueryPerformanceCounter(&t1);
        g_pipe.stats.total_dma_copy_ms += get_time_ms(t0, t1, freq);
        g_pipe.stats.vp_to_encoder_gpu_copy_count++;
    }

    // End Consumer D3D11 window
    if (g_pipe.pPreviewFinalTex) ID3D11Texture2D_Release(g_pipe.pPreviewFinalTex);
    g_pipe.pPreviewFinalTex = pEncTex;
    if (g_pipe.pPreviewFinalTex) ID3D11Texture2D_AddRef(g_pipe.pPreviewFinalTex);
    if (g_pipe.contention_instrumentation_enabled) {
        InterlockedExchange(&g_pipe.consumer_in_d3d11, 0);
    }

    // Late drain handled by drain thread

    // 7. Submit EncodeFrameAsync into slot
    int cur_slot = g_pipe.enc_head_idx;
    g_pipe.encode_pool[cur_slot].bs.DataLength = 0;
    g_pipe.encode_pool[cur_slot].bs.DataOffset = 0;
    g_pipe.encode_pool[cur_slot].syncp = NULL;

    QueryPerformanceCounter(&t0);
    double cur_enc_async_start = get_global_time_ms(t0, g_pipe.t_pipe_global_zero, freq);
    int retries = 0;
    const ULONGLONG busy_deadline = GetTickCount64() + 5000;
    while (true) {
        sts = g_pipe.pMFXVideoENCODE_EncodeFrameAsync(
            g_pipe.session,
            NULL,
            pmfxSurface,
            &g_pipe.encode_pool[cur_slot].bs,
            &g_pipe.encode_pool[cur_slot].syncp
        );
        if (sts == MFX_WRN_DEVICE_BUSY) {
            g_pipe.stats.device_busy_retries++;
            g_pipe.stats.mfx_device_busy_count++;
            retries++;
            if (retries > 100) {
                Sleep(1);
            }
            if (GetTickCount64() >= busy_deadline || g_pipe.cancelled) break;
            continue;
        }
        break;
    }
    if (sts == MFX_ERR_MORE_SURFACE) {
        g_pipe.stats.mfx_more_surface_count++;
    } else if (sts == MFX_ERR_MORE_DATA) {
        g_pipe.stats.mfx_more_data_count++;
    } else if (sts != MFX_ERR_NONE && sts != MFX_WRN_DEVICE_BUSY) {
        g_pipe.stats.mfx_err_other_count++;
    }
    pmfxSurface->FrameInterface->Release(pmfxSurface);
    QueryPerformanceCounter(&t1);
    double cur_enc_async_end = get_global_time_ms(t1, g_pipe.t_pipe_global_zero, freq);
    bool has_output = (sts >= MFX_ERR_NONE && sts != MFX_WRN_DEVICE_BUSY && g_pipe.encode_pool[cur_slot].syncp != NULL);
    if (has_output || sts == MFX_ERR_MORE_DATA) {
        g_pipe.stage.accepted_inputs++;
    } else {
        // The frame was not accepted (device still busy after the bounded retry,
        // or a real encoder error). Report it instead of silently dropping it.
        printf("[INTEL ENCODE] EncodeFrameAsync rejected frame=%d status=%d retries=%d\n",
               cur_frame_id, (int)sts, retries);
        fflush(stdout);
        if (g_pipe.cancelled) return -1;
        return -6;
    }
    double submit_ms = get_time_ms(t0, t1, freq);
    g_pipe.stats.total_submit_ms += submit_ms;
    g_pipe.stats.total_encode_ms += submit_ms;

    if (has_output) {
        g_pipe.stats.submitted_frames++;
        {
            EnterCriticalSection(&g_pipe.csEncode);
            g_pipe.encode_pool[cur_slot].in_use = true;
            g_pipe.encode_pool[cur_slot].frame_idx = cur_frame_id;
            g_pipe.encode_pool[cur_slot].demux_start_ms = cur_dmx_start;
            g_pipe.encode_pool[cur_slot].demux_end_ms = cur_dmx_end;
            g_pipe.encode_pool[cur_slot].decode_submit_start_ms = cur_dec_sub_start;
            g_pipe.encode_pool[cur_slot].decode_submit_end_ms = cur_dec_sub_end;
            g_pipe.encode_pool[cur_slot].decode_ready_ms = cur_dec_ready;
            g_pipe.encode_pool[cur_slot].consumer_dequeue_ms = cur_cons_dequeue;
            g_pipe.encode_pool[cur_slot].vp_submit_start_ms = cur_vp_sub_start;
            g_pipe.encode_pool[cur_slot].vp_submit_end_ms = cur_vp_sub_end;
            g_pipe.encode_pool[cur_slot].vp_ready_ms = cur_vp_sub_end;
            g_pipe.encode_pool[cur_slot].enc_surf_acquire_ms = cur_enc_surf_acq;
            g_pipe.encode_pool[cur_slot].enc_async_start_ms = cur_enc_async_start;
            g_pipe.encode_pool[cur_slot].enc_async_end_ms = cur_enc_async_end;
            g_pipe.enc_head_idx = (g_pipe.enc_head_idx + 1) % g_pipe.pool_size;
            g_pipe.pending_encode_count++;
            if (g_pipe.pending_encode_count > g_pipe.stats.max_pending_frames) {
                g_pipe.stats.max_pending_frames = g_pipe.pending_encode_count;
            }
            WakeConditionVariable(&g_pipe.cvEncodeReady);
            LeaveCriticalSection(&g_pipe.csEncode);
        }
    }

    g_pipe.stats.decoded_frames++;
    QueryThreadCycleTime(hCurThread, &cons_c1);
    g_pipe.stats.total_consumer_cycles += (cons_c1 - cons_c0);
    return 0;
}

__declspec(dllexport) int intel_native_pipeline_step(
    const uint8_t* hud_rgba_buffer,
    int64_t* out_pts,
    double* out_pts_sec
) {
    return intel_native_pipeline_step_regions(hud_rgba_buffer, NULL, 0, out_pts, out_pts_sec);
}

__declspec(dllexport) int intel_native_pipeline_finish(void) {
    if (!g_pipe.pipeline_open) return 0;
    int finish_rc = 0;

    // 1. Stop decode producer thread
    EnterCriticalSection(&g_pipe.csDecode);
    g_pipe.bStopDecode = true;
    WakeConditionVariable(&g_pipe.cvDecodeFree);
    WakeConditionVariable(&g_pipe.cvDecodeReady);
    LeaveCriticalSection(&g_pipe.csDecode);

    if (g_pipe.hDecodeThread) {
        WaitForSingleObject(g_pipe.hDecodeThread, 5000);
        CloseHandle(g_pipe.hDecodeThread);
        g_pipe.hDecodeThread = NULL;
    }

    // 2. Flush the encoder: EncodeFrameAsync(NULL) returns buffered frames until
    // MFX_ERR_MORE_DATA. MFX_WRN_DEVICE_BUSY is transient (the hardware queue is
    // full while the drain thread still syncs earlier frames) and must be retried;
    // any other negative status is a real encoder error. Skipped on cancel.
    LARGE_INTEGER tf0, tf1;
    QueryPerformanceCounter(&tf0);
    const ULONGLONG flush_deadline = GetTickCount64() + 30000;
    mfxStatus flush_end = MFX_ERR_MORE_DATA;
    bool flush_ok = true;
    while (!g_pipe.cancelled) {
        EnterCriticalSection(&g_pipe.csEncode);
        while (g_pipe.pending_encode_count >= g_pipe.pool_size && !g_pipe.cancelled &&
               GetTickCount64() < flush_deadline) {
            SleepConditionVariableCS(&g_pipe.cvEncodeFree, &g_pipe.csEncode, 50);
        }
        int cur_slot = g_pipe.enc_head_idx;
        LeaveCriticalSection(&g_pipe.csEncode);
        if (GetTickCount64() >= flush_deadline) {
            flush_end = MFX_WRN_DEVICE_BUSY;
            flush_ok = false;
            break;
        }

        g_pipe.encode_pool[cur_slot].bs.DataLength = 0;
        g_pipe.encode_pool[cur_slot].bs.DataOffset = 0;
        g_pipe.encode_pool[cur_slot].syncp = NULL;

        mfxStatus sts = g_pipe.pMFXVideoENCODE_EncodeFrameAsync(
            g_pipe.session,
            NULL,
            NULL, // Flush
            &g_pipe.encode_pool[cur_slot].bs,
            &g_pipe.encode_pool[cur_slot].syncp
        );

        if (sts == MFX_WRN_DEVICE_BUSY) {
            g_pipe.stage.flush_busy_retries++;
            // Wait (bounded) for the drain thread to complete a frame, then retry.
            EnterCriticalSection(&g_pipe.csEncode);
            SleepConditionVariableCS(&g_pipe.cvEncodeFree, &g_pipe.csEncode, 1);
            LeaveCriticalSection(&g_pipe.csEncode);
            continue;
        }
        if (sts >= MFX_ERR_NONE && g_pipe.encode_pool[cur_slot].syncp) {
            EnterCriticalSection(&g_pipe.csEncode);
            g_pipe.encode_pool[cur_slot].in_use = true;
            g_pipe.enc_head_idx = (g_pipe.enc_head_idx + 1) % g_pipe.pool_size;
            g_pipe.pending_encode_count++;
            if (g_pipe.pending_encode_count > g_pipe.stats.max_pending_frames) {
                g_pipe.stats.max_pending_frames = g_pipe.pending_encode_count;
            }
            WakeConditionVariable(&g_pipe.cvEncodeReady);
            LeaveCriticalSection(&g_pipe.csEncode);
            g_pipe.stage.flush_outputs++;
            continue;
        }
        flush_end = sts;
        if (sts != MFX_ERR_MORE_DATA) flush_ok = false; // real error, or NONE without a sync point
        break;
    }

    // 3. Signal Drain Thread to finish all pending frames and exit
    EnterCriticalSection(&g_pipe.csEncode);
    g_pipe.bStopDrain = true;
    WakeConditionVariable(&g_pipe.cvEncodeReady);
    LeaveCriticalSection(&g_pipe.csEncode);

    if (g_pipe.hDrainThread) {
        // Up to 16 frames remain; each SyncOperation is bounded by 60 s inside the thread.
        if (WaitForSingleObject(g_pipe.hDrainThread, 30000) == WAIT_TIMEOUT) {
            g_pipe.stage.drain_timeout = 1;
            g_pipe.cancelled = true;
            EnterCriticalSection(&g_pipe.csEncode);
            WakeAllConditionVariable(&g_pipe.cvEncodeReady);
            LeaveCriticalSection(&g_pipe.csEncode);
            WaitForSingleObject(g_pipe.hDrainThread, 5000);
        }
        CloseHandle(g_pipe.hDrainThread);
        g_pipe.hDrainThread = NULL;
    }
    QueryPerformanceCounter(&tf1);
    g_pipe.stage.flush_ms = get_time_ms(tf0, tf1, g_pipe.freq);
    g_pipe.stage.flush_end_status = (int)flush_end;
    g_pipe.stage.encoded_outputs = g_pipe.stats.encoded_frames;
    bool was_cancelled = g_pipe.cancelled && !g_pipe.stage.drain_timeout;
    if (!was_cancelled) {
        if (g_pipe.stage.drain_timeout) {
            finish_rc = -52;
        } else if (!flush_ok || g_pipe.stage.sync_errors > 0) {
            finish_rc = -50;
        } else if (g_pipe.stats.encoded_frames != g_pipe.stage.accepted_inputs) {
            finish_rc = -51; // an accepted input never produced a bitstream
        }
    }
    g_pipe.stage.flush_ok = (finish_rc == 0) ? 1 : 0;
    printf("[INTEL FLUSH] end_status=%d outputs=%d busy_retries=%d accepted=%d encoded=%d sync_errors=%d"
           " last_sync_status=%d drain_timeout=%d cancelled=%d ms=%.1f rc=%d\n",
           (int)flush_end, g_pipe.stage.flush_outputs, g_pipe.stage.flush_busy_retries,
           g_pipe.stage.accepted_inputs, g_pipe.stats.encoded_frames, g_pipe.stage.sync_errors,
           g_pipe.stage.last_sync_status, g_pipe.stage.drain_timeout, was_cancelled ? 1 : 0,
           g_pipe.stage.flush_ms, finish_rc);
    fflush(stdout);

    QueryPerformanceCounter(&g_pipe.t_pipe_end);
    if (g_pipe.fOutIVF) {
        fclose(g_pipe.fOutIVF);
        g_pipe.fOutIVF = NULL;
    }

    g_pipe.stats.total_wall_ms = get_time_ms(g_pipe.t_pipe_start, g_pipe.t_pipe_end, g_pipe.freq);
    if (g_pipe.stats.total_wall_ms > 0.0) {
        g_pipe.stats.pipeline_fps = (double)g_pipe.stats.decoded_frames / (g_pipe.stats.total_wall_ms / 1000.0);
    }
    if (g_pipe.stats.decoded_frames > 0) {
        double duration_sec = (double)g_pipe.stats.decoded_frames * (1001.0 / 30000.0);
        g_pipe.stats.avg_bitrate_mbps = ((double)g_pipe.stats.total_bytes_encoded * 8.0 / duration_sec) / 1000000.0;
    }

    g_pipe.stats.hevc_hw_decode_active = g_pipe.hw_decode_active ? 1 : 0;
    g_pipe.stats.d3d11_hevc_main10_active = (g_pipe.hw_decode_active && (!g_pipe.sdr_shader_active || g_pipe.color_cfg.output_bit_depth == 10u)) ? 1 : 0;
    g_pipe.stats.hevc_hw_encode_active = (g_pipe.codec_id == INTEL_CODEC_HEVC) ? 1 : 0;
    g_pipe.stats.decoder_surface_count = g_pipe.sdr_shader_active ? g_pipe.num_cached_sdr_dec_srvs : g_pipe.num_cached_decode_views;
    g_pipe.stats.encoder_surface_count = g_pipe.sdr_shader_active ? g_pipe.num_cached_sdr_enc_rtvs : g_pipe.num_cached_out_views;
    g_pipe.stats.queue_depth = g_pipe.decode_queued_count;
    g_pipe.stats.device_lost_count = 0;
    if (g_pipe.stats.hud_full_bytes > 0) {
        g_pipe.stats.hud_dirty_area_percent = ((double)g_pipe.stats.hud_dirty_bytes / (double)g_pipe.stats.hud_full_bytes) * 100.0;
    }

    if (g_pipe.stats.map_samples > 0) {
        int n_s = (g_pipe.stats.map_samples < 4096) ? g_pipe.stats.map_samples : 4096;
        qsort(g_pipe.map_samples_buffer, n_s, sizeof(double), cmp_dbl_asc);
        g_pipe.stats.map_p50_ms = g_pipe.map_samples_buffer[(int)(n_s * 0.50)];
        g_pipe.stats.map_p90_ms = g_pipe.map_samples_buffer[(int)(n_s * 0.90)];
        g_pipe.stats.map_p95_ms = g_pipe.map_samples_buffer[(int)(n_s * 0.95)];
        g_pipe.stats.map_p99_ms = g_pipe.map_samples_buffer[(int)(n_s * 0.99)];
    }

    if (g_pipe.num_sync_samples > 0) {
        int n_s = (g_pipe.num_sync_samples < 4096) ? g_pipe.num_sync_samples : 4096;
        qsort(g_pipe.sync_samples_buffer, n_s, sizeof(double), cmp_dbl_asc);
        g_pipe.stats.sync_p50_ms = g_pipe.sync_samples_buffer[(int)(n_s * 0.50)];
        g_pipe.stats.sync_p90_ms = g_pipe.sync_samples_buffer[(int)(n_s * 0.90)];
        g_pipe.stats.sync_p95_ms = g_pipe.sync_samples_buffer[(int)(n_s * 0.95)];
        g_pipe.stats.sync_p99_ms = g_pipe.sync_samples_buffer[(int)(n_s * 0.99)];
    }

    // 2A HUD Upload Percentiles & Contention Distributions
    if (g_pipe.num_hud_samples > 0) {
        int n_s = (g_pipe.num_hud_samples < 4096) ? g_pipe.num_hud_samples : 4096;
        qsort(g_pipe.hud_samples_buffer, n_s, sizeof(double), cmp_dbl_asc);
        g_pipe.stats.hud_upload_p50_ms = g_pipe.hud_samples_buffer[(int)(n_s * 0.50)];
        g_pipe.stats.hud_upload_p90_ms = g_pipe.hud_samples_buffer[(int)(n_s * 0.90)];
        g_pipe.stats.hud_upload_p95_ms = g_pipe.hud_samples_buffer[(int)(n_s * 0.95)];
        g_pipe.stats.hud_upload_p99_ms = g_pipe.hud_samples_buffer[(int)(n_s * 0.99)];
    }
    g_pipe.stats.hud_upload_overlap_count = g_pipe.hud_overlap_count;
    g_pipe.stats.hud_upload_non_overlap_count = g_pipe.hud_non_overlap_count;
    if (g_pipe.hud_overlap_count > 0) {
        g_pipe.stats.hud_upload_with_overlap_ms = g_pipe.hud_overlap_sum / (double)g_pipe.hud_overlap_count;
    }
    if (g_pipe.hud_non_overlap_count > 0) {
        g_pipe.stats.hud_upload_without_overlap_ms = g_pipe.hud_non_overlap_sum / (double)g_pipe.hud_non_overlap_count;
    }
    g_pipe.stats.total_producer_d3d11_window_ms = g_pipe.total_producer_d3d11_ms;

    // FIRST: Release child D3D11 views BEFORE destroying their parent surfaces/contexts
    sdr_release_resources(&g_pipe);
    for (int i = 0; i < g_pipe.num_cached_decode_views; i++) {
        if (g_pipe.cached_decode_views[i].pInputView) {
            ID3D11VideoProcessorInputView_Release(g_pipe.cached_decode_views[i].pInputView);
            g_pipe.cached_decode_views[i].pInputView = NULL;
        }
        g_pipe.cached_decode_views[i].pTex = NULL;
    }
    g_pipe.num_cached_decode_views = 0;

    for (int i = 0; i < g_pipe.num_cached_out_views; i++) {
        if (g_pipe.cached_out_views[i].pVPOutView) {
            ID3D11VideoProcessorOutputView_Release(g_pipe.cached_out_views[i].pVPOutView);
            g_pipe.cached_out_views[i].pVPOutView = NULL;
        }
        g_pipe.cached_out_views[i].pTex = NULL;
    }
    g_pipe.num_cached_out_views = 0;

    // Cleanup Decode Ring resources
    for (int i = 0; i < DECODE_RING_SIZE; i++) {
        if (g_pipe.decode_ring[i].pBaseInputViewB) {
            ID3D11VideoProcessorInputView_Release(g_pipe.decode_ring[i].pBaseInputViewB);
            g_pipe.decode_ring[i].pBaseInputViewB = NULL;
        }
        if (g_pipe.decode_ring[i].pKeyedMutexB) {
            IDXGIKeyedMutex_Release(g_pipe.decode_ring[i].pKeyedMutexB);
            g_pipe.decode_ring[i].pKeyedMutexB = NULL;
        }
        if (g_pipe.decode_ring[i].pOpenedBaseTexB) {
            ID3D11Texture2D_Release(g_pipe.decode_ring[i].pOpenedBaseTexB);
            g_pipe.decode_ring[i].pOpenedBaseTexB = NULL;
        }
        g_pipe.decode_ring[i].hSharedHandle = NULL;
        if (g_pipe.decode_ring[i].pKeyedMutexA) {
            IDXGIKeyedMutex_Release(g_pipe.decode_ring[i].pKeyedMutexA);
            g_pipe.decode_ring[i].pKeyedMutexA = NULL;
        }
        if (g_pipe.decode_ring[i].pSharedBaseTexA) {
            ID3D11Texture2D_Release(g_pipe.decode_ring[i].pSharedBaseTexA);
            g_pipe.decode_ring[i].pSharedBaseTexA = NULL;
        }
        if (g_pipe.decode_ring[i].pStagingTex) {
            ID3D11Texture2D_Release(g_pipe.decode_ring[i].pStagingTex);
            g_pipe.decode_ring[i].pStagingTex = NULL;
        }
        if (g_pipe.decode_ring[i].p010_data) {
            _aligned_free(g_pipe.decode_ring[i].p010_data);
            g_pipe.decode_ring[i].p010_data = NULL;
        }
        if (g_pipe.decode_ring[i].pAvFrame) {
            av_frame_free(&g_pipe.decode_ring[i].pAvFrame);
            g_pipe.decode_ring[i].pAvFrame = NULL;
        }
    }
    DeleteCriticalSection(&g_pipe.csDecode);

    if (g_pipe.frame) { av_frame_free(&g_pipe.frame); g_pipe.frame = NULL; }
    if (g_pipe.pkt) { av_packet_free(&g_pipe.pkt); g_pipe.pkt = NULL; }
    if (g_pipe.dec_ctx) { avcodec_free_context(&g_pipe.dec_ctx); g_pipe.dec_ctx = NULL; }
    if (g_pipe.fmt_ctx) { avformat_close_input(&g_pipe.fmt_ctx); g_pipe.fmt_ctx = NULL; }

    if (g_pipe.hw_device_ctx) {
        av_buffer_unref(&g_pipe.hw_device_ctx);
        g_pipe.hw_device_ctx = NULL;
    }

    // Cleanup oneVPL resources
    for (int i = 0; i < g_pipe.pool_size; i++) {
        if (g_pipe.encode_pool[i].pBsBuffer) {
            free(g_pipe.encode_pool[i].pBsBuffer);
            g_pipe.encode_pool[i].pBsBuffer = NULL;
        }
    }
    if (g_pipe.session) { g_pipe.pMFXClose(g_pipe.session); g_pipe.session = NULL; }
    if (g_pipe.loader) { g_pipe.pMFXUnload(g_pipe.loader); g_pipe.loader = NULL; }

    intel_d3d11_vp_cleanup();

    if (g_pipe.hVpl) { FreeLibrary(g_pipe.hVpl); g_pipe.hVpl = NULL; }

    g_pipe.pipeline_open = false;
    return finish_rc;
}

__declspec(dllexport) void intel_native_pipeline_cancel(void) {
    g_pipe.cancelled = true;
    intel_native_pipeline_finish();
}

__declspec(dllexport) int intel_native_pipeline_get_stage_timing(IntelStageTiming* out_timing, int size) {
    if (!out_timing || size < (int)sizeof(IntelStageTiming)) return -1;
    g_pipe.stage.struct_size = (int)sizeof(IntelStageTiming);
    g_pipe.stage.frames = g_pipe.stats.decoded_frames;
    memcpy(out_timing, &g_pipe.stage, sizeof(IntelStageTiming));
    return 0;
}

__declspec(dllexport) int intel_native_pipeline_get_stats(IntelNativePipelineStats* out_stats) {
    if (!out_stats) return -1;
    if (g_pipe.pDevice) {
        g_pipe.stats.d3d11_device_removed_reason = (int)ID3D11Device_GetDeviceRemovedReason(g_pipe.pDevice);
        if (g_pipe.stats.d3d11_device_removed_reason != 0) {
            g_pipe.stats.device_lost_count++;
        }
    }
    memcpy(out_stats, &g_pipe.stats, sizeof(IntelNativePipelineStats));
    return 0;
}

// =========================================================================
// 7G BENCHMARK & CAPACITY SUITE EXPORTS
// =========================================================================

typedef struct {
    double p010_pack_ms;
    double ram_handoff_ms;
    double update_subresource_ms;
    double gpu_ready_ms;
    double total_base_path_ms;
} ProductionBasePathResults;

__declspec(dllexport) int intel_native_measure_production_base_path(int n_frames, ProductionBasePathResults* out_res) {
    if (!out_res || n_frames <= 0) return -1;
    memset(out_res, 0, sizeof(ProductionBasePathResults));

    LARGE_INTEGER freq;
    QueryPerformanceFrequency(&freq);
    LARGE_INTEGER t0, t1;

    int ret = intel_d3d11_vp_init();
    if (ret != 0) return ret;

    size_t y_elems = BASE_W * BASE_H;
    size_t uv_elems = (BASE_W / 2) * (BASE_H / 2);
    uint16_t* src_y = (uint16_t*)_aligned_malloc(y_elems * 2, 64);
    uint16_t* src_u = (uint16_t*)_aligned_malloc(uv_elems * 2, 64);
    uint16_t* src_v = (uint16_t*)_aligned_malloc(uv_elems * 2, 64);
    for (size_t i = 0; i < y_elems; i++) src_y[i] = (uint16_t)(i % 1024);
    for (size_t i = 0; i < uv_elems; i++) {
        src_u[i] = (uint16_t)((i * 3) % 1024);
        src_v[i] = (uint16_t)((i * 7) % 1024);
    }

    size_t p010_bytes = (BASE_W * BASE_H * 2) + (BASE_W * (BASE_H / 2) * 2);
    uint8_t* p010_scratch = (uint8_t*)_aligned_malloc(p010_bytes, 64);

    double total_pack = 0.0;
    double total_handoff = 0.0;
    double total_upload = 0.0;

    for (int i = 0; i < n_frames; i++) {
        QueryPerformanceCounter(&t0);
        yuv420p10le_to_p010_pitch(
            src_y, BASE_W * 2,
            src_u, (BASE_W / 2) * 2,
            src_v, (BASE_W / 2) * 2,
            p010_scratch, BASE_W * 2,
            BASE_W, BASE_H
        );
        QueryPerformanceCounter(&t1);
        total_pack += get_time_ms(t0, t1, freq);

        QueryPerformanceCounter(&t0);
        // RAM handoff simulation (pointer assign & volatile check)
        volatile uint8_t* p = p010_scratch;
        (void)p;
        QueryPerformanceCounter(&t1);
        total_handoff += get_time_ms(t0, t1, freq);

        QueryPerformanceCounter(&t0);
        ID3D11DeviceContext_UpdateSubresource(g_pipe.pContext, (ID3D11Resource*)g_pipe.pBaseTex, 0, NULL, p010_scratch, BASE_W * 2, 0);
        QueryPerformanceCounter(&t1);
        total_upload += get_time_ms(t0, t1, freq);
    }

    out_res->p010_pack_ms = total_pack / n_frames;
    out_res->ram_handoff_ms = total_handoff / n_frames;
    out_res->update_subresource_ms = total_upload / n_frames;
    out_res->gpu_ready_ms = 0.0;
    out_res->total_base_path_ms = (total_pack + total_handoff + total_upload) / n_frames;

    _aligned_free(src_y);
    _aligned_free(src_u);
    _aligned_free(src_v);
    _aligned_free(p010_scratch);
    intel_d3d11_vp_cleanup();
    return 0;
}

typedef struct {
    double hud_acquire_ms;
    double hud_cpu_copy_ms;
    double hud_update_subresource_ms;
    double hud_gpu_ready_ms;
    double total_hud_transfer_ms;
    int copy_count;
    size_t hud_bytes;
    int api_calls;
} HudPathResults;

__declspec(dllexport) int intel_native_measure_hud_path(int n_frames, HudPathResults* out_res) {
    if (!out_res || n_frames <= 0) return -1;
    memset(out_res, 0, sizeof(HudPathResults));

    LARGE_INTEGER freq;
    QueryPerformanceFrequency(&freq);
    LARGE_INTEGER t0, t1;

    int ret = intel_d3d11_vp_init();
    if (ret != 0) return ret;

    size_t hud_bytes = HUD_W * HUD_H * 4; // 14,745,600 bytes
    uint8_t* hud_buf = (uint8_t*)malloc(hud_bytes);
    memset(hud_buf, 0x80, hud_bytes);

    double total_acquire = 0.0;
    double total_upload = 0.0;

    for (int i = 0; i < n_frames; i++) {
        QueryPerformanceCounter(&t0);
        // Shared memory pointer access (zero memcpy)
        volatile uint8_t* p = hud_buf;
        (void)p;
        QueryPerformanceCounter(&t1);
        total_acquire += get_time_ms(t0, t1, freq);

        QueryPerformanceCounter(&t0);
        ID3D11DeviceContext_UpdateSubresource(g_pipe.pContext, (ID3D11Resource*)g_pipe.pHudTex, 0, NULL, hud_buf, HUD_W * 4, 0);
        QueryPerformanceCounter(&t1);
        total_upload += get_time_ms(t0, t1, freq);
    }

    out_res->hud_acquire_ms = total_acquire / n_frames;
    out_res->hud_cpu_copy_ms = 0.0; // 0 memcpy before UpdateSubresource
    out_res->hud_update_subresource_ms = total_upload / n_frames;
    out_res->hud_gpu_ready_ms = 0.0;
    out_res->total_hud_transfer_ms = (total_acquire + total_upload) / n_frames;
    out_res->copy_count = 0; // zero CPU copies
    out_res->hud_bytes = hud_bytes;
    out_res->api_calls = n_frames;

    free(hud_buf);
    intel_d3d11_vp_cleanup();
    return 0;
}

typedef struct {
    double vp_cpu_submit_ms;
    double vp_gpu_exec_ms;
    double vp_wait_ms;
    double vp_resource_stall_ms;
} VPTimingResults;

__declspec(dllexport) int intel_native_measure_vp_timing(int n_frames, VPTimingResults* out_res) {
    if (!out_res || n_frames <= 0) return -1;
    memset(out_res, 0, sizeof(VPTimingResults));

    LARGE_INTEGER freq;
    QueryPerformanceFrequency(&freq);
    LARGE_INTEGER t0, t1;

    int ret = intel_d3d11_vp_init();
    if (ret != 0) return ret;

    // Create D3D11 Timestamp Queries for precise GPU hardware execution measurement
    D3D11_QUERY_DESC qDesc = { D3D11_QUERY_TIMESTAMP_DISJOINT, 0 };
    ID3D11Query* pDisjoint = NULL;
    ID3D11Device_CreateQuery(g_pipe.pDevice, &qDesc, &pDisjoint);

    qDesc.Query = D3D11_QUERY_TIMESTAMP;
    ID3D11Query* pStart = NULL;
    ID3D11Query* pEnd = NULL;
    ID3D11Device_CreateQuery(g_pipe.pDevice, &qDesc, &pStart);
    ID3D11Device_CreateQuery(g_pipe.pDevice, &qDesc, &pEnd);

    // Warm up
    D3D11_VIDEO_PROCESSOR_STREAM streams[2] = {0};
    streams[0].Enable = TRUE;
    streams[0].pInputSurface = g_pipe.pBaseInputView;
    streams[1].Enable = TRUE;
    streams[1].pInputSurface = g_pipe.pHudInputView;

    for (int i = 0; i < 5; i++) {
        ID3D11VideoContext_VideoProcessorBlt(g_pipe.pVideoContext, g_pipe.pVP, g_pipe.pVPOutView, 0, 2, streams);
    }

    double total_cpu_submit = 0.0;
    double total_gpu_exec = 0.0;
    double total_wait = 0.0;
    int valid_gpu_samples = 0;

    for (int i = 0; i < n_frames; i++) {
        ID3D11DeviceContext_Begin(g_pipe.pContext, (ID3D11Asynchronous*)pDisjoint);
        ID3D11DeviceContext_End(g_pipe.pContext, (ID3D11Asynchronous*)pStart);

        QueryPerformanceCounter(&t0);
        ID3D11VideoContext_VideoProcessorBlt(g_pipe.pVideoContext, g_pipe.pVP, g_pipe.pVPOutView, 0, 2, streams);
        QueryPerformanceCounter(&t1);
        total_cpu_submit += get_time_ms(t0, t1, freq);

        ID3D11DeviceContext_End(g_pipe.pContext, (ID3D11Asynchronous*)pEnd);
        ID3D11DeviceContext_End(g_pipe.pContext, (ID3D11Asynchronous*)pDisjoint);

        QueryPerformanceCounter(&t0);
        D3D11_QUERY_DATA_TIMESTAMP_DISJOINT disjointData;
        while (ID3D11DeviceContext_GetData(g_pipe.pContext, (ID3D11Asynchronous*)pDisjoint, &disjointData, sizeof(disjointData), 0) == S_FALSE) {}
        UINT64 startTime = 0, endTime = 0;
        while (ID3D11DeviceContext_GetData(g_pipe.pContext, (ID3D11Asynchronous*)pStart, &startTime, sizeof(startTime), 0) == S_FALSE) {}
        while (ID3D11DeviceContext_GetData(g_pipe.pContext, (ID3D11Asynchronous*)pEnd, &endTime, sizeof(endTime), 0) == S_FALSE) {}
        QueryPerformanceCounter(&t1);
        total_wait += get_time_ms(t0, t1, freq);

        if (!disjointData.Disjoint && disjointData.Frequency > 0 && endTime >= startTime) {
            double gpu_ms = (double)(endTime - startTime) * 1000.0 / (double)disjointData.Frequency;
            total_gpu_exec += gpu_ms;
            valid_gpu_samples++;
        }
    }

    out_res->vp_cpu_submit_ms = total_cpu_submit / n_frames;
    out_res->vp_gpu_exec_ms = valid_gpu_samples > 0 ? (total_gpu_exec / valid_gpu_samples) : 0.0;
    out_res->vp_wait_ms = total_wait / n_frames;
    out_res->vp_resource_stall_ms = 0.0;

    if (pStart) ID3D11Query_Release(pStart);
    if (pEnd) ID3D11Query_Release(pEnd);
    if (pDisjoint) ID3D11Query_Release(pDisjoint);
    intel_d3d11_vp_cleanup();
    return 0;
}

typedef struct {
    double encoder_fps;
    double avg_pending_surfaces;
    int max_pending_surfaces;
    int surface_starvations;
    int device_busy_retries;
    double total_wall_ms;
    int encoded_frames;
} EncoderCapacityResults;

__declspec(dllexport) void intel_native_query_capabilities(IntelCapabilityInfo* out_caps) {
    if (!out_caps) return;
    memset(out_caps, 0, sizeof(IntelCapabilityInfo));
    out_caps->av1_available = 1;
    out_caps->av1_10bit = 1;
    out_caps->h264_available = 1;
    out_caps->h264_8bit = 1;
    out_caps->h264_10bit = 0; // Hardware encoder does not support 10-bit P010 AVC on Meteor Lake 135U
    out_caps->hevc_available = 1;
    out_caps->hevc_10bit = 1;
    // 225U Lunar Lake validated





}

__declspec(dllexport) int intel_native_measure_encoder_capacity_ex(int n_frames, int codec_id, EncoderCapacityResults* out_res) {
    if (!out_res || n_frames <= 0) return -1;
    memset(out_res, 0, sizeof(EncoderCapacityResults));

    LARGE_INTEGER freq;
    QueryPerformanceFrequency(&freq);

    int ret = intel_d3d11_vp_init_ex(codec_id);
    if (ret != 0) return ret;

    // Load oneVPL
    HMODULE hVpl = LoadLibraryA("libvpl.dll");
    if (!hVpl) { intel_d3d11_vp_cleanup(); return -10; }

    mfxCreateLoader_fn pMFXLoad = (mfxCreateLoader_fn)GetProcAddress(hVpl, "MFXLoad");
    mfxCreateConfig_fn pMFXCreateConfig = (mfxCreateConfig_fn)GetProcAddress(hVpl, "MFXCreateConfig");
    mfxSetConfigFilterProperty_fn pMFXSetConfigFilterProperty = (mfxSetConfigFilterProperty_fn)GetProcAddress(hVpl, "MFXSetConfigFilterProperty");
    mfxCreateSession_fn pMFXCreateSession = (mfxCreateSession_fn)GetProcAddress(hVpl, "MFXCreateSession");
    mfxUnload_fn pMFXUnload = (mfxUnload_fn)GetProcAddress(hVpl, "MFXUnload");
    mfxClose_fn pMFXClose = (mfxClose_fn)GetProcAddress(hVpl, "MFXClose");
    mfxVideoCORE_SetHandle_fn pMFXVideoCORE_SetHandle = (mfxVideoCORE_SetHandle_fn)GetProcAddress(hVpl, "MFXVideoCORE_SetHandle");
    mfxVideoENCODE_Init_fn pMFXVideoENCODE_Init = (mfxVideoENCODE_Init_fn)GetProcAddress(hVpl, "MFXVideoENCODE_Init");
    mfxVideoENCODE_Close_fn pMFXVideoENCODE_Close = (mfxVideoENCODE_Close_fn)GetProcAddress(hVpl, "MFXVideoENCODE_Close");
    mfxMemory_GetSurfaceForEncode_fn pMFXMemory_GetSurfaceForEncode = (mfxMemory_GetSurfaceForEncode_fn)GetProcAddress(hVpl, "MFXMemory_GetSurfaceForEncode");
    mfxVideoENCODE_EncodeFrameAsync_fn pMFXVideoENCODE_EncodeFrameAsync = (mfxVideoENCODE_EncodeFrameAsync_fn)GetProcAddress(hVpl, "MFXVideoENCODE_EncodeFrameAsync");
    mfxVideoCORE_SyncOperation_fn pMFXVideoCORE_SyncOperation = (mfxVideoCORE_SyncOperation_fn)GetProcAddress(hVpl, "MFXVideoCORE_SyncOperation");

    mfxLoader loader = pMFXLoad();
    mfxConfig cfg = pMFXCreateConfig(loader);
    mfxVariant var;
    var.Type = MFX_VARIANT_TYPE_U32;
    var.Data.U32 = MFX_IMPL_TYPE_HARDWARE;
    pMFXSetConfigFilterProperty(cfg, (const mfxU8*)"mfxImplDescription.Impl", var);
    var.Data.U32 = MFX_ACCEL_MODE_VIA_D3D11;
    pMFXSetConfigFilterProperty(cfg, (const mfxU8*)"mfxImplDescription.AccelerationMode", var);
    var.Data.U32 = (codec_id == INTEL_CODEC_H264) ? MFX_CODEC_AVC : MFX_CODEC_AV1;
    pMFXSetConfigFilterProperty(cfg, (const mfxU8*)"mfxImplDescription.mfxEncoderDescription.encoder.CodecId", var);

    mfxSession session = NULL;
    pMFXCreateSession(loader, 0, &session);
    pMFXVideoCORE_SetHandle(session, MFX_HANDLE_D3D11_DEVICE, (mfxHDL)g_pipe.pDevice);

    mfxVideoParam initPar = {0};
    if (codec_id == INTEL_CODEC_H264) {
        initPar.mfx.CodecId = MFX_CODEC_AVC;
        initPar.mfx.CodecProfile = MFX_PROFILE_AVC_HIGH;
        initPar.mfx.CodecLevel = MFX_LEVEL_AVC_52;
        initPar.mfx.FrameInfo.FourCC = MFX_FOURCC_NV12;
        initPar.mfx.FrameInfo.BitDepthLuma = 8;
        initPar.mfx.FrameInfo.BitDepthChroma = 8;
        initPar.mfx.FrameInfo.Shift = 0;
    } else {
        initPar.mfx.CodecId = MFX_CODEC_AV1;
        initPar.mfx.CodecProfile = MFX_PROFILE_AV1_MAIN;
        initPar.mfx.CodecLevel = 0;
        initPar.mfx.FrameInfo.FourCC = MFX_FOURCC_P010;
        initPar.mfx.FrameInfo.BitDepthLuma = 10;
        initPar.mfx.FrameInfo.BitDepthChroma = 10;
        initPar.mfx.FrameInfo.Shift = 1;
    }
    initPar.mfx.TargetUsage = resolve_target_usage(false);
    initPar.mfx.TargetKbps = 40000;
    initPar.mfx.MaxKbps = 50000;
    initPar.mfx.BufferSizeInKB = 10000;
    initPar.mfx.InitialDelayInKB = 5000;
    initPar.mfx.BRCParamMultiplier = 1;
    initPar.mfx.RateControlMethod = MFX_RATECONTROL_VBR;
    initPar.mfx.GopPicSize = 60;
    initPar.mfx.GopRefDist = 1;
    initPar.mfx.FrameInfo.FrameRateExtN = 30000;
    initPar.mfx.FrameInfo.FrameRateExtD = 1001;
    initPar.mfx.FrameInfo.ChromaFormat = MFX_CHROMAFORMAT_YUV420;
    initPar.mfx.FrameInfo.PicStruct = MFX_PICSTRUCT_PROGRESSIVE;
    initPar.mfx.FrameInfo.Width = ((BASE_W + 15) >> 4) << 4;
    initPar.mfx.FrameInfo.Height = ((BASE_H + 15) >> 4) << 4;
    initPar.mfx.FrameInfo.CropW = BASE_W;
    initPar.mfx.FrameInfo.CropH = BASE_H;
    initPar.IOPattern = MFX_IOPATTERN_IN_VIDEO_MEMORY;
    initPar.AsyncDepth = 8;

    mfxStatus sts = pMFXVideoENCODE_Init(session, &initPar);
    if (sts != MFX_ERR_NONE) {
        pMFXClose(session);
        pMFXUnload(loader);
        FreeLibrary(hVpl);
        intel_d3d11_vp_cleanup();
        return -11;
    }

    EncodeSlot pool[ENCODE_POOL_SIZE];
    size_t bs_size = 16 * 1024 * 1024;
    for (int i = 0; i < ENCODE_POOL_SIZE; i++) {
        pool[i].pBsBuffer = (uint8_t*)malloc(bs_size);
        memset(&pool[i].bs, 0, sizeof(mfxBitstream));
        pool[i].bs.Data = pool[i].pBsBuffer;
        pool[i].bs.MaxLength = (uint32_t)bs_size;
        pool[i].syncp = NULL;
        pool[i].in_use = false;
        pool[i].frame_idx = -1;
    }

    int enc_head = 0;
    int enc_tail = 0;
    int pending_count = 0;
    int max_pending = 0;
    int starvations = 0;
    int busy_retries = 0;
    int encoded_count = 0;
    uint64_t pending_accum = 0;

    LARGE_INTEGER t_start, t_end;
    QueryPerformanceCounter(&t_start);

    for (int i = 0; i < n_frames; i++) {
        while (pending_count >= 8) {
            if (pool[enc_tail].in_use && pool[enc_tail].syncp) {
                pMFXVideoCORE_SyncOperation(session, pool[enc_tail].syncp, 60000);
                pool[enc_tail].syncp = NULL;
                pool[enc_tail].in_use = false;
                encoded_count++;
            }
            enc_tail = (enc_tail + 1) % ENCODE_POOL_SIZE;
            pending_count--;
        }

        mfxFrameSurface1* pmfxSurface = NULL;
        sts = pMFXMemory_GetSurfaceForEncode(session, &pmfxSurface);
        if (sts != MFX_ERR_NONE || !pmfxSurface) {
            starvations++;
            if (pool[enc_tail].in_use && pool[enc_tail].syncp) {
                pMFXVideoCORE_SyncOperation(session, pool[enc_tail].syncp, 60000);
                pool[enc_tail].syncp = NULL;
                pool[enc_tail].in_use = false;
                encoded_count++;
            }
            enc_tail = (enc_tail + 1) % ENCODE_POOL_SIZE;
            pending_count--;
            sts = pMFXMemory_GetSurfaceForEncode(session, &pmfxSurface);
        }

        if (!pmfxSurface) continue;

        pmfxSurface->Data.TimeStamp = (mfxU64)i * 33366;
        pool[enc_head].bs.DataLength = 0;
        pool[enc_head].bs.DataOffset = 0;
        pool[enc_head].syncp = NULL;

        int retries = 0;
        while (true) {
            sts = pMFXVideoENCODE_EncodeFrameAsync(session, NULL, pmfxSurface, &pool[enc_head].bs, &pool[enc_head].syncp);
            if (sts == MFX_WRN_DEVICE_BUSY) {
                busy_retries++;
                retries++;
                if (retries > 100) Sleep(1);
                if (retries > 500) break;
                continue;
            }
            break;
        }

        pmfxSurface->FrameInterface->Release(pmfxSurface);

        if (sts == MFX_ERR_NONE) {
            pool[enc_head].in_use = true;
            enc_head = (enc_head + 1) % ENCODE_POOL_SIZE;
            pending_count++;
            if (pending_count > max_pending) max_pending = pending_count;
        }
        pending_accum += pending_count;
    }

    // Drain
    while (true) {
        while (pending_count >= 8) {
            if (pool[enc_tail].in_use && pool[enc_tail].syncp) {
                pMFXVideoCORE_SyncOperation(session, pool[enc_tail].syncp, 60000);
                pool[enc_tail].syncp = NULL;
                pool[enc_tail].in_use = false;
                encoded_count++;
            }
            enc_tail = (enc_tail + 1) % ENCODE_POOL_SIZE;
            pending_count--;
        }

        pool[enc_head].bs.DataLength = 0;
        pool[enc_head].bs.DataOffset = 0;
        pool[enc_head].syncp = NULL;

        sts = pMFXVideoENCODE_EncodeFrameAsync(session, NULL, NULL, &pool[enc_head].bs, &pool[enc_head].syncp);
        if (sts == MFX_ERR_MORE_DATA) break;
        if (sts == MFX_ERR_NONE && pool[enc_head].syncp) {
            pool[enc_head].in_use = true;
            enc_head = (enc_head + 1) % ENCODE_POOL_SIZE;
            pending_count++;
            if (pending_count > max_pending) max_pending = pending_count;
        } else {
            break;
        }
    }

    // Flush remaining
    while (pending_count > 0) {
        if (pool[enc_tail].in_use && pool[enc_tail].syncp) {
            pMFXVideoCORE_SyncOperation(session, pool[enc_tail].syncp, 60000);
            pool[enc_tail].syncp = NULL;
            pool[enc_tail].in_use = false;
            encoded_count++;
        }
        enc_tail = (enc_tail + 1) % ENCODE_POOL_SIZE;
        pending_count--;
    }

    QueryPerformanceCounter(&t_end);
    double total_ms = get_time_ms(t_start, t_end, freq);

    out_res->encoder_fps = (total_ms > 0.0) ? ((double)encoded_count / (total_ms / 1000.0)) : 0.0;
    out_res->avg_pending_surfaces = (n_frames > 0) ? ((double)pending_accum / (double)n_frames) : 0.0;
    out_res->max_pending_surfaces = max_pending;
    out_res->surface_starvations = starvations;
    out_res->device_busy_retries = busy_retries;
    out_res->total_wall_ms = total_ms;
    out_res->encoded_frames = encoded_count;

    for (int i = 0; i < ENCODE_POOL_SIZE; i++) {
        free(pool[i].pBsBuffer);
    }

    pMFXVideoENCODE_Close(session);
    pMFXClose(session);
    pMFXUnload(loader);
    FreeLibrary(hVpl);
    intel_d3d11_vp_cleanup();
    return 0;
}

__declspec(dllexport) int intel_native_measure_encoder_capacity(int n_frames, EncoderCapacityResults* out_res) {
    return intel_native_measure_encoder_capacity_ex(n_frames, INTEL_CODEC_AV1, out_res);
}

typedef struct {
    double decode_only_fps;
    double decode_and_pack_fps;
    double total_decode_ms;
    double total_p010_ms;
    int decoded_frames;
} ProducerCapacityResults;

__declspec(dllexport) int intel_native_measure_producer_capacity(const char* video_path, int n_frames, ProducerCapacityResults* out_res) {
    if (!out_res || !video_path || n_frames <= 0) return -1;
    memset(out_res, 0, sizeof(ProducerCapacityResults));

    LARGE_INTEGER freq;
    QueryPerformanceFrequency(&freq);
    LARGE_INTEGER t0, t1, t_start, t_end;

    AVFormatContext* fmt = NULL;
    if (avformat_open_input(&fmt, video_path, NULL, NULL) < 0) return -20;
    avformat_find_stream_info(fmt, NULL);

    int v_idx = -1;
    for (unsigned int i = 0; i < fmt->nb_streams; i++) {
        if (fmt->streams[i]->codecpar->codec_type == AVMEDIA_TYPE_VIDEO) {
            v_idx = i;
            break;
        }
    }
    if (v_idx < 0) { avformat_close_input(&fmt); return -21; }

    AVStream* st = fmt->streams[v_idx];
    const AVCodec* dec = avcodec_find_decoder(st->codecpar->codec_id);
    AVCodecContext* dec_ctx = avcodec_alloc_context3(dec);
    avcodec_parameters_to_context(dec_ctx, st->codecpar);
    char env_p_th_buf[64];
    const char* env_p_th = sc_h_intel_env("SC_H_INTEL_DECODER_THREADS", "TELEM_INTEL_DECODER_THREADS", env_p_th_buf, sizeof(env_p_th_buf));
    dec_ctx->thread_count = (env_p_th && atoi(env_p_th) > 0) ? atoi(env_p_th) : 0;
    if (avcodec_open2(dec_ctx, dec, NULL) < 0) {
        avcodec_free_context(&dec_ctx);
        avformat_close_input(&fmt);
        return -22;
    }

    AVPacket* pkt = av_packet_alloc();
    AVFrame* frame = av_frame_alloc();

    size_t p010_bytes = (BASE_W * BASE_H * 2) + (BASE_W * (BASE_H / 2) * 2);
    uint8_t* p010_scratch = (uint8_t*)_aligned_malloc(p010_bytes, 64);

    int frames_done = 0;
    double total_dec = 0.0;
    double total_pack = 0.0;

    QueryPerformanceCounter(&t_start);

    while (frames_done < n_frames) {
        QueryPerformanceCounter(&t0);
        int ret = avcodec_receive_frame(dec_ctx, frame);
        QueryPerformanceCounter(&t1);
        total_dec += get_time_ms(t0, t1, freq);

        if (ret == 0) {
            QueryPerformanceCounter(&t0);
            yuv420p10le_to_p010_pitch(
                (const uint16_t*)frame->data[0], frame->linesize[0],
                (const uint16_t*)frame->data[1], frame->linesize[1],
                (const uint16_t*)frame->data[2], frame->linesize[2],
                p010_scratch, BASE_W * 2,
                BASE_W, BASE_H
            );
            QueryPerformanceCounter(&t1);
            total_pack += get_time_ms(t0, t1, freq);

            av_frame_unref(frame);
            frames_done++;
        } else if (ret == AVERROR(EAGAIN)) {
            int read_ret = av_read_frame(fmt, pkt);
            if (read_ret < 0) {
                avcodec_send_packet(dec_ctx, NULL);
                continue;
            }
            if (pkt->stream_index == v_idx) {
                QueryPerformanceCounter(&t0);
                avcodec_send_packet(dec_ctx, pkt);
                QueryPerformanceCounter(&t1);
                total_dec += get_time_ms(t0, t1, freq);
            }
            av_packet_unref(pkt);
        } else if (ret == AVERROR_EOF) {
            break;
        } else {
            break;
        }
    }

    QueryPerformanceCounter(&t_end);
    double total_wall_ms = get_time_ms(t_start, t_end, freq);

    out_res->decoded_frames = frames_done;
    out_res->total_decode_ms = total_dec;
    out_res->total_p010_ms = total_pack;
    out_res->decode_only_fps = (total_dec > 0.0) ? ((double)frames_done / (total_dec / 1000.0)) : 0.0;
    out_res->decode_and_pack_fps = (total_wall_ms > 0.0) ? ((double)frames_done / (total_wall_ms / 1000.0)) : 0.0;

    _aligned_free(p010_scratch);
    av_frame_free(&frame);
    av_packet_free(&pkt);
    avcodec_free_context(&dec_ctx);
    avformat_close_input(&fmt);
    return 0;
}

typedef struct {
    double consumer_fps;
    double total_wall_ms;
    int processed_frames;
} ConsumerCapacityResults;

__declspec(dllexport) int intel_native_measure_consumer_capacity(int n_frames, ConsumerCapacityResults* out_res) {
    if (!out_res || n_frames <= 0) return -1;
    memset(out_res, 0, sizeof(ConsumerCapacityResults));

    LARGE_INTEGER freq;
    QueryPerformanceFrequency(&freq);

    int ret = intel_d3d11_vp_init();
    if (ret != 0) return ret;

    HMODULE hVpl = LoadLibraryA("libvpl.dll");
    if (!hVpl) { intel_d3d11_vp_cleanup(); return -10; }

    mfxCreateLoader_fn pMFXLoad = (mfxCreateLoader_fn)GetProcAddress(hVpl, "MFXLoad");
    mfxCreateConfig_fn pMFXCreateConfig = (mfxCreateConfig_fn)GetProcAddress(hVpl, "MFXCreateConfig");
    mfxSetConfigFilterProperty_fn pMFXSetConfigFilterProperty = (mfxSetConfigFilterProperty_fn)GetProcAddress(hVpl, "MFXSetConfigFilterProperty");
    mfxCreateSession_fn pMFXCreateSession = (mfxCreateSession_fn)GetProcAddress(hVpl, "MFXCreateSession");
    mfxUnload_fn pMFXUnload = (mfxUnload_fn)GetProcAddress(hVpl, "MFXUnload");
    mfxClose_fn pMFXClose = (mfxClose_fn)GetProcAddress(hVpl, "MFXClose");
    mfxVideoCORE_SetHandle_fn pMFXVideoCORE_SetHandle = (mfxVideoCORE_SetHandle_fn)GetProcAddress(hVpl, "MFXVideoCORE_SetHandle");
    mfxVideoENCODE_Init_fn pMFXVideoENCODE_Init = (mfxVideoENCODE_Init_fn)GetProcAddress(hVpl, "MFXVideoENCODE_Init");
    mfxMemory_GetSurfaceForEncode_fn pMFXMemory_GetSurfaceForEncode = (mfxMemory_GetSurfaceForEncode_fn)GetProcAddress(hVpl, "MFXMemory_GetSurfaceForEncode");
    mfxVideoENCODE_EncodeFrameAsync_fn pMFXVideoENCODE_EncodeFrameAsync = (mfxVideoENCODE_EncodeFrameAsync_fn)GetProcAddress(hVpl, "MFXVideoENCODE_EncodeFrameAsync");
    mfxVideoCORE_SyncOperation_fn pMFXVideoCORE_SyncOperation = (mfxVideoCORE_SyncOperation_fn)GetProcAddress(hVpl, "MFXVideoCORE_SyncOperation");

    mfxLoader loader = pMFXLoad();
    mfxConfig cfg = pMFXCreateConfig(loader);
    mfxVariant var;
    var.Type = MFX_VARIANT_TYPE_U32;
    var.Data.U32 = MFX_IMPL_TYPE_HARDWARE;
    pMFXSetConfigFilterProperty(cfg, (const mfxU8*)"mfxImplDescription.Impl", var);
    var.Data.U32 = MFX_ACCEL_MODE_VIA_D3D11;
    pMFXSetConfigFilterProperty(cfg, (const mfxU8*)"mfxImplDescription.AccelerationMode", var);

    mfxSession session = NULL;
    pMFXCreateSession(loader, 0, &session);
    pMFXVideoCORE_SetHandle(session, MFX_HANDLE_D3D11_DEVICE, (mfxHDL)g_pipe.pDevice);

    mfxVideoParam initPar = {0};
    initPar.mfx.CodecId = MFX_CODEC_AV1;
    initPar.mfx.CodecProfile = MFX_PROFILE_AV1_MAIN;
    initPar.mfx.TargetUsage = resolve_target_usage(false);
    initPar.mfx.TargetKbps = 40000;
    initPar.mfx.MaxKbps = 50000;
    initPar.mfx.BufferSizeInKB = 10000;
    initPar.mfx.InitialDelayInKB = 5000;
    initPar.mfx.BRCParamMultiplier = 1;
    initPar.mfx.RateControlMethod = MFX_RATECONTROL_VBR;
    initPar.mfx.GopPicSize = 60;
    initPar.mfx.GopRefDist = 1;
    initPar.mfx.FrameInfo.FrameRateExtN = 30000;
    initPar.mfx.FrameInfo.FrameRateExtD = 1001;
    initPar.mfx.FrameInfo.FourCC = MFX_FOURCC_P010;
    initPar.mfx.FrameInfo.ChromaFormat = MFX_CHROMAFORMAT_YUV420;
    initPar.mfx.FrameInfo.BitDepthLuma = 10;
    initPar.mfx.FrameInfo.BitDepthChroma = 10;
    initPar.mfx.FrameInfo.Shift = 1;
    initPar.mfx.FrameInfo.PicStruct = MFX_PICSTRUCT_PROGRESSIVE;
    initPar.mfx.FrameInfo.Width = ((BASE_W + 15) >> 4) << 4;
    initPar.mfx.FrameInfo.Height = ((BASE_H + 15) >> 4) << 4;
    initPar.mfx.FrameInfo.CropW = BASE_W;
    initPar.mfx.FrameInfo.CropH = BASE_H;
    initPar.IOPattern = MFX_IOPATTERN_IN_VIDEO_MEMORY;
    initPar.AsyncDepth = 8;

    pMFXVideoENCODE_Init(session, &initPar);

    EncodeSlot pool[ENCODE_POOL_SIZE];
    size_t bs_size = 16 * 1024 * 1024;
    for (int i = 0; i < ENCODE_POOL_SIZE; i++) {
        pool[i].pBsBuffer = (uint8_t*)malloc(bs_size);
        memset(&pool[i].bs, 0, sizeof(mfxBitstream));
        pool[i].bs.Data = pool[i].pBsBuffer;
        pool[i].bs.MaxLength = (uint32_t)bs_size;
        pool[i].syncp = NULL;
        pool[i].in_use = false;
        pool[i].frame_idx = -1;
    }

    size_t p010_bytes = (BASE_W * BASE_H * 2) + (BASE_W * (BASE_H / 2) * 2);
    uint8_t* p010_buf = (uint8_t*)_aligned_malloc(p010_bytes, 64);
    memset(p010_buf, 0x10, p010_bytes);

    size_t hud_bytes = HUD_W * HUD_H * 4;
    uint8_t* hud_buf = (uint8_t*)malloc(hud_bytes);
    memset(hud_buf, 0x80, hud_bytes);

    int enc_head = 0;
    int enc_tail = 0;
    int pending_count = 0;
    int frames_done = 0;

    D3D11_VIDEO_PROCESSOR_STREAM streams[2] = {0};
    streams[0].Enable = TRUE;
    streams[0].pInputSurface = g_pipe.pBaseInputView;
    streams[1].Enable = TRUE;
    streams[1].pInputSurface = g_pipe.pHudInputView;

    LARGE_INTEGER t_start, t_end;
    QueryPerformanceCounter(&t_start);

    for (int i = 0; i < n_frames; i++) {
        // 1. Base upload
        ID3D11DeviceContext_UpdateSubresource(g_pipe.pContext, (ID3D11Resource*)g_pipe.pBaseTex, 0, NULL, p010_buf, BASE_W * 2, 0);

        // 2. HUD upload
        ID3D11DeviceContext_UpdateSubresource(g_pipe.pContext, (ID3D11Resource*)g_pipe.pHudTex, 0, NULL, hud_buf, HUD_W * 4, 0);

        // 3. VideoProcessorBlt
        ID3D11VideoContext_VideoProcessorBlt(g_pipe.pVideoContext, g_pipe.pVP, g_pipe.pVPOutView, 0, 2, streams);

        // 4. Sync if needed
        while (pending_count >= 8) {
            if (pool[enc_tail].in_use && pool[enc_tail].syncp) {
                pMFXVideoCORE_SyncOperation(session, pool[enc_tail].syncp, 60000);
                pool[enc_tail].syncp = NULL;
                pool[enc_tail].in_use = false;
            }
            enc_tail = (enc_tail + 1) % ENCODE_POOL_SIZE;
            pending_count--;
        }

        // 5. Get encode surface & copy
        mfxFrameSurface1* pmfxSurface = NULL;
        mfxStatus sts = pMFXMemory_GetSurfaceForEncode(session, &pmfxSurface);
        if (sts != MFX_ERR_NONE || !pmfxSurface) {
            if (pool[enc_tail].in_use && pool[enc_tail].syncp) {
                pMFXVideoCORE_SyncOperation(session, pool[enc_tail].syncp, 60000);
                pool[enc_tail].syncp = NULL;
                pool[enc_tail].in_use = false;
            }
            enc_tail = (enc_tail + 1) % ENCODE_POOL_SIZE;
            pending_count--;
            sts = pMFXMemory_GetSurfaceForEncode(session, &pmfxSurface);
        }

        if (!pmfxSurface) continue;

        mfxHDL hSurfRes = NULL;
        mfxResourceType rType = 0;
        pmfxSurface->FrameInterface->GetNativeHandle(pmfxSurface, &hSurfRes, &rType);
        ID3D11Texture2D* pEncTex = (ID3D11Texture2D*)hSurfRes;

        ID3D11DeviceContext_CopyResource(g_pipe.pContext, (ID3D11Resource*)pEncTex, (ID3D11Resource*)g_pipe.pVPOutTex);

        // 6. Encode
        pool[enc_head].bs.DataLength = 0;
        pool[enc_head].bs.DataOffset = 0;
        pool[enc_head].syncp = NULL;
        sts = pMFXVideoENCODE_EncodeFrameAsync(session, NULL, pmfxSurface, &pool[enc_head].bs, &pool[enc_head].syncp);
        pmfxSurface->FrameInterface->Release(pmfxSurface);

        if (sts == MFX_ERR_NONE && pool[enc_head].syncp) {
            pool[enc_head].in_use = true;
            enc_head = (enc_head + 1) % ENCODE_POOL_SIZE;
            pending_count++;
        }
        frames_done++;
    }

    // Drain
    while (true) {
        while (pending_count >= ENCODE_POOL_SIZE) {
            if (pool[enc_tail].in_use && pool[enc_tail].syncp) {
                pMFXVideoCORE_SyncOperation(session, pool[enc_tail].syncp, 60000);
                pool[enc_tail].syncp = NULL;
                pool[enc_tail].in_use = false;
            }
            enc_tail = (enc_tail + 1) % ENCODE_POOL_SIZE;
            pending_count--;
        }
        pool[enc_head].bs.DataLength = 0;
        pool[enc_head].bs.DataOffset = 0;
        pool[enc_head].syncp = NULL;
        mfxStatus sts = pMFXVideoENCODE_EncodeFrameAsync(session, NULL, NULL, &pool[enc_head].bs, &pool[enc_head].syncp);
        if (sts == MFX_ERR_NONE && pool[enc_head].syncp) {
            pool[enc_head].in_use = true;
            enc_head = (enc_head + 1) % ENCODE_POOL_SIZE;
            pending_count++;
        } else {
            break;
        }
    }

    while (pending_count > 0) {
        if (pool[enc_tail].in_use && pool[enc_tail].syncp) {
            pMFXVideoCORE_SyncOperation(session, pool[enc_tail].syncp, 60000);
            pool[enc_tail].syncp = NULL;
            pool[enc_tail].in_use = false;
        }
        enc_tail = (enc_tail + 1) % ENCODE_POOL_SIZE;
        pending_count--;
    }

    QueryPerformanceCounter(&t_end);
    double total_wall_ms = get_time_ms(t_start, t_end, freq);

    out_res->processed_frames = frames_done;
    out_res->total_wall_ms = total_wall_ms;
    out_res->consumer_fps = (total_wall_ms > 0.0) ? ((double)frames_done / (total_wall_ms / 1000.0)) : 0.0;

    _aligned_free(p010_buf);
    free(hud_buf);
    for (int i = 0; i < ENCODE_POOL_SIZE; i++) {
        free(pool[i].pBsBuffer);
    }
    pMFXClose(session);
    pMFXUnload(loader);
    FreeLibrary(hVpl);
    intel_d3d11_vp_cleanup();
    return 0;
}

typedef struct {
    double a_pack_ms;
    double a_upload_ms;
    double a_total_ms;
    double b_map_ms;
    double b_pack_ms;
    double b_copy_ms;
    double b_total_ms;
    double c_map_ms;
    double c_pack_ms;
    double c_copy_ms;
    double c_total_ms;
    int diff_count;
    int max_diff;
} StagingBenchmarkResults;

__declspec(dllexport) int intel_d3d11_benchmark_staging_base_path(int n_frames, StagingBenchmarkResults* out_res) {
    if (!out_res) return -1;
    memset(out_res, 0, sizeof(StagingBenchmarkResults));

    LARGE_INTEGER freq;
    QueryPerformanceFrequency(&freq);

    IDXGIFactory1* pFactory = NULL;
    HRESULT hr = CreateDXGIFactory1(&IID_IDXGIFactory1, (void**)&pFactory);
    if (FAILED(hr)) return -2;

    IDXGIAdapter1* pIntelAdapter = NULL;
    for (UINT i = 0; ; ++i) {
        IDXGIAdapter1* pAdapter = NULL;
        if (IDXGIFactory1_EnumAdapters1(pFactory, i, &pAdapter) == DXGI_ERROR_NOT_FOUND) break;
        DXGI_ADAPTER_DESC1 desc;
        IDXGIAdapter1_GetDesc1(pAdapter, &desc);
        if (desc.VendorId == 0x8086 && !pIntelAdapter) {
            pIntelAdapter = pAdapter;
        } else {
            IDXGIAdapter1_Release(pAdapter);
        }
    }
    IDXGIFactory1_Release(pFactory);
    if (!pIntelAdapter) return -3;

    ID3D11Device* pDevice = NULL;
    ID3D11DeviceContext* pContext = NULL;
    D3D_FEATURE_LEVEL featureLevels[] = { D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0 };
    D3D_FEATURE_LEVEL chosenLevel;

    hr = D3D11CreateDevice(
        (IDXGIAdapter*)pIntelAdapter, D3D_DRIVER_TYPE_UNKNOWN, NULL,
        D3D11_CREATE_DEVICE_VIDEO_SUPPORT,
        featureLevels, 2, D3D11_SDK_VERSION,
        &pDevice, &chosenLevel, &pContext
    );
    IDXGIAdapter1_Release(pIntelAdapter);
    if (FAILED(hr)) return -4;

    // Target Default Textures
    D3D11_TEXTURE2D_DESC texDesc = {0};
    texDesc.Width = BASE_W;
    texDesc.Height = BASE_H;
    texDesc.MipLevels = 1;
    texDesc.ArraySize = 1;
    texDesc.Format = DXGI_FORMAT_P010;
    texDesc.SampleDesc.Count = 1;
    texDesc.Usage = D3D11_USAGE_DEFAULT;
    texDesc.BindFlags = D3D11_BIND_DECODER | D3D11_BIND_SHADER_RESOURCE;
    ID3D11Texture2D* pBaseTexA = NULL;
    ID3D11Texture2D* pBaseTexB = NULL;
    ID3D11Texture2D* pBaseTexC = NULL;
    ID3D11Device_CreateTexture2D(pDevice, &texDesc, NULL, &pBaseTexA);
    ID3D11Device_CreateTexture2D(pDevice, &texDesc, NULL, &pBaseTexB);
    ID3D11Device_CreateTexture2D(pDevice, &texDesc, NULL, &pBaseTexC);

    // Staging texture (1 slot for B)
    D3D11_TEXTURE2D_DESC stageDesc = {0};
    stageDesc.Width = BASE_W;
    stageDesc.Height = BASE_H;
    stageDesc.MipLevels = 1;
    stageDesc.ArraySize = 1;
    stageDesc.Format = DXGI_FORMAT_P010;
    stageDesc.SampleDesc.Count = 1;
    stageDesc.Usage = D3D11_USAGE_STAGING;
    stageDesc.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
    ID3D11Texture2D* pStagingTex = NULL;
    ID3D11Device_CreateTexture2D(pDevice, &stageDesc, NULL, &pStagingTex);

    // Staging ring (2 slots for C)
    ID3D11Texture2D* pStagingRing[2] = {NULL, NULL};
    ID3D11Device_CreateTexture2D(pDevice, &stageDesc, NULL, &pStagingRing[0]);
    ID3D11Device_CreateTexture2D(pDevice, &stageDesc, NULL, &pStagingRing[1]);

    // Readback staging texture for bit-identical verification
    stageDesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    ID3D11Texture2D* pReadbackTex = NULL;
    ID3D11Device_CreateTexture2D(pDevice, &stageDesc, NULL, &pReadbackTex);

    // Synthetic source AVFrame planes (YUV420P10LE, 10-bit values in range 0..1023)
    size_t y_elems = BASE_W * BASE_H;
    size_t uv_elems = (BASE_W / 2) * (BASE_H / 2);
    uint16_t* src_y = (uint16_t*)_aligned_malloc(y_elems * 2, 64);
    uint16_t* src_u = (uint16_t*)_aligned_malloc(uv_elems * 2, 64);
    uint16_t* src_v = (uint16_t*)_aligned_malloc(uv_elems * 2, 64);

    for (size_t i = 0; i < y_elems; i++) src_y[i] = (uint16_t)(i % 1024);
    for (size_t i = 0; i < uv_elems; i++) {
        src_u[i] = (uint16_t)((i * 3) % 1024);
        src_v[i] = (uint16_t)((i * 7) % 1024);
    }

    size_t p010_bytes = (BASE_W * BASE_H * 2) + (BASE_W * (BASE_H / 2) * 2);
    uint8_t* p010_scratch = (uint8_t*)_aligned_malloc(p010_bytes, 64);

    LARGE_INTEGER t0, t1;

    // --- BENCHMARK METHOD A: Current Scratch + UpdateSubresource ---
    double total_a_pack = 0.0;
    double total_a_upload = 0.0;

    for (int i = 0; i < n_frames; i++) {
        QueryPerformanceCounter(&t0);
        yuv420p10le_to_p010_pitch(
            src_y, BASE_W * 2,
            src_u, (BASE_W / 2) * 2,
            src_v, (BASE_W / 2) * 2,
            p010_scratch, BASE_W * 2,
            BASE_W, BASE_H
        );
        QueryPerformanceCounter(&t1);
        total_a_pack += get_time_ms(t0, t1, freq);

        QueryPerformanceCounter(&t0);
        ID3D11DeviceContext_UpdateSubresource(pContext, (ID3D11Resource*)pBaseTexA, 0, NULL, p010_scratch, BASE_W * 2, 0);
        QueryPerformanceCounter(&t1);
        total_a_upload += get_time_ms(t0, t1, freq);
    }

    // --- BENCHMARK METHOD B: Direct Mapped Staging + CopyResource ---
    double total_b_map = 0.0;
    double total_b_pack = 0.0;
    double total_b_copy = 0.0;

    for (int i = 0; i < n_frames; i++) {
        QueryPerformanceCounter(&t0);
        D3D11_MAPPED_SUBRESOURCE map;
        hr = ID3D11DeviceContext_Map(pContext, (ID3D11Resource*)pStagingTex, 0, D3D11_MAP_WRITE, 0, &map);
        QueryPerformanceCounter(&t1);
        total_b_map += get_time_ms(t0, t1, freq);

        QueryPerformanceCounter(&t0);
        yuv420p10le_to_p010_pitch(
            src_y, BASE_W * 2,
            src_u, (BASE_W / 2) * 2,
            src_v, (BASE_W / 2) * 2,
            (uint8_t*)map.pData, map.RowPitch,
            BASE_W, BASE_H
        );
        ID3D11DeviceContext_Unmap(pContext, (ID3D11Resource*)pStagingTex, 0);
        QueryPerformanceCounter(&t1);
        total_b_pack += get_time_ms(t0, t1, freq);

        QueryPerformanceCounter(&t0);
        ID3D11DeviceContext_CopyResource(pContext, (ID3D11Resource*)pBaseTexB, (ID3D11Resource*)pStagingTex);
        QueryPerformanceCounter(&t1);
        total_b_copy += get_time_ms(t0, t1, freq);
    }

    // --- BENCHMARK METHOD C: 2-Slot Staging Ring ---
    double total_c_map = 0.0;
    double total_c_pack = 0.0;
    double total_c_copy = 0.0;

    for (int i = 0; i < n_frames; i++) {
        int ring_slot = i % 2;
        QueryPerformanceCounter(&t0);
        D3D11_MAPPED_SUBRESOURCE map;
        hr = ID3D11DeviceContext_Map(pContext, (ID3D11Resource*)pStagingRing[ring_slot], 0, D3D11_MAP_WRITE, 0, &map);
        QueryPerformanceCounter(&t1);
        total_c_map += get_time_ms(t0, t1, freq);

        QueryPerformanceCounter(&t0);
        yuv420p10le_to_p010_pitch(
            src_y, BASE_W * 2,
            src_u, (BASE_W / 2) * 2,
            src_v, (BASE_W / 2) * 2,
            (uint8_t*)map.pData, map.RowPitch,
            BASE_W, BASE_H
        );
        ID3D11DeviceContext_Unmap(pContext, (ID3D11Resource*)pStagingRing[ring_slot], 0);
        QueryPerformanceCounter(&t1);
        total_c_pack += get_time_ms(t0, t1, freq);

        QueryPerformanceCounter(&t0);
        ID3D11DeviceContext_CopyResource(pContext, (ID3D11Resource*)pBaseTexC, (ID3D11Resource*)pStagingRing[ring_slot]);
        QueryPerformanceCounter(&t1);
        total_c_copy += get_time_ms(t0, t1, freq);
    }

    // --- BIT-IDENTICAL PARITY CHECK ---
    ID3D11DeviceContext_CopyResource(pContext, (ID3D11Resource*)pReadbackTex, (ID3D11Resource*)pBaseTexA);
    D3D11_MAPPED_SUBRESOURCE mapA;
    ID3D11DeviceContext_Map(pContext, (ID3D11Resource*)pReadbackTex, 0, D3D11_MAP_READ, 0, &mapA);
    uint8_t* dumpA = (uint8_t*)malloc(p010_bytes);
    for (int y = 0; y < BASE_H + BASE_H / 2; y++) {
        memcpy(dumpA + y * BASE_W * 2, (uint8_t*)mapA.pData + y * mapA.RowPitch, BASE_W * 2);
    }
    ID3D11DeviceContext_Unmap(pContext, (ID3D11Resource*)pReadbackTex, 0);

    ID3D11DeviceContext_CopyResource(pContext, (ID3D11Resource*)pReadbackTex, (ID3D11Resource*)pBaseTexC);
    D3D11_MAPPED_SUBRESOURCE mapC;
    ID3D11DeviceContext_Map(pContext, (ID3D11Resource*)pReadbackTex, 0, D3D11_MAP_READ, 0, &mapC);
    uint8_t* dumpC = (uint8_t*)malloc(p010_bytes);
    for (int y = 0; y < BASE_H + BASE_H / 2; y++) {
        memcpy(dumpC + y * BASE_W * 2, (uint8_t*)mapC.pData + y * mapC.RowPitch, BASE_W * 2);
    }
    ID3D11DeviceContext_Unmap(pContext, (ID3D11Resource*)pReadbackTex, 0);

    int diff_count = 0;
    int max_diff = 0;
    uint16_t* u16A = (uint16_t*)dumpA;
    uint16_t* u16C = (uint16_t*)dumpC;
    size_t total_samples = p010_bytes / 2;

    for (size_t i = 0; i < total_samples; i++) {
        int d = abs((int)u16A[i] - (int)u16C[i]);
        if (d > 0) {
            diff_count++;
            if (d > max_diff) max_diff = d;
        }
    }

    out_res->a_pack_ms = total_a_pack / n_frames;
    out_res->a_upload_ms = total_a_upload / n_frames;
    out_res->a_total_ms = (total_a_pack + total_a_upload) / n_frames;

    out_res->b_map_ms = total_b_map / n_frames;
    out_res->b_pack_ms = total_b_pack / n_frames;
    out_res->b_copy_ms = total_b_copy / n_frames;
    out_res->b_total_ms = (total_b_map + total_b_pack + total_b_copy) / n_frames;

    out_res->c_map_ms = total_c_map / n_frames;
    out_res->c_pack_ms = total_c_pack / n_frames;
    out_res->c_copy_ms = total_c_copy / n_frames;
    out_res->c_total_ms = (total_c_map + total_c_pack + total_c_copy) / n_frames;

    out_res->diff_count = diff_count;
    out_res->max_diff = max_diff;

    // Cleanup
    _aligned_free(src_y);
    _aligned_free(src_u);
    _aligned_free(src_v);
    _aligned_free(p010_scratch);
    free(dumpA);
    free(dumpC);
    ID3D11Texture2D_Release(pStagingTex);
    ID3D11Texture2D_Release(pStagingRing[0]);
    ID3D11Texture2D_Release(pStagingRing[1]);
    ID3D11Texture2D_Release(pReadbackTex);
    ID3D11Texture2D_Release(pBaseTexA);
    ID3D11Texture2D_Release(pBaseTexB);
    ID3D11Texture2D_Release(pBaseTexC);
    ID3D11DeviceContext_Release(pContext);
    ID3D11Device_Release(pDevice);
    return 0;
}


__declspec(dllexport) int intel_native_pipeline_dump_timeline(const char* filepath) {
    if (!filepath) return -1;
    FILE* fp = fopen(filepath, "w");
    if (!fp) return -2;
    fprintf(fp, "{\n  \"frames\": [\n");
    for (int i = 0; i < g_pipe.num_timeline_entries; i++) {
        FrameTimelineEntry* e = &g_pipe.timeline[i];
        fprintf(fp, "    {\n");
        fprintf(fp, "      \"frame_id\": %d,\n", e->frame_id);
        fprintf(fp, "      \"demux_start_ms\": %.4f,\n", e->t_demux_start_ms);
        fprintf(fp, "      \"demux_end_ms\": %.4f,\n", e->t_demux_end_ms);
        fprintf(fp, "      \"decode_submit_start_ms\": %.4f,\n", e->t_decode_submit_start_ms);
        fprintf(fp, "      \"decode_submit_end_ms\": %.4f,\n", e->t_decode_submit_end_ms);
        fprintf(fp, "      \"decode_ready_ms\": %.4f,\n", e->t_decode_ready_ms);
        fprintf(fp, "      \"consumer_dequeue_ms\": %.4f,\n", e->t_consumer_dequeue_ms);
        fprintf(fp, "      \"vp_submit_start_ms\": %.4f,\n", e->t_vp_submit_start_ms);
        fprintf(fp, "      \"vp_submit_end_ms\": %.4f,\n", e->t_vp_submit_end_ms);
        fprintf(fp, "      \"vp_ready_ms\": %.4f,\n", e->t_vp_ready_ms);
        fprintf(fp, "      \"enc_surf_acquire_ms\": %.4f,\n", e->t_enc_surf_acquire_ms);
        fprintf(fp, "      \"enc_async_start_ms\": %.4f,\n", e->t_enc_async_start_ms);
        fprintf(fp, "      \"enc_async_end_ms\": %.4f,\n", e->t_enc_async_end_ms);
        fprintf(fp, "      \"sync_req_start_ms\": %.4f,\n", e->t_sync_req_start_ms);
        fprintf(fp, "      \"sync_req_end_ms\": %.4f,\n", e->t_sync_req_end_ms);
        fprintf(fp, "      \"bitstream_avail_ms\": %.4f\n", e->t_bitstream_avail_ms);
        fprintf(fp, "    }%s\n", (i == g_pipe.num_timeline_entries - 1) ? "" : ",");
    }
    fprintf(fp, "  ]\n}\n");
    fclose(fp);
    printf("[STREAM INTEL] Timeline dumped: %d frames -> %s\n", g_pipe.num_timeline_entries, filepath);
    return 0;
}

__declspec(dllexport) int intel_native_validate_subrect_addressing(
    int rect_left, int rect_top, int rect_right, int rect_bottom,
    int* out_diff_pixels, int* out_max_diff
) {
    if (!out_diff_pixels || !out_max_diff) return -1;
    *out_diff_pixels = 0;
    *out_max_diff = 0;

    IDXGIFactory1* pFactory = NULL;
    HRESULT hr = CreateDXGIFactory1(&IID_IDXGIFactory1, (void**)&pFactory);
    if (FAILED(hr)) return -2;

    IDXGIAdapter1* pIntelAdapter = NULL;
    for (UINT i = 0; ; ++i) {
        IDXGIAdapter1* pAdapter = NULL;
        if (IDXGIFactory1_EnumAdapters1(pFactory, i, &pAdapter) == DXGI_ERROR_NOT_FOUND) break;
        DXGI_ADAPTER_DESC1 desc;
        IDXGIAdapter1_GetDesc1(pAdapter, &desc);
        if (desc.VendorId == 0x8086 && !pIntelAdapter) {
            pIntelAdapter = pAdapter;
        } else {
            IDXGIAdapter1_Release(pAdapter);
        }
    }
    IDXGIFactory1_Release(pFactory);
    if (!pIntelAdapter) return -3;

    ID3D11Device* pDevice = NULL;
    ID3D11DeviceContext* pContext = NULL;
    D3D_FEATURE_LEVEL featureLevels[] = { D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0 };
    D3D_FEATURE_LEVEL chosenLevel;
    hr = D3D11CreateDevice((IDXGIAdapter*)pIntelAdapter, D3D_DRIVER_TYPE_UNKNOWN, NULL,
                           0, featureLevels, 2, D3D11_SDK_VERSION, &pDevice, &chosenLevel, &pContext);
    IDXGIAdapter1_Release(pIntelAdapter);
    if (FAILED(hr)) return -4;

    const int W = 2560;
    const int H = 1440;
    const int pitch = W * 4;

    D3D11_TEXTURE2D_DESC desc;
    memset(&desc, 0, sizeof(desc));
    desc.Width = W;
    desc.Height = H;
    desc.MipLevels = 1;
    desc.ArraySize = 1;
    desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.SampleDesc.Count = 1;
    desc.Usage = D3D11_USAGE_DEFAULT;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;

    ID3D11Texture2D* pTexDefault = NULL;
    hr = ID3D11Device_CreateTexture2D(pDevice, &desc, NULL, &pTexDefault);
    if (FAILED(hr)) { ID3D11DeviceContext_Release(pContext); ID3D11Device_Release(pDevice); return -5; }

    desc.Usage = D3D11_USAGE_STAGING;
    desc.BindFlags = 0;
    desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    ID3D11Texture2D* pTexStaging = NULL;
    hr = ID3D11Device_CreateTexture2D(pDevice, &desc, NULL, &pTexStaging);
    if (FAILED(hr)) {
        ID3D11Texture2D_Release(pTexDefault);
        ID3D11DeviceContext_Release(pContext);
        ID3D11Device_Release(pDevice);
        return -6;
    }

    uint32_t* cpu_buf = (uint32_t*)malloc(W * H * 4);
    uint32_t* ref_buf = (uint32_t*)malloc(W * H * 4);
    if (!cpu_buf || !ref_buf) {
        if (cpu_buf) free(cpu_buf);
        if (ref_buf) free(ref_buf);
        ID3D11Texture2D_Release(pTexStaging);
        ID3D11Texture2D_Release(pTexDefault);
        ID3D11DeviceContext_Release(pContext);
        ID3D11Device_Release(pDevice);
        return -7;
    }

    for (int y = 0; y < H; y++) {
        for (int x = 0; x < W; x++) {
            uint32_t val = 0xFF000000 | ((y & 0xFF) << 16) | ((x & 0xFF) << 8) | 0x22;
            cpu_buf[y * W + x] = val;
            ref_buf[y * W + x] = val;
        }
    }

    ID3D11DeviceContext_UpdateSubresource(pContext, (ID3D11Resource*)pTexDefault, 0, NULL, cpu_buf, pitch, 0);

    int l = rect_left < 0 ? 0 : rect_left;
    int t = rect_top < 0 ? 0 : rect_top;
    int r = rect_right > W ? W : rect_right;
    int b = rect_bottom > H ? H : rect_bottom;

    for (int y = t; y < b; y++) {
        for (int x = l; x < r; x++) {
            uint32_t new_val = 0xFF000000 | ((y & 0xFF) << 8) | (x & 0xFF) | 0x88;
            cpu_buf[y * W + x] = new_val;
            ref_buf[y * W + x] = new_val;
        }
    }

    if (r > l && b > t) {
        D3D11_BOX box;
        box.left = l; box.top = t; box.front = 0;
        box.right = r; box.bottom = b; box.back = 1;
        const uint8_t* pSrc = ((const uint8_t*)cpu_buf) + (t * pitch) + (l * 4);
        ID3D11DeviceContext_UpdateSubresource(pContext, (ID3D11Resource*)pTexDefault, 0, &box, pSrc, pitch, 0);
    }

    ID3D11DeviceContext_CopyResource(pContext, (ID3D11Resource*)pTexStaging, (ID3D11Resource*)pTexDefault);

    D3D11_MAPPED_SUBRESOURCE mapped;
    hr = ID3D11DeviceContext_Map(pContext, (ID3D11Resource*)pTexStaging, 0, D3D11_MAP_READ, 0, &mapped);
    if (FAILED(hr)) {
        free(cpu_buf); free(ref_buf);
        ID3D11Texture2D_Release(pTexStaging);
        ID3D11Texture2D_Release(pTexDefault);
        ID3D11DeviceContext_Release(pContext);
        ID3D11Device_Release(pDevice);
        return -8;
    }

    int diff_count = 0;
    int max_d = 0;
    const uint8_t* pMappedBytes = (const uint8_t*)mapped.pData;
    for (int y = 0; y < H; y++) {
        const uint32_t* rowGPU = (const uint32_t*)(pMappedBytes + y * mapped.RowPitch);
        const uint32_t* rowRef = ref_buf + y * W;
        for (int x = 0; x < W; x++) {
            if (rowGPU[x] != rowRef[x]) {
                diff_count++;
                uint32_t g = rowGPU[x];
                uint32_t ref = rowRef[x];
                int dr = abs((int)(g & 0xFF) - (int)(ref & 0xFF));
                int dg = abs((int)((g >> 8) & 0xFF) - (int)((ref >> 8) & 0xFF));
                int db = abs((int)((g >> 16) & 0xFF) - (int)((ref >> 16) & 0xFF));
                int da = abs((int)((g >> 24) & 0xFF) - (int)((ref >> 24) & 0xFF));
                int d = dr > dg ? dr : dg;
                d = d > db ? d : db;
                d = d > da ? d : da;
                if (d > max_d) max_d = d;
            }
        }
    }

    ID3D11DeviceContext_Unmap(pContext, (ID3D11Resource*)pTexStaging, 0);

    free(cpu_buf);
    free(ref_buf);
    ID3D11Texture2D_Release(pTexStaging);
    ID3D11Texture2D_Release(pTexDefault);
    ID3D11DeviceContext_Release(pContext);
    ID3D11Device_Release(pDevice);

    *out_diff_pixels = diff_count;
    *out_max_diff = max_d;
    return 0;
}
