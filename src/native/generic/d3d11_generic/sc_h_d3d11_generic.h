/*
 * sc_h_d3d11_generic.h - versioned C ABI of the vendor-neutral Generic D3D11
 * backend (runtime/generic/bin/sc_h_d3d11_generic.dll).
 *
 * Every struct starts with struct_size; callers set it to sizeof(struct) and the
 * DLL refuses smaller structs.  New fields are only ever appended.
 */
#ifndef SC_H_D3D11_GENERIC_H
#define SC_H_D3D11_GENERIC_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define SC_H_GENERIC_ABI_VERSION 2

#define SC_H_GENERIC_OK 0
#define SC_H_GENERIC_EOF 1
#define SC_H_GENERIC_ERR_ARGS -1
#define SC_H_GENERIC_ERR_ABI -2
#define SC_H_GENERIC_ERR_ADAPTER -10
#define SC_H_GENERIC_ERR_DEVICE -11
#define SC_H_GENERIC_ERR_HWDEVICE -12
#define SC_H_GENERIC_ERR_PLANAR_VIEWS -13
#define SC_H_GENERIC_ERR_SHADERS -14
#define SC_H_GENERIC_ERR_INPUT -20
#define SC_H_GENERIC_ERR_NO_VIDEO -21
#define SC_H_GENERIC_ERR_DECODER -22
#define SC_H_GENERIC_ERR_SOURCE_FORMAT -23
#define SC_H_GENERIC_ERR_ENCODER_MISSING -30
#define SC_H_GENERIC_ERR_ENCODER_FRAMES -31
#define SC_H_GENERIC_ERR_ENCODER_OPEN -32
#define SC_H_GENERIC_ERR_ENCODER_OUTPUT -33
#define SC_H_GENERIC_ERR_ENCODER_PROFILE -34
#define SC_H_GENERIC_ERR_OUTPUT -40
#define SC_H_GENERIC_ERR_DECODE -50
#define SC_H_GENERIC_ERR_ENCODE -51
#define SC_H_GENERIC_ERR_WRITE -52
#define SC_H_GENERIC_ERR_STATE -60
#define SC_H_GENERIC_ERR_CANCELLED -61

typedef struct ScHGenericAdapterInfo {
    int32_t struct_size;
    int32_t index;
    char name[128];                 /* UTF-8 */
    uint32_t vendor_id, device_id, subsys_id, revision;
    uint32_t luid_low;
    int32_t luid_high;
    uint64_t dedicated_video_memory, dedicated_system_memory, shared_system_memory;
    uint64_t driver_version;        /* UMD version, 4 x 16 bit */
    int32_t is_software;            /* DXGI_ADAPTER_FLAG_SOFTWARE (WARP / Basic Render) */
    int32_t d3d11_ok;
    int32_t feature_level;          /* e.g. 0xb100 */
    int32_t video_device_ok;
    uint32_t fmt_bgra8, fmt_rgba8, fmt_nv12, fmt_p010;   /* D3D11_FORMAT_SUPPORT */
    int32_t nv12_planar_views;      /* RTV+SRV on NV12 planes actually created */
    int32_t p010_planar_views;      /* RTV+SRV on P010 planes actually created */
    int32_t dec_hevc_main, dec_hevc_main10, dec_h264;    /* profile present + output format */
    int32_t dec_hevc_main10_4k;     /* a decoder config exists for 3840x2160 P010 */
    int32_t vp_ok;                  /* D3D11 VideoProcessor enumerator 4K */
    int32_t vp_p010_in, vp_p010_out, vp_nv12_in, vp_nv12_out, vp_bgra_in;
    int32_t d2d_ok;                 /* Direct2D 1.0 render target on a BGRA D3D11 texture */
    int32_t d2d11_ok;               /* Direct2D 1.1: IDXGIDevice + D2D1CreateDevice + ID2D1DeviceContext + BGRA premul target */
    int32_t gpu_hud_ok;             /* Full Generic GPU HUD ready (D3D11 BGRA_SUPPORT + D2D1.1 + effects + DWrite + WIC + compiled in) */
    uint32_t gpu_hud_caps;          /* Bitmask SC_H_GENERIC_HUD_CAP_* of verified GPU HUD capabilities */
    int32_t reserved[13];
} ScHGenericAdapterInfo;

#define SC_H_GENERIC_HUD_CAP_D3D11_BGRA       (1u << 0)
#define SC_H_GENERIC_HUD_CAP_DXGI_DEVICE      (1u << 1)
#define SC_H_GENERIC_HUD_CAP_D2D1_DEVICE      (1u << 2)
#define SC_H_GENERIC_HUD_CAP_D2D1_CONTEXT     (1u << 3)
#define SC_H_GENERIC_HUD_CAP_D2D1_TARGET      (1u << 4)
#define SC_H_GENERIC_HUD_CAP_D2D1_EFFECTS     (1u << 5)
#define SC_H_GENERIC_HUD_CAP_DWRITE           (1u << 6)
#define SC_H_GENERIC_HUD_CAP_WIC              (1u << 7)
#define SC_H_GENERIC_HUD_CAP_COMPILED_IN      (1u << 8)

typedef struct ScHGenericEncoderProbe {
    int32_t struct_size;
    int32_t status;                 /* SC_H_GENERIC_OK or SC_H_GENERIC_ERR_* */
    int32_t opened;                 /* avcodec_open2 succeeded */
    int32_t frames_sent, packets;
    int32_t hw_frames_input;        /* encoder consumed D3D11 (or derived) surfaces */
    int32_t sps_found;
    int32_t sps_profile_idc;        /* 1 Main, 2 Main10 */
    int32_t sps_bit_depth_luma;
    int32_t sps_bit_depth_chroma;
    int32_t accepted_bit_rate_kbps, accepted_max_rate_kbps, accepted_buffer_kbits;
    double open_ms, first_packet_ms;
    char message[256];
    int32_t amf_main10_gate_overridden;
    int32_t reserved[15];
} ScHGenericEncoderProbe;

typedef struct ScHGenericSourceSegment {
    int32_t struct_size;
    const char* input_path;
    int64_t first_frame;
    int64_t frame_count;
} ScHGenericSourceSegment;

typedef struct ScHGenericPipelineConfig {
    int32_t struct_size;
    int32_t abi_version;
    int32_t adapter_index;          /* DXGI EnumAdapters1 index; -1 = use LUID */
    uint32_t luid_low;
    int32_t luid_high;
    const char* input_path;         /* UTF-8 */
    const char* encoder_name;       /* hevc_amf / hevc_nvenc / hevc_qsv / hevc_mf */
    void* output_handle;            /* HANDLE receiving the Annex-B bitstream */
    const char* output_path;        /* used when output_handle is NULL */
    int32_t out_width, out_height;
    int32_t hud_width, hud_height;
    int32_t main10;                 /* bit depth only: 1 = HEVC Main10 / P010, 0 = Main / NV12 (see color_signal) */
    int32_t full_range;
    int32_t target_kbps, max_kbps, buffer_kbits;
    int32_t gop;
    int32_t fps_num, fps_den;
    int32_t allow_hw_decode;
    int32_t max_frames;             /* 0 = whole source */
    const char* quality;            /* encoder speed preset hint: speed/balanced/quality */
    int32_t color_signal;           /* P10.53E, formerly reserved[0]: SC_H_GENERIC_COLOR_SIGNAL_*; 0 = legacy (main10 => HLG) */
    int32_t reserved[15];
    int32_t segment_count;          /* ABI 2: retained source-local CFR ranges */
    const ScHGenericSourceSegment* segments;
} ScHGenericPipelineConfig;

typedef struct ScHGenericRect {
    int32_t x, y, w, h;
} ScHGenericRect;

typedef struct ScHGenericPipelineStats {
    int32_t struct_size;
    char adapter_name[128];
    uint32_t vendor_id, device_id;
    uint32_t luid_low;
    int32_t luid_high;
    int32_t feature_level;
    char encoder_name[32];
    char decoder_mode[32];          /* D3D11VA / SOFTWARE */
    int32_t zero_copy_decode;       /* decoder surface consumed on the render device */
    int32_t zero_copy_encode;       /* encoder consumed the rendered surface without CPU */
    int32_t main10;
    int32_t frames_decoded, frames_encoded, packets_written;
    int64_t bytes_written;
    double t_device_ms, t_decoder_open_ms, t_encoder_open_ms, t_open_total_ms;
    double t_first_decoded_ms, t_first_encoded_ms;   /* from pipeline open */
    double sum_decode_ms, sum_upload_base_ms, sum_hud_upload_ms, sum_composite_ms;
    double sum_encode_send_ms, sum_encode_receive_ms, sum_write_ms;
    double max_step_ms;
    int64_t hud_upload_bytes;
    int64_t base_upload_bytes;      /* software-decode fallback only */
    int32_t encoder_eagain;         /* send_frame had to drain first (GPU back-pressure) */
    double t_finish_ms;
    uint64_t vram_current_usage, vram_peak_usage, vram_budget;
    int32_t accepted_bit_rate_kbps, accepted_max_rate_kbps, accepted_buffer_kbits;
    int32_t sps_profile_idc, sps_bit_depth_luma;
    int32_t amf_main10_gate_overridden;  /* diagnostic SC_H_GENERIC_AMF_MAIN10_GATE=override was applied */
    /* native AMF encoder ("amf_native", P2.A) */
    int32_t amf_ring;                    /* render-target surfaces owned by the pipeline */
    int32_t amf_inflight_max;            /* max frames submitted but not yet returned */
    int32_t amf_input_full;              /* SubmitInput returned AMF_INPUT_FULL */
    int32_t amf_query_timeout;           /* QueryOutput waits in the driver (no polling sleep) */
    int32_t qp_samples, qp_min, qp_max;  /* per-frame average QP from AMF statistics */
    double sum_amf_wait_ms;              /* time blocked waiting for a free surface / output */
    double qp_sum;
    uint64_t amf_runtime_version;        /* AMFQueryVersion */
    int32_t color_signal;                /* P10.53E, formerly reserved[0]: applied SC_H_GENERIC_COLOR_SIGNAL_* (0 = older DLL) */
    int32_t reserved[1];
} ScHGenericPipelineStats;

/* ---- output colour signal (P10.53E; additive, SC_H_GENERIC_ABI_VERSION unchanged) ----
 * Bit depth (main10) and colour signalling are independent.  The HUD RGB->YUV
 * matrix and the encoder VUI (primaries / transfer / matrix) follow the signal;
 * the video codes themselves are composited unchanged.  A DLL that exports
 * sc_h_generic_get_color_caps() reads ScHGenericPipelineConfig.color_signal; an older DLL ignores
 * the field (it was reserved), so callers must check the capability first. */
#define SC_H_GENERIC_COLOR_SIGNAL_LEGACY      0  /* main10 ? HLG BT.2020 : SDR BT.709 (pre-P10.53E behaviour) */
#define SC_H_GENERIC_COLOR_SIGNAL_SDR_BT709   1  /* SDR: BT.709 primaries, BT.709 transfer, BT.709 matrix; 8- or 10-bit */
#define SC_H_GENERIC_COLOR_SIGNAL_HLG_BT2020  2  /* HLG: BT.2020 primaries, ARIB STD-B67, BT.2020 NCL matrix; 10-bit only */

#define SC_H_GENERIC_COLOR_CAP_SDR8_BT709     (1u << 0)
#define SC_H_GENERIC_COLOR_CAP_HLG10_BT2020   (1u << 1)
#define SC_H_GENERIC_COLOR_CAP_SDR10_BT709    (1u << 2)
#define SC_H_GENERIC_COLOR_CAP_SIGNAL_FIELD   (1u << 3)  /* ScHGenericPipelineConfig/ScHGenericPipelineStats.color_signal honoured */


/* ---- display-only preview tap (additive; SC_H_GENERIC_ABI_VERSION unchanged) --------
 * After the HUD is composited into the encoder surface, every ``every_n_frames``
 * output frames a small BGRA copy (YUV->RGB, box-filtered, optionally rotated
 * 180) is rendered on the GPU into a 3-slot staging ring and read back
 * asynchronously (event query + DO_NOT_WAIT map).  The latest ready frame is
 * kept on the CPU for sc_h_generic_preview_poll(); a busy ring drops the preview frame,
 * never an encoded frame, and nothing here ever waits for the GPU. */
typedef struct ScHGenericPreviewConfig {
    int32_t struct_size;
    int32_t width, height;          /* BGRA output size */
    int32_t every_n_frames;         /* capture cadence in output frames, >= 1 */
    int32_t rot180;                 /* encoded frames are stored rotated by 180 degrees: show upright */
    int32_t enabled;                /* initial state, see sc_h_generic_preview_set_enabled */
    int32_t reserved[10];
} ScHGenericPreviewConfig;

typedef struct ScHGenericPreviewFrame {
    int32_t struct_size;
    int32_t width, height;
    int32_t frame_index;            /* output frame the preview shows */
    int64_t sequence;               /* increases with every new preview frame */
    int32_t reserved[4];
} ScHGenericPreviewFrame;

typedef struct ScHGenericPreviewStats {
    int32_t struct_size;
    int32_t offered;                /* capture opportunities while enabled */
    int32_t captured;               /* GPU pass + copy submitted */
    int32_t ready;                  /* frames read back into the CPU buffer */
    int32_t dropped_busy;           /* ring full: preview frame skipped */
    int32_t errors;
    int32_t polled;                 /* frames handed out by sc_h_generic_preview_poll */
    int32_t disabled_after_errors;
    double sum_capture_cpu_ms, max_capture_cpu_ms, sum_collect_cpu_ms;
    int32_t reserved[8];
} ScHGenericPreviewStats;

#ifdef __cplusplus
}
#endif

#endif
