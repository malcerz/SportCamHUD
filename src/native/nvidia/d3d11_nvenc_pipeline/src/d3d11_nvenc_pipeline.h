#ifndef D3D11_NVENC_PIPELINE_H
#define D3D11_NVENC_PIPELINE_H

#include <windows.h>
#include <d3d10.h>
#include <d3d11.h>
#include <d3d11_1.h>
#include <dxgi1_4.h>
#include <d2d1_1.h>
#include <d2d1effects.h>
#include <dwrite.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <mferror.h>
#include <psapi.h>

#include <vector>
#include <queue>
#include <string>
#include <map>
#include <memory>
#include <chrono>
#include <thread>
#include <atomic>
#include <mutex>
#include <fstream>
#include <cmath>

#include "nvEncodeAPI.h"
#include "telem_nvenc_api.h"
#include "indicators/indicator_base.h"
#include "indicators/font_cache.h"
#include "indicators/icon_cache.h"
#include "indicators/text_indicator.h"
#include "indicators/time_display_indicator.h"
#include "indicators/bar_indicator.h"
#include "indicators/segment_bar_indicator.h"
#include "indicators/gauge_indicator.h"
#include "indicators/chart_indicator.h"
#include "indicators/map_indicator.h"
#include "indicators/lean_indicator.h"

// RAII helper to safely release COM interfaces
template <typename T>
inline void SafeRelease(T*& ptr) {
    if (ptr) {
        ptr->Release();
        ptr = nullptr;
    }
}

struct FrameLifecycleLog {
    uint32_t frame_index;
    uint64_t qpc_timestamp;

    int ring_slot;
    int wrap_count;

    int slot_owner_before;
    int slot_owner_after;
    int slot_in_flight;

    uint32_t submitted_input_frame;
    int submitted_slot;

    size_t ownership_queue_depth;

    void* hud_texture_ptr;
    void* d2d_target_ptr;
    void* vp_hud_input_view_ptr;

    int hud_query_status_before_reuse;
    int vp_query_status_before_reuse;

    int begin_draw_status;
    uint32_t end_draw_hresult;
    uint32_t d2d_flush_hresult;
    uint64_t d2d_tag1;
    uint64_t d2d_tag2;
    bool composite_result;
    uint32_t vp_blt_hresult;

    int encoded_frame;
    int released_input_frame;
    int released_slot;

    uint32_t active_indicators;
    uint32_t device_removed_reason;
};

class D3D11NvencPipeline {
public:
    D3D11NvencPipeline();
    ~D3D11NvencPipeline();

    bool Configure(const TelemNvencConfig& config);
    bool OpenVideo(const std::wstring& video_path);
    bool SetVideoSequence(const TelemVideoClipDesc* clips, uint32_t count);
    bool SetTelemetry(const TelemFrameState* states, uint32_t count);
    bool AddFontFile(const wchar_t* path) { return m_font_cache.AddCustomFontFile(path); }
    bool SetIndicators(const TelemIndicatorDesc* indicators, uint32_t count);
    void SetHudRotation(int rotate_180) { m_hud_rotate_180 = rotate_180; }
    void DumpPreEncP010(int slot, const char* out_path);
    bool SetChartSamples(const char* indicator_key, const float* samples, uint32_t sample_count);
    bool SetChartStatic(const char* indicator_key, const uint8_t* rgba, uint32_t width, uint32_t height, float x, float y);
    bool SetGaugeNeedleStyle(const char* indicator_key, float tip_width_px, float marker_radius_px, uint32_t marker_argb);
    bool SetMapRoute(const double* lats, const double* lons, uint32_t count);
    bool PreloadMapTile(int32_t z, int32_t x, int32_t y, const void* data, uint32_t size_bytes);
    void GetMapCacheStats(TelemMapCacheStats& out_stats);
    bool RenderHudFrameToFile(uint32_t frame_index, const std::wstring& output_png_path);
    bool RenderHudFrameToBuffer(uint32_t frame_index, void* out_bgra_buffer, uint32_t buffer_size, uint32_t* out_width, uint32_t* out_height, uint32_t* out_pitch);

    bool StartExport(const std::wstring& output_hevc_path, uint32_t start_frame, uint32_t frame_count, bool include_hud);
    void Cancel();
    bool WaitCompletion(uint32_t timeout_ms);

    void GetProgress(TelemProgressInfo& out_progress);
    void GetStats(TelemPipelineStats& out_stats);
    void GetCompressionStats(TelemCompressionStats& out_stats);
    bool ExportCompressionCsv(const wchar_t* csv_path);

    void CloseVideo();
    void Destroy();

    // Live Render Preview Tap (Stage 8L.4)
    bool ConfigurePreviewTap(uint32_t width, uint32_t height, double target_fps);
    void ReleasePreviewTap();
    bool PollPreviewFrame(uint8_t* out_bgra, uint32_t buffer_size, uint32_t* out_width, uint32_t* out_height, uint32_t* out_frame_idx, double* out_pts);

    // P10.54J: adapter actually used by this pipeline (DXGI description chosen in SelectAdapter()).
    bool GetAdapterInfo(wchar_t* out_name, uint32_t name_chars, uint32_t* out_vendor_id, uint32_t* out_device_id, uint64_t* out_luid) const;
    // P10.54J diagnostics: production VideoProcessor composite of translucent patches over a constant
    // background, read back before NVENC (see telem_nvenc_debug_alpha_probe in telem_nvenc_api.h).
    bool DebugAlphaProbe(const float* alphas, uint32_t count, uint32_t bg_y10, int32_t unpremultiply, float* out_values);

    // P10.54L2: explicit colour signal (see TelemColorConfig in telem_nvenc_api.h).
    bool SetColorConfig(const TelemColorConfig& config);
    bool GetColorInfo(TelemColorInfo& out_info) const;
    bool DebugCompositeFrame(const void* video_planes, uint32_t video_bytes, const void* hud_bgra, uint32_t hud_bytes,
                             int32_t hud_premultiplied, void* out_planes, uint32_t out_bytes);

    // P10.56G: timestamped streaming output (NUT container with NVENC outputTimeStamp PTS).
    bool SetStreamConfig(const TelemNvStreamConfig& config);

private:
    // P10.54L2 colour helpers
    bool ValidateColorSetup();
    void ApplyPreviewColorSpaces();
    bool EnsureColorCompositeResources();
    void ReleaseColorCompositeResources();
    bool CompositeExplicit(ID3D11VideoProcessorInputView* pVideoInView, int ring_slot, bool include_hud);
    DXGI_FORMAT DecodeFormat() const;
    DXGI_FORMAT OutputFormat() const { return (m_config.bit_depth == 10) ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12; }
    // Core Subsystems
    bool SelectAdapter();
    bool CreateDevice();
    bool CreateHudResources();
    bool CreateDWrite();
    bool CreateBrushes();
    bool CreateVideoProcessor();
    bool CreateRingResources();

    // Decoder & Multi-Clip Chaining
    bool InitDecoder();
    bool OpenClip(uint32_t clip_idx);
    bool SwitchToNextClip();
    bool SeekToGlobalFrame(uint32_t target_global_frame);
    void CloseDecoder();
    ID3D11VideoProcessorInputView* AcquireDecoderFrame(int64_t& out_pts, uint32_t& out_flags);

    // Direct2D HUD
    HRESULT RenderHud(const TelemFrameState& state, int slot);
    bool SaveTextureToPng(ID3D11Texture2D* pTex, const wchar_t* output_png_path);

    // Compositing
    bool Composite(ID3D11VideoProcessorInputView* pVideoInView, int ring_slot, bool include_hud);
    // P10.54J: D2D renders premultiplied BGRA, the D3D11 VideoProcessor blends stream alpha as straight
    // colour; convert the HUD slot in place (premultiplied -> straight) right before Composite().
    bool EnsureUnpremultiplyResources();
    void UnpremultiplyHud(int slot);
    void ReleaseUnpremultiplyResources();

struct TelemEncodeDiagInfo {
    uint32_t encode_status = 0;
    uint32_t pending_count = 0;
    bool bitstream_ready = false;
    int bitstream_slot = -1;
    uint32_t bitstream_frame_index = 0;
    uint32_t bitstream_picture_type = 0;
    bool is_first_bitstream = false;
    int released_slot = -1;
    bool slot_reused = false;
    void* mapped_input_handle = nullptr;
};

    // NVENC Encoder
    bool StartNvencSession(TelemProgressInfo& failure);
    void EndNvencSession();
    bool ProcessBitstreamQueue(HANDLE hOutputFile, bool blocking, TelemEncodeDiagInfo* pDiag = nullptr);
    bool EncodeFrame(int ring_slot, uint32_t session_frame_idx, uint32_t global_frame_idx, HANDLE hOutputFile, double& out_submit_time, double& out_bs_time, TelemEncodeDiagInfo* pDiag = nullptr);
    bool DrainNvenc(HANDLE hOutputFile);
    bool WriteNutHeaders(HANDLE hOutputFile);
    bool WriteNutFrame(HANDLE hOutputFile, uint64_t pts, NV_ENC_PIC_TYPE picType, const uint8_t* data, uint32_t size);

    // Worker thread loop
    void FrameLoopThread(std::wstring output_path, uint32_t start_frame, uint32_t frame_count, bool include_hud);

    // Memory & Profiling
    void QueryVram(uint64_t& out_budget, uint64_t& out_usage);
    uint64_t QueryRam();

    // Live Compression Analysis (Stage 8K.5)

private:
    TelemNvencConfig                m_config;
    bool                            m_configured;
    bool                            m_video_opened;
    std::vector<TelemVideoClipDesc> m_clips;
    uint32_t                        m_current_clip_idx;
    uint32_t                        m_clip_frames_decoded;
    double                          m_clip_switch_ms;
    IMFSample*                      m_pPendingSample;

    // DXGI & D3D11
    IDXGIFactory1*        m_pFactory;
    IDXGIAdapter1*        m_pAdapter;
    IDXGIAdapter3*        m_pAdapter3;
    DXGI_ADAPTER_DESC     m_adapter_desc;
    ID3D11Device*         m_pDevice;
    ID3D11DeviceContext*  m_pContext;

    // Direct2D & DirectWrite
    ID3D11Texture2D*      m_pHudTexture; // points to m_ring_hud_textures[0]
    ID3D11Texture2D*      m_pStagingHudTex;
    ID2D1Device*          m_pD2DDevice;
    ID2D1DeviceContext*   m_pD2DContext;
    int                   m_hud_rotate_180{0};
    IDWriteFactory*       m_pDWriteFactory;

    // Text Formats & Brushes
    IDWriteTextFormat*    m_fmt_time;
    IDWriteTextFormat*    m_fmt_speed_val;
    IDWriteTextFormat*    m_fmt_speed_unit;
    IDWriteTextFormat*    m_fmt_hr_val;
    IDWriteTextFormat*    m_fmt_hr_unit;
    IDWriteTextFormat*    m_fmt_label;

    ID2D1SolidColorBrush* m_brush_white;
    ID2D1SolidColorBrush* m_brush_text_muted;
    ID2D1SolidColorBrush* m_brush_cyan;
    ID2D1SolidColorBrush* m_brush_coral;
    ID2D1SolidColorBrush* m_brush_card_bg;
    ID2D1SolidColorBrush* m_brush_card_border;

    // D3D11 Video Processor
    ID3D11VideoDevice*                  m_pVideoDevice;
    ID3D11VideoContext*                 m_pVideoContext;
    ID3D11VideoProcessorEnumerator*     m_pVPEnum;
    ID3D11VideoProcessor*               m_pVP;
    // P10.54L2 explicit colour signal (m_color_explicit == false -> legacy behaviour, byte-identical to P10.54J)
    ID3D11VideoContext1*                m_pVideoContext1 = nullptr;
    bool                                m_color_explicit = false;
    TelemColorConfig                    m_color{};
    TelemColorInfo                      m_color_info{};
    // P10.54L2 shader composite: decoder frame copy -> (luma, chroma) passes into the ring output planes
    bool                                m_cc_failed = false;
    ID3D11VertexShader*                 m_pCcVS = nullptr;
    ID3D11PixelShader*                  m_pCcPSY = nullptr;
    ID3D11PixelShader*                  m_pCcPSUV = nullptr;
    ID3D11Buffer*                       m_pCcParamsHud = nullptr;
    ID3D11Buffer*                       m_pCcParamsNoHud = nullptr;
    ID3D11Texture2D*                    m_pCcVideo = nullptr;     // decode-format copy of the decoder frame
    ID3D11ShaderResourceView*           m_pCcVideoY = nullptr;
    ID3D11ShaderResourceView*           m_pCcVideoUV = nullptr;
    std::vector<ID3D11ShaderResourceView*> m_cc_hud_srvs;
    std::vector<ID3D11RenderTargetView*>   m_cc_out_rtv_y;
    std::vector<ID3D11RenderTargetView*>   m_cc_out_rtv_uv;
    bool                                m_cc_logged_source = false;

    // Ring Resources (Persistent D3D11 Textures, VP Views & D2D Targets)
    std::vector<ID3D11Texture2D*>                m_ring_nv12_textures;
    std::vector<ID3D11VideoProcessorOutputView*>  m_ring_vp_out_views;
    std::vector<ID3D11Texture2D*>                m_ring_hud_textures;
    std::vector<ID3D11Texture2D*>                m_ring_hud_resolved_textures;
    std::vector<ID2D1Bitmap1*>                   m_ring_d2d_bitmap_targets;
    std::vector<ID3D11VideoProcessorInputView*>  m_ring_vp_in_view_huds;
    std::vector<ID3D11Query*>                    m_ring_hud_queries;
    std::vector<ID3D11Query*>                    m_ring_vp_queries;
    ID3D11Texture2D*                             m_pHudSyncStagingTex;
    // P10.54J premultiplied -> straight HUD pass (export composite only; preview readback untouched)
    bool                                         m_hud_unpremultiply = true;   // TELEM_NV_HUD_UNPREMULTIPLY=0 -> legacy
    bool                                         m_unpremul_failed = false;
    ID3D11VertexShader*                          m_pUnpremulVS = nullptr;
    ID3D11PixelShader*                           m_pUnpremulPS = nullptr;
    ID3D11Texture2D*                             m_pUnpremulScratch = nullptr;
    ID3D11ShaderResourceView*                    m_pUnpremulScratchSRV = nullptr;
    std::vector<ID3D11RenderTargetView*>         m_ring_hud_rtvs;

    // Media Foundation Decoder
    IMFDXGIDeviceManager* m_pDevMgr;
    IMFAttributes*        m_pReaderAttributes;
    IMFSourceReader*      m_pSourceReader;
    bool                  m_decoder_eof;
    std::map<std::pair<ID3D11Texture2D*, UINT>, ID3D11VideoProcessorInputView*> m_view_cache;

    // NVENC
    HMODULE                       m_hNvencDll;
    NV_ENCODE_API_FUNCTION_LIST   m_nvenc;
    void*                         m_hEncoder;
    NV_ENC_PRESET_CONFIG          m_preset_cfg;
    std::vector<void*>            m_ring_registered_handles;
    TelemNvStreamConfig           m_stream_config{};
    uint32_t                      m_nut_decode_delay{0};
    bool                          m_nut_header_written{false};
    bool                          m_nut_sync_written{false};
    uint64_t                      m_nut_bytes_written{0};
    uint64_t                      m_nut_last_sync_bytes{0};
    int64_t                       m_nut_max_seen_pts{0};
    std::vector<void*>            m_all_bitstream_buffers;
    std::queue<void*>             m_free_bitstream_buffers;
    std::queue<void*>             m_in_flight_bitstream_buffers;
    struct InFlightBitstreamOwnership {
        void* bitstream;
        uint32_t input_frame;
        int ring_slot;
        void* mapped_input;
    };
    std::queue<InFlightBitstreamOwnership> m_in_flight_bitstream_ownership;
    std::vector<HANDLE>           m_ring_completion_events;
    uint32_t                      m_consumer_index{0};
    bool                          m_first_bs_seen{false};
    std::vector<int>              m_slot_in_flight;
    struct RingReleaseDiag {
        uint32_t submitted_input_frame;
        uint32_t lock_frame_idx;
        int owned_ring_slot;
        int released_slot;
        int released_slot_previous_owner;
        bool lock_frame_matches_owner;
    };
    std::vector<RingReleaseDiag>  m_ring_release_diags;
    FILE*                         m_pSlot0File{nullptr};
    int                           m_slot0_last_input{-1};
    int                           m_slot0_last_encoded{-1};
    void*                         m_slot0_mapped_handle{nullptr};
    const char*                   m_slot0_map_state{"UNMAPPED"};
    void LogSlot0State(const char* event_name);

    NVENCSTATUS ResolveEncoderProfile(GUID& outCodecGuid, GUID& outProfileGuid, GUID& outPresetGuid, NV_ENC_TUNING_INFO& outTuningInfo, NV_ENC_CONFIG& outConfig);
    // P10.56J: readable PL/EN reason when the requested encoder configuration cannot run safely
    // (missing NVENC capability, ring too small, not enough free VRAM). Reported via TelemProgressInfo.
    std::string m_encoder_requirement_error;
    bool CheckRingVram(uint32_t ring_size);
    void ReportConfigureError(const char* message);

    // Telemetry storage
    std::vector<TelemFrameState>  m_telemetry_table;

    // Production Indicators & Direct2D Resources
    FontCache                                    m_font_cache;
    IconCache                                    m_icon_cache;
    std::vector<std::unique_ptr<IndicatorBase>>  m_indicators;
    struct HudProfile {
        uint64_t calls = 0, fx_resources = 0, resources = 0, static_rebuilds = 0;
        double draw_ms = 0, fx_ms = 0;
    };
    bool m_hud_profile_enabled = false;
    std::map<std::string, HudProfile> m_hud_profile;
    // Diagnostics only (TELEM_NVIDIA_HUD_TIMING=<csv path>): per-frame CPU split of RenderHud, render-thread
    // cycles / CPU index and D3D11 GPU timestamps around the D2D work. Unset = no queries, no extra work.
    struct HudTimingRow {
        uint32_t frame = 0; uint32_t cpu0 = 0, cpu1 = 0; uint64_t cycles = 0;
        double ind_ms = 0, flush_ms = 0, enddraw_ms = 0, ctxflush_ms = 0, hud_ms = 0, gpu_ms = -1;
        double decode_ms = 0, vp_ms = 0, enc_ms = 0, frame_ms = 0;
    };
    struct GpuTsSet { ID3D11Query* disjoint = nullptr; std::vector<ID3D11Query*> ts; int row = -1; bool pending = false; };
    std::string m_hud_timing_path;
    bool m_hud_timing_per_ind = false;
    std::vector<HudTimingRow> m_hud_timing;
    std::vector<GpuTsSet> m_gpu_ts;
    std::map<std::string, std::pair<double, uint64_t>> m_gpu_ind_ms;
    std::map<std::string, std::pair<double, uint64_t>> m_cpu_ind_ms;
    void HudTimingCollect(GpuTsSet& set);
    void HudTimingWrite();
    std::map<std::string, uint32_t> m_indicator_value_fields;
    struct WidgetShadowFx {
        float opacity = 0.0f;
        float blur = 0.0f;
        std::vector<D2D1_POINT_2F> offsets;
        std::vector<float> weights;
        std::vector<ID2D1Effect*> effects;   // blurred variant: one D2D1Shadow per step
        bool has_bounds = false;
        D2D1_RECT_F bounds = {};             // widget extent (upright HUD px, integral)
        ID2D1Layer* pLayer = nullptr;      // reused; size/bounds stay fixed for this layout
        ID2D1Bitmap1* pBitmap = nullptr;     // widget rendered once per frame
    };
    std::map<std::string, WidgetShadowFx>       m_widget_fx;
    void RenderIndicatorWithFx(IndicatorBase* ind, const TelemFrameState& state);
    ID2D1SolidColorBrush*                       m_brush_shadow_fx = nullptr;
    void ReleaseWidgetFx();
    std::map<std::string, std::vector<float>>    m_chart_samples;
    struct ChartStatic { std::vector<uint8_t> rgba; uint32_t w = 0, h = 0; float x = 0, y = 0; };
    std::map<std::string, ChartStatic>           m_chart_statics;
    struct GaugeNeedleStyle { float tip_w = 0, marker_r = 0; uint32_t marker_argb = 0; };
    std::map<std::string, GaugeNeedleStyle>      m_gauge_needle_styles;   // P10.57D
    std::vector<std::pair<double, double>>       m_map_route;
    std::map<std::tuple<int, int, int>, std::vector<uint8_t>> m_preloaded_tiles;

    // Threading & Progress
    std::thread                   m_worker_thread;
    std::atomic<bool>             m_is_active;
    std::atomic<bool>             m_cancel_requested;
    std::atomic<bool>             m_is_finished;
    std::mutex                    m_progress_mutex;
    TelemProgressInfo             m_progress;
    TelemPipelineStats            m_stats;

    // Live Compression Analysis (Stage 8K.5)
    struct FrameCompressionSample {
        uint32_t frame_index;
        double   timestamp_sec;
        char     frame_type; // 'I', 'P', 'B'
        uint8_t  qp;         // 0..255
        uint32_t encoded_bytes;
    };
    std::mutex                          m_compression_mutex;
    TelemCompressionStats               m_compression_stats{};
    uint64_t                            m_qp_sum{0};
    uint64_t                            m_i_qp_sum{0};
    uint64_t                            m_p_qp_sum{0};
    uint64_t                            m_b_qp_sum{0};
    std::vector<FrameCompressionSample> m_compression_samples;


    // Live Render Preview Tap (Stage 8L.4)
    bool                                m_preview_tap_enabled{false};
    uint32_t                            m_preview_tap_width{960};
    uint32_t                            m_preview_tap_height{540};
    double                              m_preview_interval_sec{0.5};
    double                              m_preview_last_submit_time{0.0};
    ID3D11VideoProcessorEnumerator*     m_pPreviewVPEnum{nullptr};
    ID3D11VideoProcessor*               m_pPreviewVP{nullptr};
    std::vector<ID3D11VideoProcessorInputView*> m_ring_preview_in_views;
    ID3D11Texture2D*                    m_preview_output_tex[2]{nullptr, nullptr};
    ID3D11VideoProcessorOutputView*     m_preview_output_view[2]{nullptr, nullptr};
    ID3D11Texture2D*                    m_preview_staging_tex[2]{nullptr, nullptr};
    ID3D11Query*                        m_preview_query[2]{nullptr, nullptr};
    bool                                m_preview_capture_in_flight{false};
    uint32_t                            m_preview_in_flight_slot{0};
    uint32_t                            m_preview_in_flight_frame{0};
    double                              m_preview_in_flight_pts{0.0};
    uint32_t                            m_preview_next_slot{0};
    std::mutex                          m_preview_mutex;
    std::vector<uint8_t>                m_preview_ram_buffer;
    bool                                m_preview_has_new_frame{false};
    uint32_t                            m_preview_ready_frame_idx{0};
    double                              m_preview_ready_pts{0.0};

    // Only true while the bounded opt-in lifecycle sink can accept records.
    bool                                m_lifecycle_collecting{false};
    HRESULT                             m_last_vp_blt_hr{S_OK};
    HRESULT                             m_last_end_draw_hr{S_OK};
    HRESULT                             m_last_d2d_flush_hr{S_OK};
    uint64_t                            m_last_d2d_tag1{0};
    uint64_t                            m_last_d2d_tag2{0};
};

#endif // D3D11_NVENC_PIPELINE_H
