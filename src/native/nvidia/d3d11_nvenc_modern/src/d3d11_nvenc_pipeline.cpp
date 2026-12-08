#include "indicators/hud_profile_counters.h"
#include "d3d11_nvenc_pipeline.h"
#include "sc_h_nvenc_env.h"
#include <iostream>
#include <iomanip>
#include <algorithm>
#include <d3dcompiler.h>

// Static GUID definitions
static const GUID GUID_IID_ID3D11Multithread = { 0x9B7E4E00, 0x342C, 0x4106, { 0xA1, 0x9F, 0x4F, 0x27, 0x04, 0xF6, 0x89, 0xF0 } };
static const GUID GUID_IID_IMFDXGIBuffer     = { 0xE7174CFA, 0x1C9E, 0x48B1, { 0x88, 0x66, 0x62, 0x62, 0x26, 0xBF, 0xC2, 0x58 } };
static const GUID GUID_IID_IDXGIAdapter3     = { 0x645967A4, 0x1392, 0x4310, { 0xA7, 0x98, 0x80, 0x53, 0xCE, 0x3E, 0x93, 0xFD } };
static const GUID GUID_MF_SOURCE_READER_D3D_MANAGER = { 0xEC822DA2, 0xE1E9, 0x4B29, { 0xA0, 0xD8, 0x56, 0x3C, 0x71, 0x9F, 0x52, 0x69 } };
static const GUID GUID_MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS = { 0xA634A91C, 0x822B, 0x41B9, { 0xA4, 0x94, 0x4D, 0xE4, 0x64, 0x36, 0x12, 0xB0 } };
static const GUID GUID_MF_SOURCE_READER_ENABLE_ADVANCED_VIDEO_PROCESSING = { 0x0F81DA2C, 0xB537, 0x4672, { 0xA8, 0xB2, 0xA6, 0x81, 0xB1, 0x73, 0x07, 0xA3 } };
static const GUID GUID_MF_MT_VIDEO_ROTATION = { 0xC380465D, 0x2271, 0x428C, { 0x9B, 0x83, 0xEC, 0xEA, 0x3B, 0x4A, 0x85, 0xC1 } };
static const GUID GUID_MFVideoFormat_P010    = { 0x30313050, 0x0000, 0x0010, { 0x80, 0x00, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71 } };
static const GUID GUID_MFVideoFormat_NV12_L2 = { 0x3231564E, 0x0000, 0x0010, { 0x80, 0x00, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71 } };
static_assert(sizeof(ScHColorConfig) == 32, "ScHColorConfig ABI is 32 bytes");
static_assert(sizeof(ScHColorInfo) == 96, "ScHColorInfo ABI is 96 bytes");


// Diagnostics are bounded, opt-in and never rotate or overwrite preserved files.
// One process owns the sink at a time, so a slow concurrent export simply runs
// without diagnostics. Failures here must never fail the export.
class LifecycleSink {
    HANDLE mutex_ = nullptr;
    HANDLE file_ = INVALID_HANDLE_VALUE;
    uint64_t remaining_ = 0;
    bool locked_ = false;
public:
    LifecycleSink() noexcept {
        try { open(); } catch (...) { close(); }
    }
    ~LifecycleSink() { close(); }
    bool active() const { return file_ != INVALID_HANDLE_VALUE; }
    void write(const FrameLifecycleLog& entry) noexcept {
        if (!active()) return;
        char lineBuf[1024];
        int length = snprintf(lineBuf, sizeof(lineBuf),
            "{\"frame_index\":%u,\"qpc_timestamp\":%llu,\"ring_slot\":%d,\"wrap_count\":%d,"
            "\"slot_owner_before\":%d,\"slot_owner_after\":%d,\"slot_in_flight\":%d,"
            "\"submitted_input_frame\":%u,\"submitted_slot\":%d,\"ownership_queue_depth\":%zu,"
            "\"hud_texture_ptr\":\"0x%p\",\"d2d_target_ptr\":\"0x%p\",\"vp_hud_input_view_ptr\":\"0x%p\","
            "\"hud_query_status_before_reuse\":\"0x%08X\",\"vp_query_status_before_reuse\":\"0x%08X\","
            "\"begin_draw_status\":%d,\"end_draw_hresult\":\"0x%08X\",\"d2d_flush_hresult\":\"0x%08X\","
            "\"d2d_tag1\":%llu,\"d2d_tag2\":%llu,\"composite_result\":%s,\"vp_blt_hresult\":\"0x%08X\","
            "\"encoded_frame\":%d,\"released_input_frame\":%d,\"released_slot\":%d,"
            "\"active_indicators\":%u,\"device_removed_reason\":\"0x%08X\"}\n",
            entry.frame_index, (unsigned long long)entry.qpc_timestamp, entry.ring_slot, entry.wrap_count,
            entry.slot_owner_before, entry.slot_owner_after, entry.slot_in_flight,
            entry.submitted_input_frame, entry.submitted_slot, entry.ownership_queue_depth,
            entry.hud_texture_ptr, entry.d2d_target_ptr, entry.vp_hud_input_view_ptr,
            (unsigned int)entry.hud_query_status_before_reuse, (unsigned int)entry.vp_query_status_before_reuse,
            entry.begin_draw_status, (unsigned int)entry.end_draw_hresult, (unsigned int)entry.d2d_flush_hresult,
            (unsigned long long)entry.d2d_tag1, (unsigned long long)entry.d2d_tag2,
            entry.composite_result ? "true" : "false", (unsigned int)entry.vp_blt_hresult,
            entry.encoded_frame, entry.released_input_frame, entry.released_slot,
            entry.active_indicators, (unsigned int)entry.device_removed_reason
        );

        if (length <= 0 || static_cast<size_t>(length) >= sizeof(lineBuf) ||
            static_cast<uint64_t>(length) > remaining_) { stop(); return; }
        DWORD written = 0;
        if (!WriteFile(file_, lineBuf, static_cast<DWORD>(length), &written, nullptr) || written != static_cast<DWORD>(length)) { stop(); return; }
        remaining_ -= written;
    }
private:
    void stop() noexcept {
        if (file_ != INVALID_HANDLE_VALUE) { CloseHandle(file_); file_ = INVALID_HANDLE_VALUE; }
    }
    void close() noexcept {
        stop();
        if (locked_) { ReleaseMutex(mutex_); locked_ = false; }
        if (mutex_) { CloseHandle(mutex_); mutex_ = nullptr; }
    }
    void open() {
        auto flag = sc_h_nvenc_env("SC_H_NVIDIA_LIFECYCLE_LOG", "TELEM_NVIDIA_LIFECYCLE_LOG");
        if (!flag || flag->size() != 1 || (*flag)[0] != '1') return;
        mutex_ = CreateMutexA(nullptr, FALSE, "Local\\SportCamHUD_NvidiaLifecycleLog");
        if (!mutex_) return;
        DWORD wait = WaitForSingleObject(mutex_, 0);
        if (wait != WAIT_OBJECT_0 && wait != WAIT_ABANDONED) return;
        locked_ = true;
        std::string dir;
        if (auto dir_env = sc_h_nvenc_env("SC_H_NVIDIA_LIFECYCLE_DIR", "TELEM_NVIDIA_LIFECYCLE_DIR"); dir_env && !dir_env->empty()) {
            dir = *dir_env;
        } else {
            char value[32768]{};
            DWORD n = GetEnvironmentVariableA("LOCALAPPDATA", value, sizeof(value));
            if (!n || n >= sizeof(value)) return;
            dir.assign(value, n);
            dir += "\\SportCamHUD";
            CreateDirectoryA(dir.c_str(), nullptr);
            dir += "\\nvidia_lifecycle";
        }
        if (!CreateDirectoryA(dir.c_str(), nullptr) && GetLastError() != ERROR_ALREADY_EXISTS) return;
        const uint64_t hard_limit = 256ull * 1024 * 1024;
        uint64_t limit = hard_limit;
        if (auto max_env = sc_h_nvenc_env("SC_H_NVIDIA_LIFECYCLE_MAX_BYTES", "TELEM_NVIDIA_LIFECYCLE_MAX_BYTES"); max_env && !max_env->empty()) {
            char* end = nullptr;
            unsigned long long parsed = strtoull(max_env->c_str(), &end, 10);
            if (end != max_env->c_str() && *end == '\0' && parsed > 0) limit = std::min<uint64_t>(hard_limit, parsed);
        }
        uint64_t used = 0;
        unsigned count = 0;
        WIN32_FIND_DATAA info{};
        HANDLE find = FindFirstFileA((dir + "\\*_lifecycle.jsonl").c_str(), &info);
        if (find != INVALID_HANDLE_VALUE) {
            do {
                if (!(info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) {
                    ++count;
                    uint64_t size = (static_cast<uint64_t>(info.nFileSizeHigh) << 32) | info.nFileSizeLow;
                    used = (size > UINT64_MAX - used) ? UINT64_MAX : used + size;
                }
            } while (FindNextFileA(find, &info));
            FindClose(find);
        } else if (GetLastError() != ERROR_FILE_NOT_FOUND) return;
        if (count >= 32 || used >= limit) return;
        remaining_ = std::min<uint64_t>(limit - used, 32ull * 1024 * 1024);
        for (unsigned i = 1; i <= 1000000; ++i) {
            std::string path = dir + "\\run" + std::to_string(i) + "_lifecycle.jsonl";
            file_ = CreateFileA(path.c_str(), GENERIC_WRITE, FILE_SHARE_READ, nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
            if (file_ != INVALID_HANDLE_VALUE) {
                printf("[LIFECYCLE] opt-in file=%s max_bytes=%llu\n", path.c_str(), (unsigned long long)remaining_);
                fflush(stdout);
                return;
            }
            if (GetLastError() != ERROR_FILE_EXISTS && GetLastError() != ERROR_ALREADY_EXISTS) return;
        }
    }
};

static bool IsStage8L4C2MfLogEnabled() {
    auto value = sc_h_nvenc_env("SC_H_STAGE8L4C2_MF_LOG", "TELEM_STAGE8L4C2_MF_LOG");
    return value && !value->empty() && (*value)[0] == '1';
}

static void LogMfMediaType(FILE* file, const char* label, IMFMediaType* type) {
    if (!file || !type) return;
    GUID subtype{};
    UINT32 width = 0, height = 0, fps_num = 0, fps_den = 0;
    HRESULT subtype_hr = type->GetGUID(MF_MT_SUBTYPE, &subtype);
    HRESULT size_hr = MFGetAttributeSize(type, MF_MT_FRAME_SIZE, &width, &height);
    HRESULT fps_hr = MFGetAttributeRatio(type, MF_MT_FRAME_RATE, &fps_num, &fps_den);
    fprintf(file,
            "%s subtype_hr=0x%08X subtype={%08X-%04X-%04X-%02X%02X-%02X%02X%02X%02X%02X%02X} "
            "frame_size_hr=0x%08X width=%u height=%u frame_rate_hr=0x%08X fps=%u/%u\n",
            label, (unsigned int)subtype_hr,
            (unsigned int)subtype.Data1, (unsigned int)subtype.Data2, (unsigned int)subtype.Data3,
            (unsigned int)subtype.Data4[0], (unsigned int)subtype.Data4[1],
            (unsigned int)subtype.Data4[2], (unsigned int)subtype.Data4[3],
            (unsigned int)subtype.Data4[4], (unsigned int)subtype.Data4[5],
            (unsigned int)subtype.Data4[6], (unsigned int)subtype.Data4[7],
            (unsigned int)size_hr, width, height, (unsigned int)fps_hr, fps_num, fps_den);
}

// Direct2D factory creation typedef
typedef HRESULT (WINAPI *PFN_D2D1CreateDevice)(IDXGIDevice*, const D2D1_CREATION_PROPERTIES*, ID2D1Device**);
typedef HRESULT (WINAPI *PFN_DWriteCreateFactory)(DWRITE_FACTORY_TYPE, REFIID, IUnknown**);
#include <smmintrin.h>

static void FastCopyFromGpuStaging(uint8_t* dst, const uint8_t* src, size_t rowBytes, size_t rowPitch, uint32_t height) {
    bool aligned = (((uintptr_t)src % 16) == 0) && ((rowPitch % 16) == 0);
    for (uint32_t r = 0; r < height; ++r) {
        const uint8_t* rowSrc = src + r * rowPitch;
        uint8_t* rowDst = dst + r * rowBytes;
        if (aligned) {
            size_t nBlocks = rowBytes / 16;
            size_t remainder = rowBytes % 16;
            const __m128i* pSrcVec = (const __m128i*)rowSrc;
            __m128i* pDstVec = (__m128i*)rowDst;
            for (size_t b = 0; b < nBlocks; ++b) {
                __m128i val = _mm_stream_load_si128(const_cast<__m128i*>(pSrcVec + b));
                _mm_storeu_si128(pDstVec + b, val);
            }
            if (remainder > 0) {
                memcpy(rowDst + nBlocks * 16, rowSrc + nBlocks * 16, remainder);
            }
        } else {
            memcpy(rowDst, rowSrc, rowBytes);
        }
    }
}

static double GetQpcTimeSec() {
    static LARGE_INTEGER freq = {};
    if (freq.QuadPart == 0) QueryPerformanceFrequency(&freq);
    LARGE_INTEGER counter;
    QueryPerformanceCounter(&counter);
    return (double)counter.QuadPart / (double)freq.QuadPart;
}

static double CalcPercentile(std::vector<double>& v, double p) {
    if (v.empty()) return 0.0;
    std::sort(v.begin(), v.end());
    double k = (v.size() - 1) * (p / 100.0);
    size_t f = (size_t)std::floor(k);
    size_t c = (size_t)std::ceil(k);
    if (f == c) return v[f];
    return v[f] * (c - k) + v[c] * (k - f);
}

D3D11NvencPipeline::D3D11NvencPipeline()
    : m_configured(false), m_video_opened(false)
    , m_current_clip_idx(0), m_clip_frames_decoded(0), m_clip_switch_ms(0.0)
    , m_pPendingSample(nullptr)
    , m_pFactory(nullptr), m_pAdapter(nullptr), m_pAdapter3(nullptr)
    , m_pDevice(nullptr), m_pContext(nullptr)
    , m_pHudTexture(nullptr), m_pStagingHudTex(nullptr), m_pD2DDevice(nullptr), m_pD2DContext(nullptr)
    , m_pDWriteFactory(nullptr)
    , m_fmt_time(nullptr), m_fmt_speed_val(nullptr), m_fmt_speed_unit(nullptr)
    , m_fmt_hr_val(nullptr), m_fmt_hr_unit(nullptr), m_fmt_label(nullptr)
    , m_brush_white(nullptr), m_brush_text_muted(nullptr), m_brush_cyan(nullptr)
    , m_brush_coral(nullptr), m_brush_card_bg(nullptr), m_brush_card_border(nullptr)
    , m_pVideoDevice(nullptr), m_pVideoContext(nullptr)
    , m_pVPEnum(nullptr), m_pVP(nullptr)
    , m_pHudSyncStagingTex(nullptr)
    , m_pDevMgr(nullptr), m_pReaderAttributes(nullptr), m_pSourceReader(nullptr)
    , m_decoder_eof(false)
    , m_hNvencDll(nullptr), m_hEncoder(nullptr)
    , m_is_active(false), m_cancel_requested(false), m_is_finished(false)
{
    memset(&m_config, 0, sizeof(m_config));
    memset(&m_adapter_desc, 0, sizeof(m_adapter_desc));
    memset(&m_nvenc, 0, sizeof(m_nvenc));
    memset(&m_preset_cfg, 0, sizeof(m_preset_cfg));
    memset(&m_progress, 0, sizeof(m_progress));
    memset(&m_stats, 0, sizeof(m_stats));
    memset(&m_stream_config, 0, sizeof(m_stream_config));
    m_stream_config.struct_size = sizeof(m_stream_config);
    m_stream_config.mode = SC_H_NV_STREAM_RAW;
    m_stream_config.write_header = 1;
    m_stream_config.pts_offset = 0;


    m_preview_tap_enabled = false;
    m_preview_tap_width = 960;
    m_preview_tap_height = 540;
    m_preview_interval_sec = 0.125;
    m_preview_last_submit_time = 0.0;
    m_pPreviewVPEnum = nullptr;
    m_pPreviewVP = nullptr;
    for (int i = 0; i < 2; ++i) {
        m_preview_output_tex[i] = nullptr;
        m_preview_output_view[i] = nullptr;
        m_preview_staging_tex[i] = nullptr;
        m_preview_query[i] = nullptr;
    }
    m_preview_capture_in_flight = false;
    m_preview_in_flight_slot = 0;
    m_preview_in_flight_frame = 0;
    m_preview_in_flight_pts = 0.0;
    m_preview_next_slot = 0;
    m_preview_has_new_frame = false;
    m_preview_ready_frame_idx = 0;
    m_preview_ready_pts = 0.0;

    CoInitializeEx(NULL, COINIT_MULTITHREADED);
    MFStartup(MF_VERSION, MFSTARTUP_NOSOCKET);
}

D3D11NvencPipeline::~D3D11NvencPipeline() {
    for (const auto& item : m_hud_profile) {
        const auto& p = item.second;
        printf("[HUD_PROFILE_CPU] key=%s calls=%llu draw_ms=%.6f fx_ms=%.6f fx_resources=%llu resources=%llu static_rebuilds=%llu\n",
               item.first.c_str(), (unsigned long long)p.calls, p.draw_ms, p.fx_ms,
               (unsigned long long)p.fx_resources, (unsigned long long)p.resources, (unsigned long long)p.static_rebuilds);
    }
    fflush(stdout);
    Destroy();
    MFShutdown();
    CoUninitialize();
}

static uint32_t Av1Preset(const ScHNvencConfig& config) {
    if (config.preset_p1_to_p7 != 0) return config.preset_p1_to_p7;
    switch (config.encoder_config.quality_mode) {
        case SC_H_QUALITY_FAST: return 1;
        case SC_H_QUALITY_QUALITY: return 5;
        case SC_H_QUALITY_MAX: return 7;
        default: return 0;
    }
}

// P10.56J: HEVC P7 runs NV_ENC_TUNING_INFO_ULTRA_HIGH_QUALITY with temporal filter level 4 and
// B-frames. Without lookahead that combination aborts the D3D11 driver (nvwgf2umx.dll 0xC0000409,
// RTX 5070 Ti, driver 610.88), so P7 always keeps lookahead. With lookahead L and B reordered
// frames NVENC holds up to L + B + 1 submitted pictures before the first bitstream is ready; the
// slot-reuse guard in FrameLoopThread waits on the oldest bitstream, so the ring must hold all of
// them plus the same pipelining reserve the AV1 lookahead sizing uses (ring - 4).
static constexpr uint32_t kHevcUhqDefaultBFrames = 5;     // frameIntervalP 6 (temporal filter needs >= 5)
static constexpr uint32_t kHevcUhqMinBFrames = 4;         // NVENC: temporal filter only with frameIntervalP >= 5
static constexpr uint32_t kHevcUhqDefaultLookahead = 25;
static constexpr uint32_t kNvencRingReserve = 4;
static constexpr uint32_t kNvencRingAlign = 8;
static constexpr uint32_t kNvencMaxInFlightLookahead = 32; // EncodeFrame() bitstream bound with lookahead/B-frames

static uint32_t HevcPreset(const ScHNvencConfig& config) {
    if (config.preset_p1_to_p7 != 0) return config.preset_p1_to_p7;
    switch (config.encoder_config.quality_mode) {
        case SC_H_QUALITY_FAST: return 1;
        case SC_H_QUALITY_MAX: return 7;
        default: return 3;
    }
}

static bool IsHevcUhq(const ScHNvencConfig& config) {
    return config.encoder_config.codec != SC_H_CODEC_AV1 && HevcPreset(config) >= 7;
}

struct HevcUhqPlan {
    uint32_t b_frames;
    uint32_t lookahead;
    uint32_t ring;
};

static HevcUhqPlan PlanHevcUhq(const ScHEncoderConfig& enc) {
    HevcUhqPlan plan{};
    plan.b_frames = enc.b_frames ? enc.b_frames : kHevcUhqDefaultBFrames;
    // Every picture NVENC may still hold (lookahead + reorder + current) must fit under the
    // in-flight bitstream bound, otherwise a blocking lock would wait on a picture not yet produced.
    const uint32_t maxLookahead = kNvencMaxInFlightLookahead > plan.b_frames + 2
        ? kNvencMaxInFlightLookahead - plan.b_frames - 2 : 0;
    plan.lookahead = std::min(enc.lookahead_depth ? enc.lookahead_depth : kHevcUhqDefaultLookahead, maxLookahead);
    const uint32_t need = plan.lookahead + plan.b_frames + kNvencRingReserve;
    plan.ring = (need + kNvencRingAlign - 1) / kNvencRingAlign * kNvencRingAlign;
    return plan;
}

void D3D11NvencPipeline::ReportConfigureError(const char* message) {
    m_encoder_requirement_error = message ? message : "";
    std::lock_guard<std::mutex> lock(m_progress_mutex);
    m_progress = {};
    m_progress.error_code = -1;
    strncpy_s(m_progress.error_message, sizeof(m_progress.error_message), m_encoder_requirement_error.c_str(), _TRUNCATE);
    printf("[NVENC CONFIG ERROR] %s\n", m_progress.error_message);
    fflush(stdout);
}

bool D3D11NvencPipeline::CheckRingVram(uint32_t ring_size) {
    // Persistent per-slot textures from CreateRingResources(): P010/NV12 composite + BGRA8 HUD.
    const uint64_t pixels = (uint64_t)m_config.width * m_config.height;
    const uint64_t compositeBytes = (m_config.bit_depth == 10) ? pixels * 3 : pixels * 3 / 2; // P010 : NV12
    const uint64_t slotBytes = compositeBytes + pixels * 4;
    // UHQ references, lookahead/temporal-filter work surfaces, bitstream pool, decoder and preview.
    const uint64_t encoderReserve = 768ull << 20;
    const uint64_t need = slotBytes * ring_size + encoderReserve;
    uint64_t budget = 0, usage = 0;
    QueryVram(budget, usage);
    const uint64_t freeBytes = budget > usage ? budget - usage : 0;
    printf("[NVENC RING] hevc_p7 ring=%u slot_mb=%.1f need_mb=%llu budget_mb=%llu usage_mb=%llu free_mb=%llu\n",
           ring_size, slotBytes / 1048576.0, (unsigned long long)(need >> 20), (unsigned long long)(budget >> 20),
           (unsigned long long)(usage >> 20), (unsigned long long)(freeBytes >> 20));
    fflush(stdout);
    if (budget == 0) return true; // DXGI 1.4 budget unavailable: allocation failures still stop Configure.
    if (freeBytes >= need) return true;
    char msg[256];
    snprintf(msg, sizeof(msg),
             u8"HEVC P7 UHQ: za mało wolnej VRAM (potrzeba %llu MB, wolne %llu MB), zamknij inne aplikacje GPU lub wybierz P6 / "
             "not enough free VRAM (need %llu MB, free %llu MB), close other GPU apps or use P6",
             (unsigned long long)(need >> 20), (unsigned long long)(freeBytes >> 20),
             (unsigned long long)(need >> 20), (unsigned long long)(freeBytes >> 20));
    ReportConfigureError(msg);
    return false;
}

bool D3D11NvencPipeline::Configure(const ScHNvencConfig& config) {
    if (m_is_active) return false;
    m_config = config;
    auto profile = sc_h_nvenc_env("SC_H_NVIDIA_HUD_PROFILE", "TELEM_NVIDIA_HUD_PROFILE");
    m_hud_profile_enabled = profile && !profile->empty() && (*profile)[0] == '1';
    {
        m_hud_timing_path.clear();
        if (auto timing = sc_h_nvenc_env("SC_H_NVIDIA_HUD_TIMING", "TELEM_NVIDIA_HUD_TIMING"); timing && !timing->empty())
            m_hud_timing_path = *timing;
        auto per = sc_h_nvenc_env("SC_H_NVIDIA_HUD_TIMING_PER_IND", "TELEM_NVIDIA_HUD_TIMING_PER_IND");
        m_hud_timing_per_ind = per && !per->empty() && (*per)[0] == '1';
    }

    // Synchronize bit depth from encoder_config if specified
    if (m_config.encoder_config.bit_depth != 0) {
        m_config.bit_depth = m_config.encoder_config.bit_depth;
    }
    if (m_config.bit_depth == 0) m_config.bit_depth = 10;
    if (!ValidateColorSetup()) return false;

    // Compression analysis setup (Stage 8K.5)
    {
        std::lock_guard<std::mutex> lock(m_compression_mutex);
        m_compression_stats = {};
        m_compression_stats.is_active = (m_config.encoder_config.enable_compression_analysis != 0 ||
                                         m_config.encoder_config.compression_csv_path[0] != L'\0') ? 1 : 0;
        m_compression_stats.is_av1 = (m_config.encoder_config.codec == 1) ? 1 : 0;
        m_qp_sum = 0;
        m_i_qp_sum = 0;
        m_p_qp_sum = 0;
        m_b_qp_sum = 0;
        m_compression_samples.clear();
        m_compression_samples.reserve(1000);
    }



    // Ring size for persistent D3D11 textures
    // On Pascal / 2GB GPUs (e.g. Quadro P400), ring_size=8 fits comfortably within 2GB VRAM.
    // Modern RTX GPUs can use larger ring sizes (e.g. 64) for lookahead and B-frames.
    uint32_t min_ring = 8;
    if (m_config.encoder_config.codec == SC_H_CODEC_AV1) {
        const uint32_t preset = Av1Preset(m_config);
        if (preset == 5) min_ring = 32;
        if (preset == 6 || preset == 7) min_ring = 40;
    } else if (IsHevcUhq(m_config)) {
        // P10.56J: HEVC P7 keeps UHQ + temporal filter + lookahead; P1-P6 keep the 8-slot ring.
        min_ring = PlanHevcUhq(m_config.encoder_config).ring;
    }
    m_config.ring_size = std::max(m_config.ring_size, min_ring);
    m_encoder_requirement_error.clear();

    if (m_config.fps_den == 0) m_config.fps_den = 1001;
    if (m_config.fps_num == 0) m_config.fps_num = 30000;
    if (m_config.width == 0) m_config.width = 3840;
    if (m_config.height == 0) m_config.height = 2160;

    if (!SelectAdapter()) return false;
    if (!CreateDevice()) return false;
    if (!CreateHudResources()) return false;
    if (!CreateDWrite()) return false;
    if (!CreateBrushes()) return false;
    if (!CreateVideoProcessor()) return false;
    if (IsHevcUhq(m_config) && !CheckRingVram(m_config.ring_size)) return false;
    if (!CreateRingResources()) {
        if (IsHevcUhq(m_config)) {
            char msg[256];
            snprintf(msg, sizeof(msg),
                     u8"HEVC P7 UHQ: nie udało się przydzielić bufora %u klatek w VRAM, wybierz P6 / "
                     "could not allocate the %u-frame VRAM ring, use P6",
                     m_config.ring_size, m_config.ring_size);
            ReportConfigureError(msg);
        }
        return false;
    }

    m_configured = true;
    return true;
}

bool D3D11NvencPipeline::SelectAdapter() {
    SafeRelease(m_pFactory);
    SafeRelease(m_pAdapter);
    SafeRelease(m_pAdapter3);

    HRESULT hr = CreateDXGIFactory1(__uuidof(IDXGIFactory1), (void**)&m_pFactory);
    if (FAILED(hr)) return false;

    UINT idx = 0;
    IDXGIAdapter1* pAdapter = nullptr;
    while (m_pFactory->EnumAdapters1(idx, &pAdapter) != DXGI_ERROR_NOT_FOUND) {
        DXGI_ADAPTER_DESC desc;
        pAdapter->GetDesc(&desc);
        if (desc.VendorId == 0x10DE) { // NVIDIA
            m_pAdapter = pAdapter;
            m_adapter_desc = desc;
            break;
        }
        pAdapter->Release();
        idx++;
    }

    if (!m_pAdapter) return false;

    m_pAdapter->QueryInterface(__uuidof(IDXGIAdapter3), (void**)&m_pAdapter3);
    return true;
}

bool D3D11NvencPipeline::CreateDevice() {
    SafeRelease(m_pContext);
    SafeRelease(m_pDevice);

    // Keep the device flags used by the validated P010 Source Reader path.
    // Stage 8L.4C.2 proved that host access to the MF/GPU decoder, rather than
    // an encoder profile or additional D3D11 creation flag, is the gate here.
    UINT flags = D3D11_CREATE_DEVICE_BGRA_SUPPORT;
    if (m_config.enable_debug_layer) {
        flags |= D3D11_CREATE_DEVICE_DEBUG;
    }

    D3D_FEATURE_LEVEL levels[] = { D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0 };
    D3D_FEATURE_LEVEL flOut;

    HRESULT hr = D3D11CreateDevice(
        m_pAdapter,
        D3D_DRIVER_TYPE_UNKNOWN,
        NULL,
        flags,
        levels,
        2,
        D3D11_SDK_VERSION,
        &m_pDevice,
        &flOut,
        &m_pContext
    );

    if (FAILED(hr) && (flags & D3D11_CREATE_DEVICE_DEBUG)) {
        // Fallback without debug layer
        flags &= ~D3D11_CREATE_DEVICE_DEBUG;
        hr = D3D11CreateDevice(m_pAdapter, D3D_DRIVER_TYPE_UNKNOWN, NULL, flags, levels, 2, D3D11_SDK_VERSION, &m_pDevice, &flOut, &m_pContext);
    }

    if (FAILED(hr)) return false;

    if (IsStage8L4C2MfLogEnabled()) {
        CreateDirectoryA("scratch", NULL);
        CreateDirectoryA("scratch/stage8l4c2_logs", NULL);
        FILE* file = fopen("scratch/stage8l4c2_logs/mf_media_types.txt", "w");
        if (file) {
            fprintf(file, "stage=NVIDIA_8L4C2\n");
            fprintf(file, "d3d11_create_flags=0x%08X BGRA_SUPPORT=1 VIDEO_SUPPORT=0 create_hr=0x%08X\n",
                    flags, (unsigned int)hr);
            fclose(file);
        }
    }

    // Enable multithread protection
    ID3D10Multithread* pMultithread = nullptr;
    if (SUCCEEDED(m_pDevice->QueryInterface(__uuidof(ID3D10Multithread), (void**)&pMultithread))) {
        pMultithread->SetMultithreadProtected(TRUE);
        pMultithread->Release();
    }

    return true;
}

bool D3D11NvencPipeline::CreateHudResources() {
    SafeRelease(m_pD2DContext);
    SafeRelease(m_pD2DDevice);

    IDXGIDevice* pDxgiDevice = nullptr;
    HRESULT hr = m_pDevice->QueryInterface(__uuidof(IDXGIDevice), (void**)&pDxgiDevice);
    if (FAILED(hr)) return false;

    HMODULE hD2D = LoadLibraryW(L"d2d1.dll");
    if (!hD2D) { pDxgiDevice->Release(); return false; }
    PFN_D2D1CreateDevice pfnCreateDevice = (PFN_D2D1CreateDevice)GetProcAddress(hD2D, "D2D1CreateDevice");
    if (!pfnCreateDevice) { pDxgiDevice->Release(); return false; }

    hr = pfnCreateDevice(pDxgiDevice, NULL, &m_pD2DDevice);
    pDxgiDevice->Release();
    if (FAILED(hr)) return false;

    hr = m_pD2DDevice->CreateDeviceContext(D2D1_DEVICE_CONTEXT_OPTIONS_NONE, &m_pD2DContext);
    if (FAILED(hr)) return false;

    m_pD2DContext->SetAntialiasMode(D2D1_ANTIALIAS_MODE_PER_PRIMITIVE);
    m_pD2DContext->SetTextAntialiasMode(D2D1_TEXT_ANTIALIAS_MODE_GRAYSCALE);

    return true;
}

bool D3D11NvencPipeline::CreateDWrite() {
    SafeRelease(m_fmt_time);
    SafeRelease(m_fmt_speed_val);
    SafeRelease(m_fmt_speed_unit);
    SafeRelease(m_fmt_hr_val);
    SafeRelease(m_fmt_hr_unit);
    SafeRelease(m_fmt_label);
    SafeRelease(m_pDWriteFactory);

    HMODULE hDWrite = LoadLibraryW(L"dwrite.dll");
    if (!hDWrite) return false;
    PFN_DWriteCreateFactory pfnCreateFactory = (PFN_DWriteCreateFactory)GetProcAddress(hDWrite, "DWriteCreateFactory");
    if (!pfnCreateFactory) return false;

    HRESULT hr = pfnCreateFactory(DWRITE_FACTORY_TYPE_SHARED, __uuidof(IDWriteFactory), (IUnknown**)&m_pDWriteFactory);
    if (FAILED(hr)) return false;

    m_pDWriteFactory->CreateTextFormat(L"Segoe UI", NULL, DWRITE_FONT_WEIGHT_BOLD, DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, 68.0f, L"en-us", &m_fmt_time);
    m_pDWriteFactory->CreateTextFormat(L"Segoe UI", NULL, DWRITE_FONT_WEIGHT_BOLD, DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, 112.0f, L"en-us", &m_fmt_speed_val);
    m_pDWriteFactory->CreateTextFormat(L"Segoe UI", NULL, DWRITE_FONT_WEIGHT_SEMI_BOLD, DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, 36.0f, L"en-us", &m_fmt_speed_unit);
    m_pDWriteFactory->CreateTextFormat(L"Segoe UI", NULL, DWRITE_FONT_WEIGHT_BOLD, DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, 112.0f, L"en-us", &m_fmt_hr_val);
    m_pDWriteFactory->CreateTextFormat(L"Segoe UI", NULL, DWRITE_FONT_WEIGHT_SEMI_BOLD, DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, 36.0f, L"en-us", &m_fmt_hr_unit);
    m_pDWriteFactory->CreateTextFormat(L"Segoe UI", NULL, DWRITE_FONT_WEIGHT_SEMI_BOLD, DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, 26.0f, L"en-us", &m_fmt_label);
    m_font_cache.Init(m_pDWriteFactory);
    m_icon_cache.Init();

    return true;
}

bool D3D11NvencPipeline::CreateBrushes() {
    SafeRelease(m_brush_white);
    SafeRelease(m_brush_text_muted);
    SafeRelease(m_brush_cyan);
    SafeRelease(m_brush_coral);
    SafeRelease(m_brush_card_bg);
    SafeRelease(m_brush_card_border);
    SafeRelease(m_brush_shadow_fx);

    if (!m_pD2DContext) return false;

    m_pD2DContext->CreateSolidColorBrush(D2D1::ColorF(1.0f, 1.0f, 1.0f, 1.0f), &m_brush_white);
    m_pD2DContext->CreateSolidColorBrush(D2D1::ColorF(0.75f, 0.82f, 0.90f, 0.90f), &m_brush_text_muted);
    m_pD2DContext->CreateSolidColorBrush(D2D1::ColorF(0.0f, 0.88f, 1.0f, 1.0f), &m_brush_cyan);
    m_pD2DContext->CreateSolidColorBrush(D2D1::ColorF(1.0f, 0.32f, 0.32f, 1.0f), &m_brush_coral);
    m_pD2DContext->CreateSolidColorBrush(D2D1::ColorF(0.04f, 0.06f, 0.10f, 0.68f), &m_brush_card_bg);
    m_pD2DContext->CreateSolidColorBrush(D2D1::ColorF(0.25f, 0.35f, 0.50f, 0.60f), &m_brush_card_border);

    return true;
}

bool D3D11NvencPipeline::CreateVideoProcessor() {
    SafeRelease(m_pVP);
    SafeRelease(m_pVPEnum);
    SafeRelease(m_pVideoContext1);
    SafeRelease(m_pVideoContext);
    SafeRelease(m_pVideoDevice);

    HRESULT hr = m_pDevice->QueryInterface(__uuidof(ID3D11VideoDevice), (void**)&m_pVideoDevice);
    if (FAILED(hr)) return false;

    hr = m_pContext->QueryInterface(__uuidof(ID3D11VideoContext), (void**)&m_pVideoContext);
    if (FAILED(hr)) return false;
    // P10.54L2: DXGI colour spaces need ID3D11VideoContext1 (Windows 10+); only required for the explicit path.
    if (FAILED(m_pContext->QueryInterface(__uuidof(ID3D11VideoContext1), (void**)&m_pVideoContext1))) m_pVideoContext1 = nullptr;

    D3D11_VIDEO_PROCESSOR_CONTENT_DESC vpDesc{};
    vpDesc.InputFrameFormat = D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
    vpDesc.InputFrameRate.Numerator = m_config.fps_num;
    vpDesc.InputFrameRate.Denominator = m_config.fps_den;
    vpDesc.InputWidth = m_config.width;
    vpDesc.InputHeight = m_config.height;
    vpDesc.OutputFrameRate.Numerator = m_config.fps_num;
    vpDesc.OutputFrameRate.Denominator = m_config.fps_den;
    vpDesc.OutputWidth = m_config.width;
    vpDesc.OutputHeight = m_config.height;
    vpDesc.Usage = D3D11_VIDEO_USAGE_PLAYBACK_NORMAL;

    hr = m_pVideoDevice->CreateVideoProcessorEnumerator(&vpDesc, &m_pVPEnum);
    if (FAILED(hr)) return false;

    hr = m_pVideoDevice->CreateVideoProcessor(m_pVPEnum, 0, &m_pVP);
    if (FAILED(hr)) return false;

    UINT formatFlags = 0;
    DXGI_FORMAT outFormat = (m_config.bit_depth == 10) ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12;
    HRESULT hrCheck = m_pVPEnum->CheckVideoProcessorFormat(outFormat, &formatFlags);
    if (SUCCEEDED(hrCheck)) {
        printf("[VP FORMAT %p] Format %s: 0x%X (Input: %d, Output: %d)\n",
               this,
               (outFormat == DXGI_FORMAT_P010) ? "P010" : "NV12",
               formatFlags,
               (formatFlags & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_INPUT) ? 1 : 0,
               (formatFlags & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_OUTPUT) ? 1 : 0);
        fflush(stdout);
    }
    if (m_color_explicit) {
        UINT inFlags = 0, outFlags = 0;
        const bool inOk = SUCCEEDED(m_pVPEnum->CheckVideoProcessorFormat(DecodeFormat(), &inFlags)) &&
                          (inFlags & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_INPUT);
        const bool outOk = SUCCEEDED(m_pVPEnum->CheckVideoProcessorFormat(OutputFormat(), &outFlags)) &&
                           (outFlags & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_OUTPUT);
        if (!inOk || !outOk) {
            printf("[NV COLOR ERROR] VideoProcessor format support input=%d output=%d\n", inOk ? 1 : 0, outOk ? 1 : 0);
            fflush(stdout);
            return false;
        }
    }

    return true;
}

bool D3D11NvencPipeline::CreateRingResources() {
    ReleaseUnpremultiplyResources();   // RTVs/scratch belong to the previous ring textures
    ReleaseColorCompositeResources();
    for (auto* pView : m_ring_vp_out_views) SafeRelease(pView);
    for (auto* pTex : m_ring_nv12_textures) SafeRelease(pTex);
    for (auto* pInView : m_ring_vp_in_view_huds) SafeRelease(pInView);
    for (auto* pTarget : m_ring_d2d_bitmap_targets) SafeRelease(pTarget);
    for (auto* pTex : m_ring_hud_textures) SafeRelease(pTex);
    for (auto* pTex : m_ring_hud_resolved_textures) SafeRelease(pTex);
    for (auto* pView : m_ring_preview_in_views) SafeRelease(pView);
    for (auto* pQuery : m_ring_hud_queries) SafeRelease(pQuery);
    for (auto* pQuery : m_ring_vp_queries) SafeRelease(pQuery);
    m_ring_vp_out_views.clear();
    m_ring_nv12_textures.clear();
    m_ring_vp_in_view_huds.clear();
    m_ring_d2d_bitmap_targets.clear();
    m_ring_hud_textures.clear();
    m_ring_hud_resolved_textures.clear();
    m_ring_preview_in_views.clear();
    m_ring_hud_queries.clear();
    m_ring_vp_queries.clear();
    m_pHudTexture = nullptr;

    D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC inDesc{};
    inDesc.FourCC = 0;
    inDesc.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
    inDesc.Texture2D.MipSlice = 0;
    inDesc.Texture2D.ArraySlice = 0;

    for (UINT i = 0; i < m_config.ring_size; ++i) {
        // 1. Persistent NV12/P010 composite output texture & VP view
        DXGI_FORMAT outFormat = (m_config.bit_depth == 10) ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12;
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width = m_config.width;
        desc.Height = m_config.height;
        desc.MipLevels = 1;
        desc.ArraySize = 1;
        desc.Format = outFormat;
        desc.SampleDesc.Count = 1;
        desc.SampleDesc.Quality = 0;
        desc.Usage = D3D11_USAGE_DEFAULT;
        desc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;

        ID3D11Texture2D* pTex = nullptr;
        HRESULT hr = m_pDevice->CreateTexture2D(&desc, NULL, &pTex);
        if (FAILED(hr)) return false;
        m_ring_nv12_textures.push_back(pTex);

        D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC outDesc{};
        outDesc.ViewDimension = D3D11_VPOV_DIMENSION_TEXTURE2D;
        outDesc.Texture2D.MipSlice = 0;

        ID3D11VideoProcessorOutputView* pOutView = nullptr;
        hr = m_pVideoDevice->CreateVideoProcessorOutputView(pTex, m_pVPEnum, &outDesc, &pOutView);
        if (FAILED(hr)) return false;
        m_ring_vp_out_views.push_back(pOutView);

        // 2. Persistent BGRA8 HUD texture & D2D target & VP input view for this slot
        D3D11_TEXTURE2D_DESC hudDesc{};
        hudDesc.Width = m_config.width;
        hudDesc.Height = m_config.height;
        hudDesc.MipLevels = 1;
        hudDesc.ArraySize = 1;
        hudDesc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        hudDesc.SampleDesc.Count = 1;
        hudDesc.SampleDesc.Quality = 0;
        hudDesc.Usage = D3D11_USAGE_DEFAULT;
        hudDesc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;

        ID3D11Texture2D* pHudTex = nullptr;
        hr = m_pDevice->CreateTexture2D(&hudDesc, NULL, &pHudTex);
        if (FAILED(hr)) return false;
        m_ring_hud_textures.push_back(pHudTex);

        IDXGISurface1* pDxgiSurface = nullptr;
        hr = pHudTex->QueryInterface(__uuidof(IDXGISurface1), (void**)&pDxgiSurface);
        if (FAILED(hr)) return false;

        D2D1_BITMAP_PROPERTIES1 bp{};
        bp.pixelFormat.format = DXGI_FORMAT_B8G8R8A8_UNORM;
        bp.pixelFormat.alphaMode = D2D1_ALPHA_MODE_PREMULTIPLIED;
        bp.dpiX = 96.0f;
        bp.dpiY = 96.0f;
        bp.bitmapOptions = D2D1_BITMAP_OPTIONS_TARGET | D2D1_BITMAP_OPTIONS_CANNOT_DRAW;

        ID2D1Bitmap1* pD2DTarget = nullptr;
        hr = m_pD2DContext->CreateBitmapFromDxgiSurface(pDxgiSurface, &bp, &pD2DTarget);
        pDxgiSurface->Release();
        if (FAILED(hr)) return false;
        m_ring_d2d_bitmap_targets.push_back(pD2DTarget);

        ID3D11VideoProcessorInputView* pVPInViewHUD = nullptr;
        hr = m_pVideoDevice->CreateVideoProcessorInputView(pHudTex, m_pVPEnum, &inDesc, &pVPInViewHUD);
        if (FAILED(hr)) {
            printf("[RING ERROR] CreateVideoProcessorInputView for pHudTex failed: 0x%08X\n", (unsigned int)hr);
            return false;
        }
        m_ring_vp_in_view_huds.push_back(pVPInViewHUD);

        // 3. Persistent GPU slot completion query fences (HUD & VP)
        D3D11_QUERY_DESC qDesc{};
        qDesc.Query = D3D11_QUERY_EVENT;
        qDesc.MiscFlags = 0;
        ID3D11Query* pHudQuery = nullptr;
        hr = m_pDevice->CreateQuery(&qDesc, &pHudQuery);
        if (FAILED(hr)) return false;
        m_ring_hud_queries.push_back(pHudQuery);

        ID3D11Query* pVpQuery = nullptr;
        hr = m_pDevice->CreateQuery(&qDesc, &pVpQuery);
        if (FAILED(hr)) return false;
        m_ring_vp_queries.push_back(pVpQuery);
    }

    SafeRelease(m_pStagingHudTex);
    D3D11_TEXTURE2D_DESC stagingDesc{};
    stagingDesc.Width = m_config.width;
    stagingDesc.Height = m_config.height;
    stagingDesc.MipLevels = 1;
    stagingDesc.ArraySize = 1;
    stagingDesc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    stagingDesc.SampleDesc.Count = 1;
    stagingDesc.SampleDesc.Quality = 0;
    stagingDesc.Usage = D3D11_USAGE_STAGING;
    stagingDesc.BindFlags = 0;
    stagingDesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    stagingDesc.MiscFlags = 0;
    HRESULT hr = m_pDevice->CreateTexture2D(&stagingDesc, NULL, &m_pStagingHudTex);
    if (FAILED(hr)) {
        printf("[RING ERROR] CreateTexture2D for m_pStagingHudTex failed: 0x%08X\n", (unsigned int)hr);
        return false;
    }

    if (!m_ring_hud_textures.empty()) {
        m_pHudTexture = m_ring_hud_textures[0];
    }

    if (m_preview_tap_enabled) {
        if (!m_pPreviewVPEnum) {
            ConfigurePreviewTap(m_preview_tap_width, m_preview_tap_height, (m_preview_interval_sec > 0.0) ? (1.0 / m_preview_interval_sec) : 8.0);
        } else {
            for (auto* pView : m_ring_preview_in_views) SafeRelease(pView);
            m_ring_preview_in_views.clear();
            for (size_t i = 0; i < m_ring_nv12_textures.size(); ++i) {
                ID3D11VideoProcessorInputView* pInView = nullptr;
                HRESULT hr = m_pVideoDevice->CreateVideoProcessorInputView(m_ring_nv12_textures[i], m_pPreviewVPEnum, &inDesc, &pInView);
                if (SUCCEEDED(hr) && pInView) {
                    m_ring_preview_in_views.push_back(pInView);
                }
            }
        }
    }

    return true;
}

bool D3D11NvencPipeline::OpenVideo(const std::wstring& video_path) {
    if (m_is_active) return false;
    ScHVideoClipDesc desc{};
    wcsncpy_s(desc.path, video_path.c_str(), 511);
    desc.frame_count = 0;
    desc.fps_num = m_config.fps_num;
    desc.fps_den = m_config.fps_den;
    desc.global_start_frame = 0;
    desc.global_start_time = 0.0;
    return SetVideoSequence(&desc, 1);
}

bool D3D11NvencPipeline::SetVideoSequence(const ScHVideoClipDesc* clips, uint32_t count) {
    if (m_is_active || !clips || count == 0) return false;
    CloseDecoder();
    m_clips.assign(clips, clips + count);
    m_current_clip_idx = 0;
    m_clip_frames_decoded = 0;
    m_clip_switch_ms = 0.0;
    return OpenClip(0);
}

bool D3D11NvencPipeline::InitDecoder() {
    if (m_clips.empty()) return false;
    return OpenClip(0);
}

bool D3D11NvencPipeline::OpenClip(uint32_t clip_idx) {
    if (clip_idx >= m_clips.size()) return false;

    for (auto& pair : m_view_cache) {
        if (pair.second) pair.second->Release();
    }
    m_view_cache.clear();
    SafeRelease(m_pPendingSample);
    SafeRelease(m_pSourceReader);

    if (!m_pDevMgr) {
        UINT resetToken = 0;
        HRESULT hr = MFCreateDXGIDeviceManager(&resetToken, &m_pDevMgr);
        if (FAILED(hr)) {
            printf("[OPENCLIP ERROR] MFCreateDXGIDeviceManager hr=0x%08X\n", (unsigned int)hr);
            fflush(stdout);
            return false;
        }

        hr = m_pDevMgr->ResetDevice(m_pDevice, resetToken);
        if (FAILED(hr)) {
            printf("[OPENCLIP ERROR] ResetDevice hr=0x%08X\n", (unsigned int)hr);
            fflush(stdout);
            return false;
        }
    }

    if (!m_pReaderAttributes) {
        HRESULT hr = MFCreateAttributes(&m_pReaderAttributes, 4);
        if (FAILED(hr)) {
            printf("[OPENCLIP ERROR] MFCreateAttributes hr=0x%08X\n", (unsigned int)hr);
            fflush(stdout);
            return false;
        }

        HRESULT manager_hr = m_pReaderAttributes->SetUnknown(GUID_MF_SOURCE_READER_D3D_MANAGER, m_pDevMgr);
        HRESULT hardware_hr = m_pReaderAttributes->SetUINT32(GUID_MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, 1);
        HRESULT advanced_hr = m_pReaderAttributes->SetUINT32(GUID_MF_SOURCE_READER_ENABLE_ADVANCED_VIDEO_PROCESSING, 0);
        if (IsStage8L4C2MfLogEnabled()) {
            FILE* file = fopen("scratch/stage8l4c2_logs/mf_media_types.txt", "a");
            if (file) {
                fprintf(file, "reader_attributes D3D_MANAGER=0x%08X HARDWARE_TRANSFORMS=0x%08X ADVANCED_VIDEO_PROCESSING=0x%08X\n",
                        (unsigned int)manager_hr, (unsigned int)hardware_hr, (unsigned int)advanced_hr);
                fclose(file);
            }
        }
    }

    const auto& clip = m_clips[clip_idx];
    HRESULT hr = MFCreateSourceReaderFromURL(clip.path, m_pReaderAttributes, &m_pSourceReader);
    if (FAILED(hr)) {
        printf("[OPENCLIP ERROR] MFCreateSourceReaderFromURL clip=%u path=%ls hr=0x%08X\n", clip_idx, clip.path, (unsigned int)hr);
        fflush(stdout);
        return false;
    }

    m_pSourceReader->SetStreamSelection(MF_SOURCE_READER_ALL_STREAMS, FALSE);
    m_pSourceReader->SetStreamSelection(MF_SOURCE_READER_FIRST_VIDEO_STREAM, TRUE);

    IMFMediaType* pNativeMT = nullptr;
    hr = m_pSourceReader->GetNativeMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, 0, &pNativeMT);
    if (FAILED(hr)) {
        printf("[OPENCLIP ERROR] GetNativeMediaType clip=%u hr=0x%08X\n", clip_idx, (unsigned int)hr);
        fflush(stdout);
        return false;
    }

    FILE* pMfLog = nullptr;
    if (IsStage8L4C2MfLogEnabled()) {
        pMfLog = fopen("scratch/stage8l4c2_logs/mf_media_types.txt", "a");
        if (pMfLog) {
            fprintf(pMfLog, "clip=%u path=%ls\n", clip_idx, clip.path);
            LogMfMediaType(pMfLog, "native_type_0", pNativeMT);
        }
    }

    // Validate video format compatibility
    UINT32 width = 0, height = 0;
    MFGetAttributeSize(pNativeMT, MF_MT_FRAME_SIZE, &width, &height);
    if (m_config.width > 0 && m_config.height > 0) {
        bool width_compatible = (width == m_config.width) || (width >= m_config.width && width - m_config.width <= 32);
        bool height_compatible = (height == m_config.height) || (height >= m_config.height && height - m_config.height <= 32);
        if (!width_compatible || !height_compatible) {
            printf("[CLIP ERROR] Clip %u resolution mismatch: %ux%u vs config %ux%u\n",
                   clip_idx, width, height, m_config.width, m_config.height);
            fflush(stdout);
            if (pMfLog) fclose(pMfLog);
            pNativeMT->Release();
            return false;
        }
    }

    IMFMediaType* pDecMT = nullptr;
    hr = MFCreateMediaType(&pDecMT);
    if (FAILED(hr) || !pDecMT) {
        if (pMfLog) fclose(pMfLog);
        pNativeMT->Release();
        return false;
    }
    pNativeMT->CopyAllItems(pDecMT);
    pDecMT->DeleteItem(GUID_MF_MT_VIDEO_ROTATION);
    // P10.54L2: explicit colour config decodes 8-bit sources to NV12 (legacy: always P010).
    const bool decode_nv12 = (DecodeFormat() == DXGI_FORMAT_NV12);
    pDecMT->SetGUID(MF_MT_SUBTYPE, decode_nv12 ? GUID_MFVideoFormat_NV12_L2 : GUID_MFVideoFormat_P010);
    if (m_config.width > 0 && m_config.height > 0) {
        MFSetAttributeSize(pDecMT, MF_MT_FRAME_SIZE, m_config.width, m_config.height);
    }
    pNativeMT->Release();
    LogMfMediaType(pMfLog, "requested_output", pDecMT);

    hr = m_pSourceReader->SetCurrentMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, NULL, pDecMT);
    pDecMT->Release();
    if (pMfLog) {
        fprintf(pMfLog, "SetCurrentMediaType(P010)=0x%08X\n", (unsigned int)hr);
        if (SUCCEEDED(hr)) {
            IMFMediaType* pCurrentMT = nullptr;
            HRESULT current_hr = m_pSourceReader->GetCurrentMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, &pCurrentMT);
            fprintf(pMfLog, "GetCurrentMediaType=0x%08X\n", (unsigned int)current_hr);
            if (SUCCEEDED(current_hr) && pCurrentMT) LogMfMediaType(pMfLog, "current_output", pCurrentMT);
            SafeRelease(pCurrentMT);
        }
        fclose(pMfLog);
        pMfLog = nullptr;
    }
    if (FAILED(hr)) {
        printf("[OPENCLIP ERROR] SetCurrentMediaType clip=%u subtype=%s hr=0x%08X\n", clip_idx,
               decode_nv12 ? "NV12" : "P010", (unsigned int)hr);
        fflush(stdout);
        return false;
    }

    m_current_clip_idx = clip_idx;
    m_clip_frames_decoded = 0;
    m_decoder_eof = false;
    m_video_opened = true;
    return true;
}

bool D3D11NvencPipeline::SwitchToNextClip() {
    if (m_current_clip_idx + 1 >= m_clips.size()) {
        return false;
    }
    auto t0 = std::chrono::high_resolution_clock::now();
    uint32_t next_idx = m_current_clip_idx + 1;
    bool ok = OpenClip(next_idx);
    auto t1 = std::chrono::high_resolution_clock::now();
    if (ok) {
        m_clip_switch_ms = std::chrono::duration<double, std::milli>(t1 - t0).count();
        printf("[CLIP SWITCH] Transitioned to clip %u in %.3f ms\n", next_idx, m_clip_switch_ms);
        fflush(stdout);
    }
    return ok;
}

bool D3D11NvencPipeline::SeekToGlobalFrame(uint32_t target_global_frame) {
    if (m_clips.empty()) return false;

    uint32_t target_clip_idx = 0;
    uint32_t target_local_frame = 0;
    bool found = false;

    for (size_t i = 0; i < m_clips.size(); ++i) {
        uint32_t start_f = m_clips[i].global_start_frame;
        uint32_t count = m_clips[i].frame_count;
        if (count > 0 && target_global_frame >= start_f && target_global_frame < start_f + count) {
            target_clip_idx = (uint32_t)i;
            target_local_frame = target_global_frame - start_f;
            found = true;
            break;
        }
    }

    if (!found && !m_clips.empty()) {
        target_clip_idx = 0;
        target_local_frame = target_global_frame;
    }

    if (m_current_clip_idx != target_clip_idx || !m_pSourceReader) {
        m_current_clip_idx = target_clip_idx;
        if (!OpenClip(m_current_clip_idx)) {
            return false;
        }
    }

    if (target_local_frame == 0) {
        m_clip_frames_decoded = 0;
        return true;
    }

    const auto& clip = m_clips[target_clip_idx];
    double fps = (clip.fps_den > 0 && clip.fps_num > 0) ? ((double)clip.fps_num / clip.fps_den) : (30000.0 / 1001.0);
    double target_time_sec = target_local_frame / fps;
    LONGLONG target_hns = (LONGLONG)(target_time_sec * 10000000.0);

    PROPVARIANT var;
    PropVariantInit(&var);
    var.vt = VT_I8;
    var.hVal.QuadPart = target_hns;
    HRESULT hr = m_pSourceReader->SetCurrentPosition(GUID_NULL, var);
    PropVariantClear(&var);

    if (m_config.enable_debug_layer) {
        printf("[SEEK] target_global=%u target_clip=%u target_local=%u target_hns=%lld hr=0x%08X\n",
               target_global_frame, target_clip_idx, target_local_frame, (long long)target_hns, (unsigned int)hr);
        fflush(stdout);
    }

    LONGLONG frame_hns = (LONGLONG)(10000000.0 / fps);
    uint32_t discarded = 0;
    while (true) {
        DWORD actualStreamIndex = 0;
        DWORD streamFlags = 0;
        LONGLONG timestamp = 0;
        IMFSample* pSample = nullptr;

        HRESULT hrRead = m_pSourceReader->ReadSample(
            MF_SOURCE_READER_FIRST_VIDEO_STREAM,
            0,
            &actualStreamIndex,
            &streamFlags,
            &timestamp,
            &pSample
        );

        if (FAILED(hrRead) || (streamFlags & MF_SOURCE_READERF_ENDOFSTREAM)) {
            if (m_config.enable_debug_layer) {
                printf("[SEEK] End of stream or error hrRead=0x%08X flags=0x%08X\n", (unsigned int)hrRead, (unsigned int)streamFlags);
                fflush(stdout);
            }
            if (pSample) pSample->Release();
            break;
        }

        if (!pSample) continue;

        if (SUCCEEDED(hr) && target_hns > 0) {
            if (timestamp + frame_hns / 2 >= target_hns) {
                if (m_config.enable_debug_layer) {
                    printf("[SEEK] Reached target: pts=%lld target_hns=%lld discarded=%u\n", (long long)timestamp, (long long)target_hns, discarded);
                    fflush(stdout);
                }
                m_pPendingSample = pSample;
                m_clip_frames_decoded = target_local_frame;
                return true;
            }
        } else {
            discarded++;
            if (discarded >= target_local_frame) {
                if (m_config.enable_debug_layer) {
                    printf("[SEEK] Discarded fallback reached: discarded=%u\n", discarded);
                    fflush(stdout);
                }
                m_pPendingSample = pSample;
                m_clip_frames_decoded = target_local_frame;
                return true;
            }
        }
        discarded++;
        pSample->Release();
    }

    m_clip_frames_decoded = target_local_frame;
    return true;
}

void D3D11NvencPipeline::CloseDecoder() {
    for (auto& pair : m_view_cache) {
        if (pair.second) pair.second->Release();
    }
    m_view_cache.clear();

    SafeRelease(m_pPendingSample);
    SafeRelease(m_pSourceReader);
    SafeRelease(m_pReaderAttributes);
    SafeRelease(m_pDevMgr);
    m_decoder_eof = false;
    m_video_opened = false;
    m_clips.clear();
    m_current_clip_idx = 0;
    m_clip_frames_decoded = 0;
}

ID3D11VideoProcessorInputView* D3D11NvencPipeline::AcquireDecoderFrame(int64_t& out_pts, uint32_t& out_flags) {
    if (m_decoder_eof) return nullptr;

    while (true) {
        IMFSample* pSample = nullptr;
        if (m_pPendingSample) {
            pSample = m_pPendingSample;
            m_pPendingSample = nullptr;
            LONGLONG sample_time = 0;
            pSample->GetSampleTime(&sample_time);
            out_pts = sample_time;
            out_flags = 0;
        } else {
            if (!m_pSourceReader) {
                if (!SwitchToNextClip()) {
                    m_decoder_eof = true;
                    return nullptr;
                }
            }

            DWORD actualStreamIndex = 0;
            DWORD streamFlags = 0;
            LONGLONG timestamp = 0;

            HRESULT hr = m_pSourceReader->ReadSample(
                MF_SOURCE_READER_FIRST_VIDEO_STREAM,
                0,
                &actualStreamIndex,
                &streamFlags,
                &timestamp,
                &pSample
            );

            out_pts = timestamp;
            out_flags = streamFlags;

            if (FAILED(hr) || (streamFlags & MF_SOURCE_READERF_ENDOFSTREAM)) {
                if (pSample) pSample->Release();
                if (SwitchToNextClip()) {
                    continue;
                }
                m_decoder_eof = true;
                return nullptr;
            }

            if (!pSample) continue;
        }

        IMFMediaBuffer* pBuffer = nullptr;
        HRESULT hr = pSample->GetBufferByIndex(0, &pBuffer);
        if (FAILED(hr) || !pBuffer) {
            pSample->Release();
            continue;
        }

        IMFDXGIBuffer* pDXGIBuffer = nullptr;
        hr = pBuffer->QueryInterface(GUID_IID_IMFDXGIBuffer, (void**)&pDXGIBuffer);
        if (FAILED(hr) || !pDXGIBuffer) {
            pBuffer->Release();
            pSample->Release();
            continue;
        }

        ID3D11Texture2D* pVideoTexture = nullptr;
        UINT subresource = 0;
        pDXGIBuffer->GetResource(IID_ID3D11Texture2D, (void**)&pVideoTexture);
        pDXGIBuffer->GetSubresourceIndex(&subresource);

        std::pair<ID3D11Texture2D*, UINT> key(pVideoTexture, subresource);
        ID3D11VideoProcessorInputView* pInputView = nullptr;

        auto it = m_view_cache.find(key);
        bool hit = (it != m_view_cache.end());
        if (!hit) {
            D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC inDesc{};
            inDesc.FourCC = 0;
            inDesc.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
            inDesc.Texture2D.MipSlice = 0;
            inDesc.Texture2D.ArraySlice = subresource;

            HRESULT hr_v = m_pVideoDevice->CreateVideoProcessorInputView(pVideoTexture, m_pVPEnum, &inDesc, &pInputView);
            if (SUCCEEDED(hr_v)) {
                m_view_cache[key] = pInputView;
                if (m_config.enable_debug_layer) {
                    printf("[VIEW CACHE CREATE] tex=%p sub=%u pInView=%p\n", (void*)pVideoTexture, subresource, (void*)pInputView);
                    fflush(stdout);
                }
            }
        } else {
            pInputView = it->second;
        }

        // Release intermediate COM objects; D3D11 retains internal resource reference in InputView
        if (pVideoTexture) pVideoTexture->Release();
        pDXGIBuffer->Release();
        pBuffer->Release();
        pSample->Release();

        m_clip_frames_decoded++;
        return pInputView;
    }
}

bool D3D11NvencPipeline::SetTelemetry(const ScHFrameState* states, uint32_t count) {
    if (!states || count == 0) return false;
    m_telemetry_table.assign(states, states + count);
    return true;
}

bool D3D11NvencPipeline::SetIndicators(const ScHIndicatorDesc* indicators, uint32_t count) {
    if (m_is_active) return false;
    for (auto& ind : m_indicators) {
        ind->DiscardDeviceResources();
    }
    m_indicators.clear();
    m_indicator_value_fields.clear();
    ReleaseWidgetFx();
    if (!indicators || count == 0) return true;

    for (uint32_t i = 0; i < count; ++i) {
        const auto& desc = indicators[i];
        std::unique_ptr<IndicatorBase> pInd;
        if (desc.fx_opacity > 0.0f && desc.fx_steps > 0) {
            WidgetShadowFx fx;
            fx.opacity = std::min(1.0f, desc.fx_opacity);
            fx.blur = std::max(0.0f, desc.fx_blur);
            int n = std::min((int)desc.fx_steps, (int)SC_H_FX_MAX_STEPS);
            for (int s = 0; s < n; ++s) {
                fx.offsets.push_back(D2D1::Point2F(desc.fx_dx[s], desc.fx_dy[s]));
                fx.weights.push_back(desc.fx_w[s]);
            }
            m_widget_fx[std::string(desc.key)] = fx;
        }

        switch (desc.type) {
            case SC_H_IND_TEXT: {
                auto textInd = std::make_unique<TextIndicator>(desc, &m_font_cache, &m_icon_cache);
                auto st = m_chart_statics.find(desc.key);
                if (st != m_chart_statics.end()) textInd->SetIcon(st->second.rgba.data(), st->second.w, st->second.h, st->second.x, st->second.y);
                pInd = std::move(textInd);
                break;
            }
            case SC_H_IND_TIME_DISPLAY: {
                auto tdInd = std::make_unique<TimeDisplayIndicator>(desc, &m_font_cache, &m_icon_cache);
                auto st = m_chart_statics.find(desc.key);
                if (st != m_chart_statics.end()) tdInd->SetIcon(st->second.rgba.data(), st->second.w, st->second.h);
                pInd = std::move(tdInd);
                break;
            }
            case SC_H_IND_BAR_RULER_H:
            case SC_H_IND_BAR_RULER_V:
                pInd = std::make_unique<BarIndicator>(desc, &m_font_cache);
                break;
            case SC_H_IND_BAR_SEGMENTS:
                pInd = std::make_unique<SegmentBarIndicator>(desc, &m_font_cache);
                break;
            case SC_H_IND_GAUGE: {
                auto gaugeInd = std::make_unique<GaugeIndicator>(desc, &m_font_cache);
                // P10.57D/P10.59D2: Pillow needle (tip width, AA grow, centre marker & scaled rim).
                auto ns = m_gauge_needle_styles.find(desc.key);
                if (ns != m_gauge_needle_styles.end()) {
                    const uint32_t min_dim_u = std::min(m_config.width > 0 ? m_config.width : 3840u,
                                                        m_config.height > 0 ? m_config.height : 2160u);
                    const float render_scale = std::max(0.1f, static_cast<float>(min_dim_u) / 540.0f);
                    const float marker_outline_w = (render_scale > 1.0f) ? std::max(1.0f, std::round(1.0f * render_scale)) : 1.0f;
                    gaugeInd->SetPilNeedleStyle(ns->second.tip_w, ns->second.marker_r, ns->second.marker_argb, marker_outline_w);
                }
                pInd = std::move(gaugeInd);
                break;
            }
            case SC_H_IND_CHART: {
                auto chartInd = std::make_unique<ChartIndicator>(desc, &m_font_cache);
                auto it = m_chart_samples.find(desc.key);
                if (it == m_chart_samples.end()) {
                    if (std::string(desc.key) == "fit_cadence_text") it = m_chart_samples.find("cadence");
                    else if (std::string(desc.key) == "fit_heart_rate_text") it = m_chart_samples.find("heart_rate");
                }
                if (it != m_chart_samples.end() && !it->second.empty()) {
                    chartInd->SetSamples(it->second.data(), (uint32_t)it->second.size());
                }
                for (const char* axis : { "#cx", "#cy" }) {
                    auto ct = m_chart_samples.find(std::string(desc.key) + axis);
                    if (ct != m_chart_samples.end()) chartInd->SetCursorTrack(axis[2] == 'x', ct->second.data(), (uint32_t)ct->second.size());
                }
                auto st = m_chart_statics.find(desc.key);
                if (st != m_chart_statics.end()) chartInd->SetStatic(st->second.rgba.data(), st->second.w, st->second.h, st->second.x, st->second.y);
                pInd = std::move(chartInd);
                break;
            }
            case SC_H_IND_LEAN:
                pInd = std::make_unique<LeanIndicator>(desc, &m_font_cache, &m_icon_cache);
                break;
            case SC_H_IND_MAP: {
                auto mapInd = std::make_unique<MapIndicator>(desc);
                if (!m_map_route.empty()) {
                    std::vector<double> lats(m_map_route.size()), lons(m_map_route.size());
                    for (size_t r = 0; r < m_map_route.size(); ++r) {
                        lats[r] = m_map_route[r].first;
                        lons[r] = m_map_route[r].second;
                    }
                    mapInd->SetRoute(lats.data(), lons.data(), (uint32_t)m_map_route.size());
                }
                for (const auto& kv : m_preloaded_tiles) {
                    int32_t z = std::get<0>(kv.first);
                    int32_t x = std::get<1>(kv.first);
                    int32_t y = std::get<2>(kv.first);
                    mapInd->PreloadTile(z, x, y, kv.second.data(), (uint32_t)kv.second.size());
                }
                pInd = std::move(mapInd);
                break;
            }
            default:
                break;
        }

        if (pInd) {
            uint32_t field = 0;
            switch (desc.type) {
                case SC_H_IND_GAUGE: field = desc.style.gauge.telemetry_field; break;
                case SC_H_IND_BAR_RULER_H:
                case SC_H_IND_BAR_RULER_V: field = desc.style.bar.telemetry_field; break;
                default: break;
            }
            if (field == 2 || field == 6 || field == 7) m_indicator_value_fields[desc.key] = field;
            if (m_pD2DContext && m_pDWriteFactory) {
                if (m_hud_profile_enabled) {
                    auto& profile = m_hud_profile[pInd->GetKey()];
                    SetHudProfileCounters(&profile.resources, &profile.static_rebuilds);
                }
                pInd->CreateDeviceResources(m_pD2DContext, m_pDWriteFactory);
                SetHudProfileCounters(nullptr, nullptr);
            }
            m_indicators.push_back(std::move(pInd));
        }
    }

    std::sort(m_indicators.begin(), m_indicators.end(), [](const auto& a, const auto& b) {
        return a->GetZOrder() < b->GetZOrder();
    });

    return true;
}

bool D3D11NvencPipeline::SetChartSamples(const char* indicator_key, const float* samples, uint32_t sample_count) {
    if (!indicator_key || !samples || sample_count == 0) return false;
    m_chart_samples[indicator_key] = std::vector<float>(samples, samples + sample_count);

    std::string key_str(indicator_key);
    if (key_str.size() > 3 && key_str[key_str.size() - 3] == '#') {
        // "<key>#cx" / "<key>#cy": reference cursor track per provider frame
        const bool is_x = key_str.back() == 'x';
        const std::string base = key_str.substr(0, key_str.size() - 3);
        for (auto& ind : m_indicators) {
            if (ind->GetType() == SC_H_IND_CHART && ind->GetKey() == base)
                static_cast<ChartIndicator*>(ind.get())->SetCursorTrack(is_x, samples, sample_count);
        }
        return true;
    }
    for (auto& ind : m_indicators) {
        if (ind->GetType() == SC_H_IND_CHART) {
            bool match = (ind->GetKey() == key_str);
            if (!match) {
                if (ind->GetKey() == "fit_cadence_text" && key_str == "cadence") match = true;
                else if (ind->GetKey() == "cadence" && key_str == "fit_cadence_text") match = true;
                else if (ind->GetKey() == "fit_heart_rate_text" && key_str == "heart_rate") match = true;
                else if (ind->GetKey() == "heart_rate" && key_str == "fit_heart_rate_text") match = true;
            }
            if (match) {
                static_cast<ChartIndicator*>(ind.get())->SetSamples(samples, sample_count);
            }
        }
    }
    return true;
}

bool D3D11NvencPipeline::SetMapRoute(const double* lats, const double* lons, uint32_t count) {
    if (!lats || !lons || count == 0) return false;
    m_map_route.clear();
    m_map_route.reserve(count);
    for (uint32_t i = 0; i < count; ++i) {
        m_map_route.push_back({ lats[i], lons[i] });
    }
    for (auto& ind : m_indicators) {
        if (ind->GetType() == SC_H_IND_MAP) {
            static_cast<MapIndicator*>(ind.get())->SetRoute(lats, lons, count);
        }
    }
    return true;
}

bool D3D11NvencPipeline::PreloadMapTile(int32_t z, int32_t x, int32_t y, const void* data, uint32_t size_bytes) {
    if (!data || size_bytes == 0) return false;
    auto key = std::make_tuple(z, x, y);
    const uint8_t* bytePtr = static_cast<const uint8_t*>(data);
    m_preloaded_tiles[key] = std::vector<uint8_t>(bytePtr, bytePtr + size_bytes);
    for (auto& ind : m_indicators) {
        if (ind->GetType() == SC_H_IND_MAP) {
            static_cast<MapIndicator*>(ind.get())->PreloadTile(z, x, y, data, size_bytes);
        }
    }
    return true;
}

void D3D11NvencPipeline::GetMapCacheStats(ScHMapCacheStats& out_stats) {
    out_stats = ScHMapCacheStats{};
    for (auto& ind : m_indicators) {
        if (ind->GetType() == SC_H_IND_MAP) {
            static_cast<MapIndicator*>(ind.get())->GetCacheStats(out_stats);
            return;
        }
    }
}

bool D3D11NvencPipeline::SaveTextureToPng(ID3D11Texture2D* pTex, const wchar_t* output_png_path) {
    if (!pTex || !m_pDevice || !m_pContext) return false;

    D3D11_TEXTURE2D_DESC desc{};
    pTex->GetDesc(&desc);
    desc.Usage = D3D11_USAGE_STAGING;
    desc.BindFlags = 0;
    desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    desc.MiscFlags = 0;

    ID3D11Texture2D* pStaging = nullptr;
    HRESULT hr = m_pDevice->CreateTexture2D(&desc, NULL, &pStaging);
    if (FAILED(hr) || !pStaging) return false;

    m_pContext->Flush(); // Ensure all pending GPU work is committed before readback
    m_pContext->CopyResource(pStaging, pTex);

    D3D11_MAPPED_SUBRESOURCE mapped{};
    hr = m_pContext->Map(pStaging, 0, D3D11_MAP_READ, 0, &mapped);
    if (FAILED(hr)) {
        pStaging->Release();
        return false;
    }

    IWICImagingFactory* pWic = nullptr;
    hr = CoCreateInstance(CLSID_WICImagingFactory, NULL, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&pWic));
    if (SUCCEEDED(hr) && pWic) {
        IWICStream* pStream = nullptr;
        hr = pWic->CreateStream(&pStream);
        if (SUCCEEDED(hr)) {
            hr = pStream->InitializeFromFilename(output_png_path, GENERIC_WRITE);
            if (SUCCEEDED(hr)) {
                IWICBitmapEncoder* pEncoder = nullptr;
                hr = pWic->CreateEncoder(GUID_ContainerFormatPng, NULL, &pEncoder);
                if (SUCCEEDED(hr)) {
                    hr = pEncoder->Initialize(pStream, WICBitmapEncoderNoCache);
                    if (SUCCEEDED(hr)) {
                        IWICBitmapFrameEncode* pFrame = nullptr;
                        hr = pEncoder->CreateNewFrame(&pFrame, NULL);
                        if (SUCCEEDED(hr)) {
                            hr = pFrame->Initialize(NULL);
                            pFrame->SetSize(desc.Width, desc.Height);
                            WICPixelFormatGUID format = GUID_WICPixelFormat32bppPBGRA;
                            pFrame->SetPixelFormat(&format);
                            pFrame->WritePixels(desc.Height, mapped.RowPitch, desc.Height * mapped.RowPitch, (BYTE*)mapped.pData);
                            pFrame->Commit();
                            pFrame->Release();
                        }
                        pEncoder->Commit();
                    }
                    pEncoder->Release();
                }
            }
            pStream->Release();
        }
        pWic->Release();
    }

    m_pContext->Unmap(pStaging, 0);
    pStaging->Release();

    return SUCCEEDED(hr);
}

bool D3D11NvencPipeline::RenderHudFrameToFile(uint32_t frame_index, const std::wstring& output_png_path) {
    if (!m_pD2DContext || m_ring_hud_textures.empty() || !m_pDevice || !m_pContext) return false;

    ScHFrameState state{};
    if (frame_index < m_telemetry_table.size()) {
        state = m_telemetry_table[frame_index];
    }

    RenderHud(state, 0);
    return SaveTextureToPng(m_ring_hud_textures[0], output_png_path.c_str());
}

bool D3D11NvencPipeline::RenderHudFrameToBuffer(uint32_t frame_index, void* out_bgra_buffer, uint32_t buffer_size, uint32_t* out_width, uint32_t* out_height, uint32_t* out_pitch) {
    if (!m_pD2DContext || m_ring_hud_textures.empty() || !m_pDevice || !m_pContext || !out_bgra_buffer) return false;

    ScHFrameState state{};
    if (frame_index < m_telemetry_table.size()) {
        state = m_telemetry_table[frame_index];
    } else if (!m_telemetry_table.empty()) {
        state = m_telemetry_table.back();
    }

    int slot = (int)(frame_index % m_config.ring_size);
    RenderHud(state, slot);

    ID3D11Texture2D* pSrcTex = m_ring_hud_textures[slot];
    D3D11_TEXTURE2D_DESC desc{};
    pSrcTex->GetDesc(&desc);

    uint32_t row_bytes = desc.Width * 4;
    uint32_t needed_bytes = desc.Height * row_bytes;
    if (buffer_size < needed_bytes) return false;

    if (!m_pStagingHudTex) {
        D3D11_TEXTURE2D_DESC sDesc = desc;
        sDesc.Usage = D3D11_USAGE_STAGING;
        sDesc.BindFlags = 0;
        sDesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        sDesc.MiscFlags = 0;
        HRESULT hr = m_pDevice->CreateTexture2D(&sDesc, NULL, &m_pStagingHudTex);
        if (FAILED(hr) || !m_pStagingHudTex) return false;
    }

    m_pContext->CopyResource(m_pStagingHudTex, pSrcTex);

    D3D11_MAPPED_SUBRESOURCE mapped{};
    HRESULT hr = m_pContext->Map(m_pStagingHudTex, 0, D3D11_MAP_READ, 0, &mapped);
    if (FAILED(hr)) return false;

    uint8_t* pDst = static_cast<uint8_t*>(out_bgra_buffer);
    const uint8_t* pSrc = static_cast<const uint8_t*>(mapped.pData);
    for (uint32_t y = 0; y < desc.Height; ++y) {
        memcpy(pDst + y * row_bytes, pSrc + y * mapped.RowPitch, row_bytes);
    }

    m_pContext->Unmap(m_pStagingHudTex, 0);

    if (out_width) *out_width = desc.Width;
    if (out_height) *out_height = desc.Height;
    if (out_pitch) *out_pitch = row_bytes;
    return true;
}

void D3D11NvencPipeline::HudTimingCollect(GpuTsSet& set) {
    if (!set.pending || !m_pContext) return;
    set.pending = false;
    D3D11_QUERY_DATA_TIMESTAMP_DISJOINT dj{};
    for (int spin = 0; spin < 200000; ++spin) {
        HRESULT hr = m_pContext->GetData(set.disjoint, &dj, sizeof(dj), 0);
        if (hr == S_OK) break;
        if (FAILED(hr)) return;
    }
    if (dj.Disjoint || dj.Frequency == 0) return;
    std::vector<UINT64> v(set.ts.size(), 0);
    for (size_t k = 0; k < set.ts.size(); ++k) {
        if (!set.ts[k]) return;
        for (int spin = 0; spin < 200000; ++spin) {
            HRESULT hr = m_pContext->GetData(set.ts[k], &v[k], sizeof(UINT64), 0);
            if (hr == S_OK) break;
            if (FAILED(hr)) return;
        }
    }
    const double f = 1000.0 / (double)dj.Frequency;
    if (set.row >= 0 && set.row < (int)m_hud_timing.size()) {
        size_t last = m_hud_timing_per_ind ? std::min(set.ts.size() - 1, m_indicators.size() + 1) : 1;
        m_hud_timing[set.row].gpu_ms = (double)(v[last] - v[0]) * f;
        if (m_hud_timing_per_ind) {
            for (size_t k = 0; k < m_indicators.size() && k + 1 < set.ts.size(); ++k) {
                auto& g = m_gpu_ind_ms[m_indicators[k]->GetKey()];
                g.first += (double)(v[k + 1] - v[k]) * f;
                g.second++;
            }
        }
    }
}

void D3D11NvencPipeline::HudTimingWrite() {
    if (m_hud_timing_path.empty()) return;
    for (auto& s : m_gpu_ts) HudTimingCollect(s);
    FILE* f = fopen(m_hud_timing_path.c_str(), "w");
    if (f) {
        fprintf(f, "frame,cpu0,cpu1,cycles,ind_ms,flush_ms,enddraw_ms,ctxflush_ms,hud_ms,gpu_hud_ms,decode_ms,vp_ms,enc_ms,frame_ms\n");
        for (const auto& r : m_hud_timing)
            fprintf(f, "%u,%u,%u,%llu,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f,%.5f\n", r.frame, r.cpu0, r.cpu1,
                    (unsigned long long)r.cycles, r.ind_ms, r.flush_ms, r.enddraw_ms, r.ctxflush_ms, r.hud_ms, r.gpu_ms,
                    r.decode_ms, r.vp_ms, r.enc_ms, r.frame_ms);
        fclose(f);
    }
    std::string ind_path = m_hud_timing_path + ".ind.csv";
    FILE* g = fopen(ind_path.c_str(), "w");
    if (g) {
        fprintf(g, "key,cpu_ms_mean,cpu_n,gpu_ms_mean,gpu_n\n");
        for (const auto& ind : m_indicators) {
            const auto& c = m_cpu_ind_ms[ind->GetKey()];
            const auto& q = m_gpu_ind_ms[ind->GetKey()];
            fprintf(g, "%s,%.6f,%llu,%.6f,%llu\n", ind->GetKey().c_str(), c.second ? c.first / c.second : 0.0,
                    (unsigned long long)c.second, q.second ? q.first / q.second : -1.0, (unsigned long long)q.second);
        }
        fclose(g);
    }
    m_hud_timing.clear();
    m_cpu_ind_ms.clear();
    m_gpu_ind_ms.clear();
    for (auto& s : m_gpu_ts) {
        if (s.disjoint) s.disjoint->Release();
        for (auto* q : s.ts) if (q) q->Release();
    }
    m_gpu_ts.clear();
}

HRESULT D3D11NvencPipeline::RenderHud(const ScHFrameState& state, int slot) {
    if (!m_pD2DContext || slot < 0 || slot >= (int)m_ring_d2d_bitmap_targets.size()) return E_FAIL;

    const bool timing = !m_hud_timing_path.empty() && m_pDevice && m_pContext;
    HudTimingRow trow{};
    GpuTsSet* tset = nullptr;
    size_t tsi = 0;
    double tq0 = 0, tq_ind_end = 0;
    ULONG64 cyc0 = 0;
    if (timing) {
        if (m_gpu_ts.empty()) m_gpu_ts.resize(16);
        tset = &m_gpu_ts[state.frame_index % m_gpu_ts.size()];
        if (tset->pending) HudTimingCollect(*tset);
        const size_t need = 2 + (m_hud_timing_per_ind ? m_indicators.size() : 0);
        if (!tset->disjoint) {
            D3D11_QUERY_DESC qd{D3D11_QUERY_TIMESTAMP_DISJOINT, 0};
            m_pDevice->CreateQuery(&qd, &tset->disjoint);
        }
        while (tset->ts.size() < need) {
            ID3D11Query* q = nullptr;
            D3D11_QUERY_DESC qd{D3D11_QUERY_TIMESTAMP, 0};
            m_pDevice->CreateQuery(&qd, &q);
            tset->ts.push_back(q);
        }
        trow.frame = state.frame_index;
        trow.cpu0 = GetCurrentProcessorNumber();
        QueryThreadCycleTime(GetCurrentThread(), &cyc0);
        tq0 = GetQpcTimeSec();
        if (tset->disjoint) m_pContext->Begin(tset->disjoint);
        if (tset->ts[0]) m_pContext->End(tset->ts[0]);
        tsi = 1;
    }
    m_pD2DContext->SetTarget(m_ring_d2d_bitmap_targets[slot]);
    if (m_hud_rotate_180) {
        m_pD2DContext->SetTransform(
            D2D1::Matrix3x2F::Rotation(180.0f, D2D1::Point2F(m_config.width * 0.5f, m_config.height * 0.5f))
        );
    } else {
        m_pD2DContext->SetTransform(D2D1::Matrix3x2F::Identity());
    }
    m_pD2DContext->BeginDraw();
    m_pD2DContext->Clear(D2D1::ColorF(0.0f, 0.0f, 0.0f, 0.0f));

    if ((state.frame_index >= 146 && state.frame_index <= 155) || (state.frame_index >= 1255 && state.frame_index <= 1265)) {
        printf("[FRAME %u RENDERHUD START] slot=%d inds=%zu\n", state.frame_index, slot, m_indicators.size());
        fflush(stdout);
    }

    // An empty user layout must leave the cleared HUD entirely transparent.
    for (auto& ind : m_indicators) {
        if (ind->GetType() == SC_H_IND_GAUGE && ind->GetKey() == "compass") {
            const auto course = m_chart_samples.find("compass#heading");
            const auto index = static_cast<size_t>(state.frame_index);
            const float heading = course == m_chart_samples.end() || course->second.empty()
                ? NAN : course->second[std::min(index, course->second.size() - 1)];
            static_cast<GaugeIndicator*>(ind.get())->SetCompassHeading(heading, std::isfinite(heading));
        }
        // Reserved per-widget series: independent sources without changing the ABI.
        ScHFrameState local = state;
        auto field = m_indicator_value_fields.find(ind->GetKey());
        auto values = m_chart_samples.find(ind->GetKey() + "#value");
        if (field != m_indicator_value_fields.end() && values != m_chart_samples.end() && !values->second.empty()) {
            size_t index = std::min((size_t)state.frame_index, values->second.size() - 1);
            float v = values->second[index];
            bool valid = std::isfinite(v);
            char text[32];
            // Same precision as src/prepared_native_hud.py: speed/altitude .1f, distance .2f.
            const char* fmt = field->second == 6 ? "%.2f" : "%.1f";
            if (valid) snprintf(text, sizeof(text), fmt, v); else strcpy(text, "--");
            switch (field->second) {
                case 2: local.speed_kmh = valid ? v : 0; strncpy(local.speed_str, text, 31); break;
                case 6: local.distance_km = valid ? v : 0; strncpy(local.distance_str, text, 31); break;
                case 7: local.altitude_m = valid ? v : 0; strncpy(local.altitude_str, text, 31); break;
            }
        }
        if (m_hud_profile_enabled) {
            auto& profile = m_hud_profile[ind->GetKey()];
            SetHudProfileCounters(&profile.resources, &profile.static_rebuilds);
        }
        double started = (m_hud_profile_enabled || timing) ? GetQpcTimeSec() : 0;
        bool fx = m_widget_fx.count(ind->GetKey()) != 0;
        if (fx) RenderIndicatorWithFx(ind.get(), local);
        else ind->Render(m_pD2DContext, local);
        if (timing) {
            if (m_hud_timing_per_ind) {
                m_pD2DContext->Flush();
                if (tsi < tset->ts.size() && tset->ts[tsi]) m_pContext->End(tset->ts[tsi]);
                ++tsi;
            }
            auto& c = m_cpu_ind_ms[ind->GetKey()];
            c.first += (GetQpcTimeSec() - started) * 1000.0;
            c.second++;
        }
        if (m_hud_profile_enabled) {
            auto& p = m_hud_profile[ind->GetKey()];
            ++p.calls;
            double elapsed = (GetQpcTimeSec() - started) * 1000;
            if (fx) p.fx_ms += elapsed; else p.draw_ms += elapsed;
        }
        SetHudProfileCounters(nullptr, nullptr);
    }

    if (timing) tq_ind_end = GetQpcTimeSec();
    D2D1_TAG tag_flush1 = 0, tag_flush2 = 0;
    HRESULT hr_flush = m_pD2DContext->Flush(&tag_flush1, &tag_flush2);
    double tq_flush_end = timing ? GetQpcTimeSec() : 0;
    if (FAILED(hr_flush)) {
        printf("[D2D ERROR] Flush before EndDraw failed at slot=%d: 0x%08X tag1=%llu tag2=%llu\n", slot, (unsigned int)hr_flush, (unsigned long long)tag_flush1, (unsigned long long)tag_flush2);
        fflush(stdout);
    }

    D2D1_TAG tag1 = 0, tag2 = 0;
    HRESULT hr_d2d = m_pD2DContext->EndDraw(&tag1, &tag2);
    if (FAILED(hr_d2d)) {
        printf("[D2D ERROR] EndDraw failed at slot=%d: 0x%08X tag1=%llu tag2=%llu\n", slot, (unsigned int)hr_d2d, (unsigned long long)tag1, (unsigned long long)tag2);
        fflush(stdout);
    }

    double tq_end_end = timing ? GetQpcTimeSec() : 0;
    m_last_end_draw_hr = hr_d2d;
    m_last_d2d_flush_hr = hr_flush;
    m_last_d2d_tag1 = tag1;
    m_last_d2d_tag2 = tag2;

    // Critical: force D2D's GPU commands into the immediate context command queue NOW.
    // D2D's EndDraw() queues D3D11 commands but does not call ID3D11DeviceContext::Flush().
    // Without this flush, the fence query End() (placed by the caller AFTER we return) would
    // be recorded BEFORE D2D's actual GPU work arrives in the command stream, so the fence
    // would complete before the HUD texture is rendered — causing VideoProcessorBlt to sample
    // an empty/stale HUD texture.
    if (timing) {
        size_t last = std::min(tsi, tset->ts.size() - 1);
        if (tset->ts[last]) m_pContext->End(tset->ts[last]);
        if (tset->disjoint) m_pContext->End(tset->disjoint);
    }
    m_pContext->Flush();
    if (timing) {
        double tq1 = GetQpcTimeSec();
        ULONG64 cyc1 = 0;
        QueryThreadCycleTime(GetCurrentThread(), &cyc1);
        trow.cycles = cyc1 - cyc0;
        trow.cpu1 = GetCurrentProcessorNumber();
        trow.ind_ms = (tq_ind_end - tq0) * 1000.0;
        trow.flush_ms = (tq_flush_end - tq_ind_end) * 1000.0;
        trow.enddraw_ms = (tq_end_end - tq_flush_end) * 1000.0;
        trow.ctxflush_ms = (tq1 - tq_end_end) * 1000.0;
        trow.hud_ms = (tq1 - tq0) * 1000.0;
        m_hud_timing.push_back(trow);
        tset->row = (int)m_hud_timing.size() - 1;
        tset->pending = true;
    }

    if ((state.frame_index >= 146 && state.frame_index <= 155) || (state.frame_index >= 1255 && state.frame_index <= 1265)) {
        printf("[FRAME %u ENDDRAW] hr_d2d=0x%08X tag1=%llu tag2=%llu hr_flush=0x%08X\n",
               state.frame_index, (unsigned int)hr_d2d, (unsigned long long)tag1, (unsigned long long)tag2, (unsigned int)hr_flush);
        fflush(stdout);
    }

    m_pD2DContext->SetTarget(nullptr);
    ID3D11RenderTargetView* nullRTV[1] = { nullptr };
    m_pContext->OMSetRenderTargets(1, nullRTV, nullptr);
    return hr_d2d;
}

void D3D11NvencPipeline::LogSlot0State(const char* event_name) {
    if (!m_pSlot0File) return;
    void* hud_tex = m_ring_hud_textures.empty() ? nullptr : (void*)m_ring_hud_textures[0];
    void* d2d_tgt = m_ring_d2d_bitmap_targets.empty() ? nullptr : (void*)m_ring_d2d_bitmap_targets[0];
    void* vp_in_hud = m_ring_vp_in_view_huds.empty() ? nullptr : (void*)m_ring_vp_in_view_huds[0];
    void* nv12_tex = m_ring_nv12_textures.empty() ? nullptr : (void*)m_ring_nv12_textures[0];
    void* nvenc_reg = m_ring_registered_handles.empty() ? nullptr : m_ring_registered_handles[0];

    bool is_busy = false;
    if (!m_slot_in_flight.empty() && m_slot_in_flight[0] != -1) {
        is_busy = true;
    }
    const char* busy_free = is_busy ? "BUSY" : "FREE";
    uint32_t pending_count = (uint32_t)m_in_flight_bitstream_buffers.size();

    fprintf(m_pSlot0File, "{\"event\":\"%s\",\"slot_index\":0,\"hud_texture_identity\":\"0x%p\",\"d2d_target_identity\":\"0x%p\",\"vp_hud_input_view_identity\":\"0x%p\",\"video_p010_texture_identity\":\"0x%p\",\"nvenc_registered_handle\":\"0x%p\",\"nvenc_mapped_input_handle\":\"0x%p\",\"slot_busy_free_state\":\"%s\",\"pending_encoder_ownership\":%u,\"map_unmap_state\":\"%s\",\"last_input_frame_using_slot\":%d,\"last_encoded_frame_associated_with_slot\":%d}\n",
            event_name, hud_tex, d2d_tgt, vp_in_hud, nv12_tex, nvenc_reg, m_slot0_mapped_handle, busy_free, pending_count, m_slot0_map_state, m_slot0_last_input, m_slot0_last_encoded);
    fflush(m_pSlot0File);
    printf("[SLOT 0 LOG] %s: busy=%s map=%s last_in=%d last_enc=%d pending=%u\n",
           event_name, busy_free, m_slot0_map_state, m_slot0_last_input, m_slot0_last_encoded, pending_count);
    fflush(stdout);
}

bool D3D11NvencPipeline::Composite(ID3D11VideoProcessorInputView* pVideoInView, int ring_slot, bool include_hud) {
    if (m_color_explicit) return CompositeExplicit(pVideoInView, ring_slot, include_hud);   // P10.54L2
    if (!m_pVideoContext || !m_pVP || !pVideoInView) return false;
    if (ring_slot < 0 || ring_slot >= (int)m_ring_vp_out_views.size()) return false;
    ID3D11VideoProcessorOutputView* pOutView = m_ring_vp_out_views[ring_slot];

    bool result = false;
    if (!include_hud) {
        D3D11_VIDEO_PROCESSOR_STREAM stream{};
        stream.Enable = TRUE;
        stream.pInputSurface = pVideoInView;
        HRESULT hr = m_pVideoContext->VideoProcessorBlt(m_pVP, pOutView, 0, 1, &stream);
        result = SUCCEEDED(hr);
    } else {
        D3D11_VIDEO_PROCESSOR_STREAM streams[2]{};
        streams[0].Enable = TRUE;
        streams[0].pInputSurface = pVideoInView;

        streams[1].Enable = TRUE;
        streams[1].pInputSurface = m_ring_vp_in_view_huds[ring_slot];

        m_pVideoContext->VideoProcessorSetStreamFrameFormat(m_pVP, 0, D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE);
        m_pVideoContext->VideoProcessorSetStreamFrameFormat(m_pVP, 1, D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE);
        m_pVideoContext->VideoProcessorSetStreamAutoProcessingMode(m_pVP, 0, FALSE);
        m_pVideoContext->VideoProcessorSetStreamAutoProcessingMode(m_pVP, 1, FALSE);
        m_pVideoContext->VideoProcessorSetStreamAlpha(m_pVP, 0, FALSE, 1.0f);
        m_pVideoContext->VideoProcessorSetStreamAlpha(m_pVP, 1, TRUE, 1.0f);
        HRESULT hr = m_pVideoContext->VideoProcessorBlt(m_pVP, pOutView, 0, 2, streams);
        m_last_vp_blt_hr = hr;
        if (FAILED(hr)) {
            printf("[VP ERROR] VideoProcessorBlt failed: 0x%08X\n", (unsigned int)hr);
        }
        result = SUCCEEDED(hr);
    }
    return result;
}

NVENCSTATUS D3D11NvencPipeline::ResolveEncoderProfile(GUID& outCodecGuid, GUID& outProfileGuid, GUID& outPresetGuid, NV_ENC_TUNING_INFO& outTuningInfo, NV_ENC_CONFIG& outConfig) {
    const ScHEncoderConfig& enc = m_config.encoder_config;
    uint32_t codec = enc.codec;
    uint32_t qmode = enc.quality_mode;

    uint32_t bitDepth = (enc.bit_depth != 0) ? enc.bit_depth : m_config.bit_depth;
    if (bitDepth == 0) bitDepth = 10;

    uint32_t targetBps = (enc.bitrate_bps != 0) ? enc.bitrate_bps : 20000000;
    uint32_t maxBps = (enc.max_bitrate_bps != 0) ? enc.max_bitrate_bps : (uint32_t)(targetBps * 1.25);
    uint32_t vbvBits = (enc.vbv_size_bits != 0) ? enc.vbv_size_bits : targetBps;

    NV_ENC_CAPS_PARAM capsParam{};
    capsParam.version = NV_ENC_CAPS_PARAM_VER;
    auto getCap = [&](NV_ENC_CAPS cap) -> int {
        capsParam.capsToQuery = cap;
        int value = 0;
        if (!m_nvenc.nvEncGetEncodeCaps ||
            m_nvenc.nvEncGetEncodeCaps(m_hEncoder, outCodecGuid, &capsParam, &value) != NV_ENC_SUCCESS) {
            return 0;
        }
        return value;
    };

    const uint32_t av1Preset = Av1Preset(m_config);
    int av1MaxB = 0;
    bool av1TemporalFilter = false;
    if (codec == SC_H_CODEC_AV1) {
        outCodecGuid = NV_ENC_CODEC_AV1_GUID;
        outProfileGuid = NV_ENC_AV1_PROFILE_MAIN_GUID;
        static const GUID presets[] = {
            NV_ENC_PRESET_P1_GUID, NV_ENC_PRESET_P2_GUID, NV_ENC_PRESET_P3_GUID,
            NV_ENC_PRESET_P4_GUID, NV_ENC_PRESET_P5_GUID, NV_ENC_PRESET_P6_GUID, NV_ENC_PRESET_P7_GUID
        };
        if (av1Preset < 1 || av1Preset > 7) return NV_ENC_ERR_INVALID_PARAM;
        outPresetGuid = presets[av1Preset - 1];
        av1MaxB = std::max(0, getCap(NV_ENC_CAPS_NUM_MAX_BFRAMES));
        av1TemporalFilter = getCap(NV_ENC_CAPS_SUPPORT_TEMPORAL_FILTER) != 0;
        outTuningInfo = (av1Preset == 7 && av1MaxB >= 4 && av1TemporalFilter &&
                         (enc.b_frames == 0 || enc.b_frames >= 4))
            ? NV_ENC_TUNING_INFO_ULTRA_HIGH_QUALITY : NV_ENC_TUNING_INFO_HIGH_QUALITY;
    } else { // HEVC
        outCodecGuid = NV_ENC_CODEC_HEVC_GUID;
        outProfileGuid = (bitDepth == 10) ? NV_ENC_HEVC_PROFILE_MAIN10_GUID : NV_ENC_HEVC_PROFILE_MAIN_GUID;
        uint32_t preset_num = m_config.preset_p1_to_p7;
        if (preset_num == 0) {
            preset_num = (qmode == SC_H_QUALITY_FAST) ? 1 :
                         (qmode == SC_H_QUALITY_MAX)  ? 7 : 3;
        }

        switch (preset_num) {
            case 1: outPresetGuid = NV_ENC_PRESET_P1_GUID; break;
            case 2: outPresetGuid = NV_ENC_PRESET_P2_GUID; break;
            case 3: outPresetGuid = NV_ENC_PRESET_P3_GUID; break;
            case 4: outPresetGuid = NV_ENC_PRESET_P4_GUID; break;
            case 5: outPresetGuid = NV_ENC_PRESET_P5_GUID; break;
            case 6: outPresetGuid = NV_ENC_PRESET_P6_GUID; break;
            case 7: outPresetGuid = NV_ENC_PRESET_P7_GUID; break;
            default: outPresetGuid = NV_ENC_PRESET_P3_GUID; break;
        }
        outTuningInfo = (preset_num >= 7) ? NV_ENC_TUNING_INFO_ULTRA_HIGH_QUALITY : NV_ENC_TUNING_INFO_HIGH_QUALITY;
    }

    m_preset_cfg.version = NV_ENC_PRESET_CONFIG_VER;
    m_preset_cfg.presetCfg.version = NV_ENC_CONFIG_VER;
    NVENCSTATUS stat = m_nvenc.nvEncGetEncodePresetConfigEx(m_hEncoder, outCodecGuid, outPresetGuid, outTuningInfo, &m_preset_cfg);
    if (stat != NV_ENC_SUCCESS) {
        return stat;
    }

    outConfig = m_preset_cfg.presetCfg;
    outConfig.profileGUID = outProfileGuid;

    outConfig.rcParams.rateControlMode = NV_ENC_PARAMS_RC_VBR;
    outConfig.rcParams.averageBitRate = targetBps;
    outConfig.rcParams.maxBitRate = maxBps;
    outConfig.rcParams.vbvBufferSize = vbvBits;
    outConfig.gopLength = (enc.gop_length != 0) ? enc.gop_length : 250;

    if (codec == SC_H_CODEC_AV1) {
        NV_ENC_CONFIG_AV1& a1 = outConfig.encodeCodecConfig.av1Config;
        a1.inputBitDepth = (bitDepth == 10) ? NV_ENC_BIT_DEPTH_10 : NV_ENC_BIT_DEPTH_8;
        a1.outputBitDepth = (bitDepth == 10) ? NV_ENC_BIT_DEPTH_10 : NV_ENC_BIT_DEPTH_8;
        a1.repeatSeqHdr = 1;
        a1.chromaFormatIDC = 1; // 4:2:0
        if (m_color_explicit) {
            // P10.54L2: signal and range follow the source (see ValidateColorSetup / m_color_info).
            a1.colorRange = m_color_info.vui_full_range;
            a1.colorPrimaries = (NV_ENC_VUI_COLOR_PRIMARIES)m_color_info.vui_primaries;
            a1.transferCharacteristics = (NV_ENC_VUI_TRANSFER_CHARACTERISTIC)m_color_info.vui_transfer;
            a1.matrixCoefficients = (NV_ENC_VUI_MATRIX_COEFFS)m_color_info.vui_matrix;
        } else {
            a1.colorRange = 1; // full swing / pc
            a1.colorPrimaries = NV_ENC_VUI_COLOR_PRIMARIES_BT2020;
            a1.transferCharacteristics = NV_ENC_VUI_TRANSFER_CHARACTERISTIC_ARIB_STD_B67;
            a1.matrixCoefficients = NV_ENC_VUI_MATRIX_COEFFS_BT2020_NCL;
        }

        auto& rc = outConfig.rcParams;
        const bool quality = av1Preset >= 5;
        const uint32_t defaultB = (av1Preset >= 6) ? 7 : 5;
        const uint32_t bFrames = quality
            ? std::min({enc.b_frames ? enc.b_frames : defaultB, static_cast<uint32_t>(av1MaxB), 7u})
            : 0;
        outConfig.frameIntervalP = bFrames + 1;
        a1.useBFramesAsRef = bFrames >= 2 &&
            (getCap(NV_ENC_CAPS_SUPPORT_BFRAME_REF_MODE) & NV_ENC_BFRAME_REF_MODE_MIDDLE)
            ? NV_ENC_BFRAME_REF_MODE_MIDDLE : NV_ENC_BFRAME_REF_MODE_DISABLED;
        a1.tfLevel = (av1Preset == 7 && av1TemporalFilter && bFrames >= 4)
            ? NV_ENC_TEMPORAL_FILTER_LEVEL_4 : NV_ENC_TEMPORAL_FILTER_LEVEL_0;

        rc.multiPass = quality ? NV_ENC_TWO_PASS_FULL_RESOLUTION
            : (av1Preset >= 3 ? NV_ENC_TWO_PASS_QUARTER_RESOLUTION : NV_ENC_MULTI_PASS_DISABLED);
        // Keep enough surfaces to submit lookahead + reordered pictures before recycling any slot.
        const uint32_t maxLookahead = std::min(31u, m_config.ring_size - 4) - bFrames;
        const uint32_t defaultLookahead = (av1Preset >= 6) ? 25 : 16;
        const uint32_t lookahead = std::min(enc.lookahead_depth ? enc.lookahead_depth : defaultLookahead,
                                            maxLookahead);
        rc.enableLookahead = quality && lookahead > bFrames && getCap(NV_ENC_CAPS_SUPPORT_LOOKAHEAD);
        rc.lookaheadDepth = rc.enableLookahead ? static_cast<uint16_t>(lookahead) : 0;
        rc.targetQuality = 0;
        rc.targetQualityLSB = 0;
        rc.enableAQ = av1Preset >= 3;
        rc.aqStrength = rc.enableAQ ? 8 : 0;
        rc.enableTemporalAQ = quality && getCap(NV_ENC_CAPS_SUPPORT_TEMPORAL_AQ);
        m_config.encoder_config.b_frames = bFrames;
    } else { // HEVC
        NV_ENC_CONFIG_HEVC& h = outConfig.encodeCodecConfig.hevcConfig;
        h.inputBitDepth = (bitDepth == 10) ? NV_ENC_BIT_DEPTH_10 : NV_ENC_BIT_DEPTH_8;
        h.outputBitDepth = (bitDepth == 10) ? NV_ENC_BIT_DEPTH_10 : NV_ENC_BIT_DEPTH_8;
        h.repeatSPSPPS = 1;

        if (m_color_explicit) {
            // P10.54L2: colour description for every depth (SDR BT.709 or BT.2020 HLG), range of the source.
            NV_ENC_CONFIG_HEVC_VUI_PARAMETERS& vui = h.hevcVUIParameters;
            vui.videoSignalTypePresentFlag = 1;
            vui.videoFormat = NV_ENC_VUI_VIDEO_FORMAT_COMPONENT;
            vui.videoFullRangeFlag = m_color_info.vui_full_range;
            vui.colourDescriptionPresentFlag = 1;
            vui.colourPrimaries = (NV_ENC_VUI_COLOR_PRIMARIES)m_color_info.vui_primaries;
            vui.transferCharacteristics = (NV_ENC_VUI_TRANSFER_CHARACTERISTIC)m_color_info.vui_transfer;
            vui.colourMatrix = (NV_ENC_VUI_MATRIX_COEFFS)m_color_info.vui_matrix;
        } else if (bitDepth == 10) {
            NV_ENC_CONFIG_HEVC_VUI_PARAMETERS& vui = h.hevcVUIParameters;
            vui.videoSignalTypePresentFlag = 1;
            vui.videoFormat = NV_ENC_VUI_VIDEO_FORMAT_COMPONENT;
            vui.videoFullRangeFlag = 1; // pc full range
            vui.colourDescriptionPresentFlag = 1;
            vui.colourPrimaries = NV_ENC_VUI_COLOR_PRIMARIES_BT2020;
            vui.transferCharacteristics = NV_ENC_VUI_TRANSFER_CHARACTERISTIC_ARIB_STD_B67;
            vui.colourMatrix = NV_ENC_VUI_MATRIX_COEFFS_BT2020_NCL;
        }

        uint32_t preset_num = m_config.preset_p1_to_p7;
        if (preset_num == 0) {
            preset_num = (qmode == SC_H_QUALITY_FAST) ? 1 :
                         (qmode == SC_H_QUALITY_MAX)  ? 7 : 3;
        }

        if (preset_num <= 3) {
            outConfig.frameIntervalP = 1;
            h.useBFramesAsRef = NV_ENC_BFRAME_REF_MODE_DISABLED;
            outConfig.rcParams.multiPass = NV_ENC_MULTI_PASS_DISABLED;
            outConfig.rcParams.enableLookahead = 0;
            outConfig.rcParams.lookaheadDepth = 0;
            outConfig.rcParams.enableAQ = (preset_num == 3) ? 1 : 0;
            outConfig.rcParams.aqStrength = (preset_num == 3) ? 8 : 0;
            outConfig.rcParams.enableTemporalAQ = 0;
        } else if (preset_num == 4 || preset_num == 5) {
            outConfig.frameIntervalP = (enc.b_frames != 0) ? (enc.b_frames + 1) : 4;
            h.useBFramesAsRef = NV_ENC_BFRAME_REF_MODE_MIDDLE;
            outConfig.rcParams.multiPass = NV_ENC_TWO_PASS_QUARTER_RESOLUTION;
            outConfig.rcParams.enableLookahead = 1;
            outConfig.rcParams.lookaheadDepth = (enc.lookahead_depth != 0) ? enc.lookahead_depth : 16;
            outConfig.rcParams.enableAQ = 1;
            outConfig.rcParams.aqStrength = 8;
            outConfig.rcParams.enableTemporalAQ = 0;
        } else { // 6, 7
            const HevcUhqPlan uhq = PlanHevcUhq(enc);
            const bool uhqPlan = preset_num >= 7;
            outConfig.frameIntervalP = uhqPlan ? (uhq.b_frames + 1) : ((enc.b_frames != 0) ? (enc.b_frames + 1) : 6);
            h.useBFramesAsRef = NV_ENC_BFRAME_REF_MODE_MIDDLE;
            h.tfLevel = NV_ENC_TEMPORAL_FILTER_LEVEL_4;
            outConfig.rcParams.multiPass = NV_ENC_TWO_PASS_FULL_RESOLUTION;
            outConfig.rcParams.enableLookahead = 1;
            outConfig.rcParams.lookaheadDepth = uhqPlan ? static_cast<uint16_t>(uhq.lookahead)
                : ((enc.lookahead_depth != 0) ? enc.lookahead_depth : 25);
            outConfig.rcParams.enableAQ = 1;
            outConfig.rcParams.aqStrength = 8;
            outConfig.rcParams.enableTemporalAQ = 0;
        }
    }

    if (codec != SC_H_CODEC_AV1 && outTuningInfo == NV_ENC_TUNING_INFO_ULTRA_HIGH_QUALITY) {
        // P10.56J: P7 UHQ is never downgraded silently. Without lookahead, temporal filter or enough
        // B-frames/ring slots the driver path is unsafe, so refuse with a readable reason instead.
        const HevcUhqPlan uhq = PlanHevcUhq(enc);
        const int maxB = getCap(NV_ENC_CAPS_NUM_MAX_BFRAMES);
        const uint32_t ringNeed = uhq.lookahead + uhq.b_frames + kNvencRingReserve;
        const char* missing = nullptr;
        if (!getCap(NV_ENC_CAPS_SUPPORT_LOOKAHEAD)) missing = "lookahead";
        else if (!getCap(NV_ENC_CAPS_SUPPORT_TEMPORAL_FILTER)) missing = "temporal filter";
        else if (uhq.b_frames < kHevcUhqMinBFrames || maxB < static_cast<int>(uhq.b_frames)) missing = "B-frames";
        else if (bitDepth == 10 && !getCap(NV_ENC_CAPS_SUPPORT_10BIT_ENCODE)) missing = "10-bit";
        else if (uhq.lookahead <= uhq.b_frames) missing = "lookahead depth";
        else if (m_config.ring_size < ringNeed) missing = "ring";
        printf("[NVENC P7] uhq b_frames=%u (max %d) lookahead=%u ring=%u ring_need=%u temporal_filter=%d lookahead_cap=%d -> %s\n",
               uhq.b_frames, maxB, uhq.lookahead, m_config.ring_size, ringNeed,
               getCap(NV_ENC_CAPS_SUPPORT_TEMPORAL_FILTER), getCap(NV_ENC_CAPS_SUPPORT_LOOKAHEAD), missing ? missing : "ok");
        fflush(stdout);
        if (missing) {
            char msg[200];
            snprintf(msg, sizeof(msg),
                     u8"NVENC nie spełnia wymagań P7 UHQ (%s), wybierz P6 / NVENC does not meet P7 UHQ requirements (%s), use P6",
                     missing, missing);
            m_encoder_requirement_error = msg;
            return NV_ENC_ERR_UNSUPPORTED_PARAM;
        }
    } else if (codec != SC_H_CODEC_AV1) {
        // Hardware capability check: older GPUs (e.g. Pascal P400) do not support HEVC B-frames or temporal AQ.
        // Modern RTX GPUs retain full B-frames, lookahead, and temporal AQ without failing initialization.
        if (getCap(NV_ENC_CAPS_NUM_MAX_BFRAMES) <= 0) {
            outConfig.frameIntervalP = 1;
            outConfig.encodeCodecConfig.hevcConfig.useBFramesAsRef = NV_ENC_BFRAME_REF_MODE_DISABLED;
        }

        if (m_config.ring_size <= 16 || !getCap(NV_ENC_CAPS_SUPPORT_LOOKAHEAD)) {
            outConfig.rcParams.enableLookahead = 0;
            outConfig.rcParams.lookaheadDepth = 0;
        }
        if (!getCap(NV_ENC_CAPS_SUPPORT_TEMPORAL_AQ)) {
            outConfig.rcParams.enableTemporalAQ = 0;
        }
    }

    m_config.encoder_config.enable_lookahead = outConfig.rcParams.enableLookahead;
    m_config.encoder_config.lookahead_depth = outConfig.rcParams.lookaheadDepth;
    return NV_ENC_SUCCESS;
}

bool D3D11NvencPipeline::StartNvencSession(ScHProgressInfo& failure) {
    const auto fail = [&](const char* operation, int code, const char* detail = nullptr) {
        failure.error_code = code;
        snprintf(failure.error_message, sizeof(failure.error_message), "%s: %s (code %d)%s%s",
                 "NVENC initialization", operation, code, detail && *detail ? " - " : "", detail ? detail : "");
        printf("[NVENC INIT ERROR] %s\n", failure.error_message);
        fflush(stdout);
        return false;
    };
    const auto failNvenc = [&](const char* operation, NVENCSTATUS status) {
        const char* detail = m_hEncoder && m_nvenc.nvEncGetLastErrorString
            ? m_nvenc.nvEncGetLastErrorString(m_hEncoder) : nullptr;
        return fail(operation, status, detail);
    };
    const auto failLoad = [&](const char* operation) {
        char detail[96];
        snprintf(detail, sizeof(detail), "Win32 error %lu", GetLastError());
        if (m_hNvencDll) FreeLibrary(m_hNvencDll);
        m_hNvencDll = nullptr;
        return fail(operation, -1, detail);
    };

    EndNvencSession();

    if (!m_hNvencDll) {
        m_hNvencDll = LoadLibraryW(L"nvEncodeAPI64.dll");
        if (!m_hNvencDll) return failLoad("LoadLibraryW(nvEncodeAPI64.dll)");

        typedef NVENCSTATUS(NVENCAPI *PFN_NvEncodeAPICreateInstance)(NV_ENCODE_API_FUNCTION_LIST*);
        PFN_NvEncodeAPICreateInstance pfnCreate = reinterpret_cast<PFN_NvEncodeAPICreateInstance>(reinterpret_cast<void*>(GetProcAddress(m_hNvencDll, "NvEncodeAPICreateInstance")));
        if (!pfnCreate) return failLoad("GetProcAddress(NvEncodeAPICreateInstance)");

        m_nvenc.version = NV_ENCODE_API_FUNCTION_LIST_VER;
        const NVENCSTATUS status = pfnCreate(&m_nvenc);
        if (status != NV_ENC_SUCCESS) {
            FreeLibrary(m_hNvencDll);
            m_hNvencDll = nullptr;
            return fail("NvEncodeAPICreateInstance", status);
        }
    }

    NV_ENC_OPEN_ENCODE_SESSION_EX_PARAMS openParams{};
    openParams.version = NV_ENC_OPEN_ENCODE_SESSION_EX_PARAMS_VER;
    openParams.deviceType = NV_ENC_DEVICE_TYPE_DIRECTX;
    openParams.device = m_pDevice;
    openParams.apiVersion = NVENCAPI_VERSION;

    NVENCSTATUS status = m_nvenc.nvEncOpenEncodeSessionEx(&openParams, &m_hEncoder);
    if (status != NV_ENC_SUCCESS) return fail("nvEncOpenEncodeSessionEx", status);

    while (!m_free_bitstream_buffers.empty()) m_free_bitstream_buffers.pop();
    while (!m_in_flight_bitstream_buffers.empty()) m_in_flight_bitstream_buffers.pop();
    while (!m_in_flight_bitstream_ownership.empty()) m_in_flight_bitstream_ownership.pop();
    m_consumer_index = 0;
    m_first_bs_seen = false;
    m_slot_in_flight.assign(m_config.ring_size, -1);
    m_ring_release_diags.clear();

    GUID codecGuid{};
    GUID profileGuid{};
    GUID presetGuid{};
    NV_ENC_TUNING_INFO tuningInfo{};
    NV_ENC_CONFIG encConfig{};
    m_encoder_requirement_error.clear();
    status = ResolveEncoderProfile(codecGuid, profileGuid, presetGuid, tuningInfo, encConfig);
    if (status != NV_ENC_SUCCESS) {
        if (!m_encoder_requirement_error.empty()) {
            return fail("ResolveEncoderProfile", status, m_encoder_requirement_error.c_str());
        }
        if (m_config.encoder_config.codec == SC_H_CODEC_AV1) {
            const uint32_t preset = Av1Preset(m_config);
            if (preset < 1 || preset > 7) {
                return fail("ResolveEncoderProfile", status, "AV1 preset must be P1-P7");
            }
        }
        return failNvenc("nvEncGetEncodePresetConfigEx", status);
    }

    NV_ENC_INITIALIZE_PARAMS initParams{};
    initParams.version = NV_ENC_INITIALIZE_PARAMS_VER;
    initParams.encodeGUID = codecGuid;
    initParams.presetGUID = presetGuid;
    initParams.encodeWidth = m_config.width;
    initParams.encodeHeight = m_config.height;
    initParams.darWidth = m_config.width;
    initParams.darHeight = m_config.height;
    initParams.frameRateNum = m_config.fps_num;
    initParams.frameRateDen = m_config.fps_den;
    initParams.enableEncodeAsync = 0;
    initParams.enablePTD = 1;
    initParams.tuningInfo = tuningInfo;
    initParams.encodeConfig = &encConfig;

    status = m_nvenc.nvEncInitializeEncoder(m_hEncoder, &initParams);
    if (status != NV_ENC_SUCCESS) return failNvenc("nvEncInitializeEncoder", status);

    wchar_t guid[39]{};
    StringFromGUID2(initParams.presetGUID, guid, 39);
    const auto& rc = initParams.encodeConfig->rcParams;
    const bool isAv1 = IsEqualGUID(initParams.encodeGUID, NV_ENC_CODEC_AV1_GUID);
    if (isAv1) {
        m_nut_decode_delay = 0;
    } else if (encConfig.frameIntervalP <= 1) {
        m_nut_decode_delay = 0;
    } else if (encConfig.encodeCodecConfig.hevcConfig.useBFramesAsRef == NV_ENC_BFRAME_REF_MODE_DISABLED) {
        m_nut_decode_delay = 1;
    } else {
        m_nut_decode_delay = 2;
    }
    printf("[NVENC CONFIG] codec=%s preset_guid=%ls tuning=%u rc=%u target_bps=%u max_bps=%u vbv_bits=%u "
           "multipass=%u lookahead=%u b_frames=%d aq=%u temporal_aq=%u b_ref=%u temporal_filter=%u ring=%u decode_delay=%u\n",
           isAv1 ? "av1" : "hevc", guid, static_cast<unsigned>(initParams.tuningInfo),
           static_cast<unsigned>(rc.rateControlMode), rc.averageBitRate, rc.maxBitRate, rc.vbvBufferSize,
           static_cast<unsigned>(rc.multiPass), rc.enableLookahead ? rc.lookaheadDepth : 0u,
           initParams.encodeConfig->frameIntervalP - 1, rc.enableAQ, rc.enableTemporalAQ,
           static_cast<unsigned>(isAv1 ? encConfig.encodeCodecConfig.av1Config.useBFramesAsRef
                                       : encConfig.encodeCodecConfig.hevcConfig.useBFramesAsRef),
           static_cast<unsigned>(isAv1 ? encConfig.encodeCodecConfig.av1Config.tfLevel
                                       : encConfig.encodeCodecConfig.hevcConfig.tfLevel),
           m_config.ring_size, m_nut_decode_delay);
    fflush(stdout);

    // Register persistent ring textures
    m_ring_registered_handles.clear();
    NV_ENC_BUFFER_FORMAT bufFmt = (m_config.bit_depth == 10) ? NV_ENC_BUFFER_FORMAT_YUV420_10BIT : NV_ENC_BUFFER_FORMAT_NV12;

    for (UINT i = 0; i < m_config.ring_size; ++i) {
        NV_ENC_REGISTER_RESOURCE reg{};
        reg.version = NV_ENC_REGISTER_RESOURCE_VER;
        reg.resourceType = NV_ENC_INPUT_RESOURCE_TYPE_DIRECTX;
        reg.width = m_config.width;
        reg.height = m_config.height;
        reg.pitch = 0; // For DirectX resources pitch must be 0
        reg.resourceToRegister = m_ring_nv12_textures[i];
        reg.bufferFormat = bufFmt;
        reg.bufferUsage = NV_ENC_INPUT_IMAGE;

        status = m_nvenc.nvEncRegisterResource(m_hEncoder, &reg);
        if (status != NV_ENC_SUCCESS) return failNvenc("nvEncRegisterResource", status);
        m_ring_registered_handles.push_back(reg.registeredResource);
    }

    // Allocate decoupled bitstream buffer pool (64 buffers to support lookahead + B-frames)
    m_all_bitstream_buffers.clear();
    while (!m_free_bitstream_buffers.empty()) m_free_bitstream_buffers.pop();
    while (!m_in_flight_bitstream_buffers.empty()) m_in_flight_bitstream_buffers.pop();
    while (!m_in_flight_bitstream_ownership.empty()) m_in_flight_bitstream_ownership.pop();

    const size_t NUM_BS_BUFFERS = 64;
    for (size_t i = 0; i < NUM_BS_BUFFERS; ++i) {
        NV_ENC_CREATE_BITSTREAM_BUFFER bs{};
        bs.version = NV_ENC_CREATE_BITSTREAM_BUFFER_VER;
        status = m_nvenc.nvEncCreateBitstreamBuffer(m_hEncoder, &bs);
        if (status != NV_ENC_SUCCESS) return failNvenc("nvEncCreateBitstreamBuffer", status);
        m_all_bitstream_buffers.push_back(bs.bitstreamBuffer);
        m_free_bitstream_buffers.push(bs.bitstreamBuffer);
    }



    return true;
}

void D3D11NvencPipeline::EndNvencSession() {
    if (!m_hEncoder) return;

    while (!m_free_bitstream_buffers.empty()) m_free_bitstream_buffers.pop();
    while (!m_in_flight_bitstream_buffers.empty()) m_in_flight_bitstream_buffers.pop();
    while (!m_in_flight_bitstream_ownership.empty()) {
        if (void* mapped = m_in_flight_bitstream_ownership.front().mapped_input) {
            m_nvenc.nvEncUnmapInputResource(m_hEncoder, mapped);
        }
        m_in_flight_bitstream_ownership.pop();
    }

    for (HANDLE h : m_ring_completion_events) {
        if (h) CloseHandle(h);
    }
    m_ring_completion_events.clear();

    for (void* bs : m_all_bitstream_buffers) {
        if (bs) m_nvenc.nvEncDestroyBitstreamBuffer(m_hEncoder, bs);
    }
    m_all_bitstream_buffers.clear();

    for (void* reg : m_ring_registered_handles) {
        if (reg) m_nvenc.nvEncUnregisterResource(m_hEncoder, reg);
    }
    m_ring_registered_handles.clear();



    m_nvenc.nvEncDestroyEncoder(m_hEncoder);
    m_hEncoder = nullptr;
}

bool D3D11NvencPipeline::EncodeFrame(int ring_slot, uint32_t session_frame_idx, uint32_t global_frame_idx, HANDLE hOutputFile, double& out_submit_time, double& out_bs_time, ScHEncodeDiagInfo* pDiag) {
    (void)session_frame_idx;
    double t_sub0 = GetQpcTimeSec();

    NV_ENC_MAP_INPUT_RESOURCE mapRes{};
    mapRes.version = NV_ENC_MAP_INPUT_RESOURCE_VER;
    mapRes.registeredResource = m_ring_registered_handles[ring_slot];

    NVENCSTATUS status = m_nvenc.nvEncMapInputResource(m_hEncoder, &mapRes);
    if (status != NV_ENC_SUCCESS) return false;

    if (ring_slot == 0) {
        m_slot0_mapped_handle = mapRes.mappedResource;
        m_slot0_map_state = "MAPPED";
    }
    if (pDiag) {
        pDiag->mapped_input_handle = mapRes.mappedResource;
    }

    if (m_free_bitstream_buffers.empty()) {
        printf("[NVENC ERROR] Free bitstream buffer pool exhausted!\n");
        m_nvenc.nvEncUnmapInputResource(m_hEncoder, mapRes.mappedResource);
        if (ring_slot == 0) {
            m_slot0_mapped_handle = nullptr;
            m_slot0_map_state = "UNMAPPED";
        }
        return false;
    }
    void* curBs = m_free_bitstream_buffers.front();
    m_free_bitstream_buffers.pop();

    NV_ENC_PIC_PARAMS picParams{};
    picParams.version = NV_ENC_PIC_PARAMS_VER;
    picParams.inputWidth = m_config.width;
    picParams.inputHeight = m_config.height;
    picParams.inputPitch = m_config.width;
    picParams.inputBuffer = mapRes.mappedResource;
    picParams.outputBitstream = curBs;
    picParams.bufferFmt = mapRes.mappedBufferFmt;
    picParams.pictureStruct = NV_ENC_PIC_STRUCT_FRAME;
    picParams.frameIdx = global_frame_idx;
    picParams.inputTimeStamp = (uint64_t)m_stream_config.pts_offset + (uint64_t)session_frame_idx;
    picParams.encodePicFlags = 0;

    status = m_nvenc.nvEncEncodePicture(m_hEncoder, &picParams);
    const bool accepted = status == NV_ENC_SUCCESS || status == NV_ENC_ERR_NEED_MORE_INPUT;
    // AV1 lookahead and frame reordering can retain the input after submission.
    const bool keepMapped = accepted && m_config.encoder_config.codec == SC_H_CODEC_AV1;
    if (!keepMapped) {
        m_nvenc.nvEncUnmapInputResource(m_hEncoder, mapRes.mappedResource);
        if (ring_slot == 0) {
            m_slot0_mapped_handle = nullptr;
            m_slot0_map_state = "UNMAPPED";
        }
    }

    if (pDiag) {
        pDiag->encode_status = (uint32_t)status;
        pDiag->pending_count = (uint32_t)m_in_flight_bitstream_buffers.size();
    }

    if (!accepted) {
        printf("[NVENC ERROR] nvEncEncodePicture failed: %d\n", status);
        m_free_bitstream_buffers.push(curBs);
        return false;
    }

    // Keep the exact resource ownership chain.  NVENC's lock metadata is an
    // output record; it is not the authoritative surface-slot owner.
    if (ring_slot >= 0 && ring_slot < (int)m_slot_in_flight.size()) {
        if (pDiag) {
            pDiag->slot_reused = (m_slot_in_flight[ring_slot] != -1);
        }
        m_slot_in_flight[ring_slot] = global_frame_idx;
    }
    m_in_flight_bitstream_buffers.push(curBs);
    m_in_flight_bitstream_ownership.push({curBs, global_frame_idx, ring_slot, keepMapped ? mapRes.mappedResource : nullptr});
    double t_sub1 = GetQpcTimeSec();

    double t_bs0 = GetQpcTimeSec();
    if (status == NV_ENC_SUCCESS) {
        // 1. Drain completed bitstream buffers non-blocking
        while (!m_in_flight_bitstream_buffers.empty()) {
            if (!ProcessBitstreamQueue(hOutputFile, false, pDiag)) {
                break;
            }
        }

        // 2. Bounded pipeline depth: prevent CPU from running ahead of GPU
        // In FAST (no lookahead, no B-frames), bound depth to 4 frames.
        // In QUALITY (lookahead 25 + B-frames), allow depth 32.
        uint32_t max_in_flight = (m_config.encoder_config.enable_lookahead || m_config.encoder_config.b_frames > 0) ? 32 : 4;
        while (m_in_flight_bitstream_buffers.size() > max_in_flight) {
            if (!ProcessBitstreamQueue(hOutputFile, true, pDiag)) {
                break;
            }
        }
    }
    double t_bs1 = GetQpcTimeSec();

    out_submit_time = (t_sub1 - t_sub0);
    out_bs_time = (t_bs1 - t_bs0);

    return true;
}

bool D3D11NvencPipeline::ProcessBitstreamQueue(HANDLE hOutputFile, bool blocking, ScHEncodeDiagInfo* pDiag) {
    if (!m_hEncoder || m_in_flight_bitstream_buffers.empty() || m_in_flight_bitstream_ownership.empty()) return false;
    void* readyBs = m_in_flight_bitstream_buffers.front();
    const auto& ownership = m_in_flight_bitstream_ownership.front();
    if (ownership.bitstream != readyBs) {
        printf("[NVENC OWNERSHIP ERROR] bitstream queue desynchronized\n");
        fflush(stdout);
        return false;
    }
    NV_ENC_LOCK_BITSTREAM lockBs{};
    lockBs.version = NV_ENC_LOCK_BITSTREAM_VER;
    lockBs.doNotWait = blocking ? 0 : 1;
    lockBs.outputBitstream = readyBs;

    NVENCSTATUS lockStat = m_nvenc.nvEncLockBitstream(m_hEncoder, &lockBs);
    if (lockStat == NV_ENC_SUCCESS) {
        m_consumer_index++;
        const uint32_t submitted_input_frame = ownership.input_frame;
        const int rel_slot = ownership.ring_slot;
        const bool lock_frame_matches_owner = (lockBs.frameIdx == submitted_input_frame);
        int previous_owner = -1;
        if (rel_slot >= 0 && rel_slot < (int)m_slot_in_flight.size()) {
            previous_owner = m_slot_in_flight[rel_slot];
        }
        if (m_lifecycle_collecting) m_ring_release_diags.push_back({
            submitted_input_frame,
            (uint32_t)lockBs.frameIdx,
            rel_slot,
            rel_slot,
            previous_owner,
            lock_frame_matches_owner,
        });
        if (pDiag) {
            pDiag->bitstream_ready = true;
            pDiag->bitstream_frame_index = lockBs.frameIdx;
            pDiag->bitstream_picture_type = lockBs.pictureType;
            int bs_idx = -1;
            for (size_t b = 0; b < m_all_bitstream_buffers.size(); ++b) {
                if (m_all_bitstream_buffers[b] == readyBs) { bs_idx = (int)b; break; }
            }
            pDiag->bitstream_slot = bs_idx;
            pDiag->released_slot = rel_slot;
        }
        if (rel_slot >= 0 && rel_slot < (int)m_slot_in_flight.size() &&
            m_slot_in_flight[rel_slot] == (int)submitted_input_frame) {
            m_slot_in_flight[rel_slot] = -1;
        }
        if (ownership.mapped_input) {
            m_nvenc.nvEncUnmapInputResource(m_hEncoder, ownership.mapped_input);
            if (rel_slot == 0) {
                m_slot0_mapped_handle = nullptr;
                m_slot0_map_state = "UNMAPPED";
            }
        }
        if (rel_slot == 0) {
            m_slot0_last_encoded = (int)submitted_input_frame;
            if (submitted_input_frame == 0) {
                LogSlot0State("after_release_frame_0");
            }
        }
        if (!m_first_bs_seen) {
            m_first_bs_seen = true;
            if (pDiag) pDiag->is_first_bitstream = true;
        }
        if (m_config.enable_debug_layer) {
            printf("[LOCKED BS] frameIdx=%u picType=%u bytes=%u pts=%lld\n",
                   lockBs.frameIdx, lockBs.pictureType, lockBs.bitstreamSizeInBytes, (long long)lockBs.outputTimeStamp);
            fflush(stdout);
        }

        // Compression stats collection
        if (m_compression_stats.is_active) {
            std::lock_guard<std::mutex> lock(m_compression_mutex);
            uint32_t qp = lockBs.frameAvgQP;
            if (qp > 255) qp = 255;

            char pic_char = 'P';
            if (lockBs.pictureType == NV_ENC_PIC_TYPE_I ||
                lockBs.pictureType == NV_ENC_PIC_TYPE_IDR ||
                lockBs.pictureType == NV_ENC_PIC_TYPE_INTRA_REFRESH) {
                pic_char = 'I';
            } else if (lockBs.pictureType == NV_ENC_PIC_TYPE_B ||
                       lockBs.pictureType == NV_ENC_PIC_TYPE_BI) {
                pic_char = 'B';
            } else {
                pic_char = 'P';
            }

            if (m_compression_stats.frames_analyzed == 0) {
                m_compression_stats.min_qp = qp;
                m_compression_stats.max_qp = qp;
            } else {
                if (qp < m_compression_stats.min_qp) m_compression_stats.min_qp = qp;
                if (qp > m_compression_stats.max_qp) m_compression_stats.max_qp = qp;
            }

            m_compression_stats.frames_analyzed++;
            m_qp_sum += qp;
            m_compression_stats.current_qp = qp;
            m_compression_stats.current_frame_type = pic_char;
            m_compression_stats.total_encoded_bytes += lockBs.bitstreamSizeInBytes;
            m_compression_stats.qp_histogram[qp]++;

            if (pic_char == 'I') {
                m_compression_stats.i_frame_count++;
                m_i_qp_sum += qp;
            } else if (pic_char == 'B') {
                m_compression_stats.b_frame_count++;
                m_b_qp_sum += qp;
            } else {
                m_compression_stats.p_frame_count++;
                m_p_qp_sum += qp;
            }

            double fps = (m_config.fps_den > 0) ? ((double)m_config.fps_num / (double)m_config.fps_den) : 30.0;
            double inst_bitrate_mbps = ((double)lockBs.bitstreamSizeInBytes * 8.0 * fps) / 1000000.0;
            m_compression_stats.current_bitrate_mbps = inst_bitrate_mbps;
            if (inst_bitrate_mbps > m_compression_stats.peak_bitrate_mbps) {
                m_compression_stats.peak_bitrate_mbps = inst_bitrate_mbps;
            }

            double ts_sec = (m_config.fps_num > 0)
                ? ((double)lockBs.frameIdx * (double)m_config.fps_den / (double)m_config.fps_num)
                : 0.0;

            FrameCompressionSample sample{};
            sample.frame_index = lockBs.frameIdx;
            sample.timestamp_sec = ts_sec;
            sample.frame_type = pic_char;
            sample.qp = (uint8_t)qp;
            sample.encoded_bytes = lockBs.bitstreamSizeInBytes;
            m_compression_samples.push_back(sample);
        }

        m_in_flight_bitstream_buffers.pop();
        m_in_flight_bitstream_ownership.pop();
        if (hOutputFile != INVALID_HANDLE_VALUE && lockBs.bitstreamSizeInBytes > 0) {
            if (m_stream_config.mode == SC_H_NV_STREAM_NUT) {
                if (!WriteNutFrame(hOutputFile, (uint64_t)lockBs.outputTimeStamp, lockBs.pictureType,
                                   static_cast<const uint8_t*>(lockBs.bitstreamBufferPtr), lockBs.bitstreamSizeInBytes)) {
                    m_cancel_requested = true;
                }
            } else {
                DWORD written = 0;
                WriteFile(hOutputFile, lockBs.bitstreamBufferPtr, lockBs.bitstreamSizeInBytes, &written, NULL);
            }
        }
        m_stats.total_bitstream_bytes += lockBs.bitstreamSizeInBytes;
        m_nvenc.nvEncUnlockBitstream(m_hEncoder, readyBs);
        m_free_bitstream_buffers.push(readyBs);
        return true;
    }
    return false;
}

bool D3D11NvencPipeline::DrainNvenc(HANDLE hOutputFile) {
    if (!m_hEncoder) return true;

    NV_ENC_PIC_PARAMS drainParams{};
    drainParams.version = NV_ENC_PIC_PARAMS_VER;
    drainParams.encodePicFlags = NV_ENC_PIC_FLAG_EOS;

    NVENCSTATUS status = m_nvenc.nvEncEncodePicture(m_hEncoder, &drainParams);
    (void)status;

    while (!m_in_flight_bitstream_buffers.empty()) {
        if (!ProcessBitstreamQueue(hOutputFile, true, nullptr)) {
            printf("[DRAIN ERROR] ProcessBitstreamQueue failed, remaining=%zu\n", m_in_flight_bitstream_buffers.size());
            fflush(stdout);
            return false;
        }
    }
    return true;
}

bool D3D11NvencPipeline::StartExport(const std::wstring& output_hevc_path, uint32_t start_frame, uint32_t frame_count, bool include_hud) {
    if (m_is_active) return false;
    if (!m_configured || !m_video_opened) return false;
    {
        // P10.54J: the VideoProcessor blends the HUD stream as straight alpha; the D2D HUD is premultiplied.
        //   default                        premultiplied -> straight GPU pass before every composite
        //   SC_H_NV_HUD_UNPREMULTIPLY=0    legacy input (translucent pixels multiplied by alpha twice), A/B only
        auto mode = sc_h_nvenc_env("SC_H_NV_HUD_UNPREMULTIPLY", "TELEM_NV_HUD_UNPREMULTIPLY");
        m_hud_unpremultiply = !(mode && !mode->empty() && (*mode)[0] == '0');
        if (include_hud && m_hud_unpremultiply && !EnsureUnpremultiplyResources()) m_hud_unpremultiply = false;
        printf("[NV ALPHA] export composite mode=%s\n",
               !include_hud ? "no-hud" : (m_hud_unpremultiply ? "straight (gpu-unpremultiply)" : "premultiplied-legacy"));
        fflush(stdout);
    }

    if (m_worker_thread.joinable()) return false;
    {
        std::lock_guard<std::mutex> lock(m_progress_mutex);
        m_progress = {};
        m_progress.is_active = 1;
        m_progress.total_frames = frame_count;
    }
    m_cancel_requested = false;
    m_is_finished = false;
    m_is_active = true;

    m_worker_thread = std::thread(&D3D11NvencPipeline::FrameLoopThread, this, output_hevc_path, start_frame, frame_count, include_hud);
    return true;
}

void D3D11NvencPipeline::Cancel() {
    m_cancel_requested = true;
}

bool D3D11NvencPipeline::WaitCompletion(uint32_t timeout_ms) {
    (void)timeout_ms;
    if (m_worker_thread.joinable()) {
        if (std::this_thread::get_id() != m_worker_thread.get_id()) {
            m_worker_thread.join();
            return true;
        }
    }
    return false;
}

void D3D11NvencPipeline::FrameLoopThread(std::wstring output_path, uint32_t start_frame, uint32_t frame_count, bool include_hud) {
    HANDLE hOutputFile = INVALID_HANDLE_VALUE;
    if (!output_path.empty()) {
        if (output_path.rfind(L"HANDLE:", 0) == 0) {
            HANDLE h = (HANDLE)(uintptr_t)_wcstoui64(output_path.c_str() + 7, NULL, 10);
            hOutputFile = h;
        } else if (output_path.rfind(L"\\\\.\\pipe\\", 0) == 0) {
            hOutputFile = CreateFileW(output_path.c_str(), GENERIC_WRITE, 0, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
        } else {
            hOutputFile = CreateFileW(output_path.c_str(), GENERIC_WRITE, FILE_SHARE_READ, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        }
    }

    ScHProgressInfo initProgress{};
    initProgress.total_frames = frame_count;
    if (!StartNvencSession(initProgress)) {
        EndNvencSession();
        CloseDecoder();
        initProgress.is_finished = 1;
        {
            std::lock_guard<std::mutex> lock(m_progress_mutex);
            m_progress = initProgress;
        }
        m_is_active = false;
        m_is_finished = true;
        if (hOutputFile != INVALID_HANDLE_VALUE) CloseHandle(hOutputFile);
        return;
    }

    // Initialize progress & stats
    {
        std::lock_guard<std::mutex> lock(m_progress_mutex);
        initProgress.is_active = 1;
        m_progress = initProgress;

        memset(&m_stats, 0, sizeof(m_stats));
        m_stats.ram_start_bytes = QueryRam();
        QueryVram(m_stats.vram_budget_bytes, m_stats.vram_usage_bytes);
    }

    std::vector<double> latencies;
    latencies.reserve(frame_count);

    double t_decode_total = 0.0;
    double t_telem_total  = 0.0;
    double t_hud_total    = 0.0;
    double t_vp_total     = 0.0;
    double t_nvenc_total  = 0.0;
    double t_bs_total     = 0.0;

    double wall_t0 = GetQpcTimeSec();
    double last_progress_t = wall_t0;
    uint32_t completed = 0;

    if (start_frame > 0) {
        if (!SeekToGlobalFrame(start_frame)) {
            EndNvencSession();
            CloseDecoder();
            {
                std::lock_guard<std::mutex> lock(m_progress_mutex);
                m_progress.is_active = 0;
                m_progress.is_finished = 1;
                m_progress.error_code = -2;
                strcpy_s(m_progress.error_message, "SeekToGlobalFrame failed");
            }
            m_is_active = false;
            m_is_finished = true;
            if (hOutputFile != INVALID_HANDLE_VALUE) {
                CloseHandle(hOutputFile);
            }
            return;
        }
    }

    // Legacy ring audit files used fixed names and overwrote previous runs.
    // Keep them disabled; the bounded opt-in sink records the lifecycle data.
    FILE* pTimelineFile = nullptr;
    FILE* pRingTransitionFile = nullptr;
    FILE* pRingAuditFile = nullptr;
    m_pSlot0File = nullptr;
    m_slot0_last_input = -1;
    m_slot0_last_encoded = -1;
    m_slot0_mapped_handle = nullptr;
    m_slot0_map_state = "UNMAPPED";
    LifecycleSink lifecycle_sink;
    m_lifecycle_collecting = lifecycle_sink.active();

    bool frame_loop_error = false;
    for (uint32_t i = 0; i < frame_count; ++i) {
        if (m_cancel_requested) {
            std::lock_guard<std::mutex> lock(m_progress_mutex);
            m_progress.is_cancelled = 1;
            break;
        }

        if (i == 0) LogSlot0State("before_frame_0");
        if (i == 64) LogSlot0State("before_frame_64");
        double frame_t0 = GetQpcTimeSec();
        uint32_t frame_idx = start_frame + i;
        int slot = (int)(frame_idx % m_config.ring_size);
        int slot_in_flight_before = (slot >= 0 && slot < (int)m_slot_in_flight.size()) ? m_slot_in_flight[slot] : -1;
        m_ring_release_diags.clear();

        HRESULT hud_q_status_before = S_OK;
        HRESULT vp_q_status_before = S_OK;
        if (m_lifecycle_collecting && slot < (int)m_ring_hud_queries.size() && m_ring_hud_queries[slot]) {
            BOOL done = FALSE;
            HRESULT hrQ = m_pContext->GetData(m_ring_hud_queries[slot], &done, sizeof(BOOL), D3D11_ASYNC_GETDATA_DONOTFLUSH);
            if (hrQ == S_OK) {
                hud_q_status_before = done ? S_OK : S_FALSE;
            } else {
                hud_q_status_before = hrQ;
            }
        }
        if (m_lifecycle_collecting && slot < (int)m_ring_vp_queries.size() && m_ring_vp_queries[slot]) {
            BOOL done = FALSE;
            HRESULT hrQ = m_pContext->GetData(m_ring_vp_queries[slot], &done, sizeof(BOOL), D3D11_ASYNC_GETDATA_DONOTFLUSH);
            if (hrQ == S_OK) {
                vp_q_status_before = done ? S_OK : S_FALSE;
            } else {
                vp_q_status_before = hrQ;
            }
        }

        // Ring Wrap-Around / Slot Reuse Guard:
        // If NVENC is still encoding the frame previously assigned to this slot,
        // we MUST wait for NVENC to finish and release this slot before overwriting it!
        if (slot < (int)m_slot_in_flight.size() && m_slot_in_flight[slot] != -1) {
            printf("[GUARD TRIGGER] input_frame=%u slot=%d in_flight_frame=%d in_flight_bs_count=%zu\n",
                   i, slot, m_slot_in_flight[slot], m_in_flight_bitstream_buffers.size());
            fflush(stdout);
        }
        while (slot < (int)m_slot_in_flight.size() && m_slot_in_flight[slot] != -1) {
            if (!ProcessBitstreamQueue(hOutputFile, true, nullptr)) {
                std::lock_guard<std::mutex> lock(m_progress_mutex);
                m_progress.error_code = -3;
                strcpy_s(m_progress.error_message, "NVENC ownership completion failed before slot reuse");
                frame_loop_error = true;
                break;
            }
        }
        if (frame_loop_error) break;
        int slot_in_flight_after_guard = (slot >= 0 && slot < (int)m_slot_in_flight.size()) ? m_slot_in_flight[slot] : -1;
        // 1. Decoder acquire
        double tdec0 = GetQpcTimeSec();
        int64_t pts = 0;
        uint32_t flags = 0;
        ID3D11VideoProcessorInputView* pVideoInView = AcquireDecoderFrame(pts, flags);
        double tdec1 = GetQpcTimeSec();
        t_decode_total += (tdec1 - tdec0);

        if (!pVideoInView) {
            std::lock_guard<std::mutex> lock(m_progress_mutex);
            m_progress.error_code = -3;
            strcpy_s(m_progress.error_message, "AcquireDecoderFrame returned null");
            break;
        }
        if (i == 0 && IsStage8L4C2MfLogEnabled()) {
            FILE* file = fopen("scratch/stage8l4c2_logs/mf_media_types.txt", "a");
            if (file) {
                fprintf(file, "first_P010_decode=PASS input_frame=%u pts=%lld\n",
                        frame_idx, (long long)pts);
                fclose(file);
            }
        }

        // 2. Telemetry Lookup
        double ttelem0 = GetQpcTimeSec();
        ScHFrameState cur_state{};
        if (!m_telemetry_table.empty()) {
            if (frame_idx < m_telemetry_table.size()) {
                cur_state = m_telemetry_table[frame_idx];
            } else {
                cur_state = m_telemetry_table.back();
            }
        }
        double ttelem1 = GetQpcTimeSec();
        t_telem_total += (ttelem1 - ttelem0);
        // 3. Render HUD (Direct2D)
        double thud0 = GetQpcTimeSec();
        HRESULT hr_d2d = S_OK;
        uint32_t hud_nonzero_alpha = 0;
        if (include_hud) {
            hr_d2d = RenderHud(cur_state, slot);
            // P10.54L2: the explicit-colour shader composite consumes the premultiplied HUD directly.
            if (SUCCEEDED(hr_d2d) && m_hud_unpremultiply && !m_color_explicit) UnpremultiplyHud(slot);
        }
        double thud1 = GetQpcTimeSec();
        t_hud_total += (thud1 - thud0);

        // 4. VideoProcessor Composite
        double tvp0 = GetQpcTimeSec();
        bool comp_ok = Composite(pVideoInView, slot, include_hud);
        double tvp1 = GetQpcTimeSec();
        t_vp_total += (tvp1 - tvp0);

        if (i == 0) LogSlot0State("after_compose_frame_0");
        if (i == 64) LogSlot0State("after_compose_frame_64");

        if (pTimelineFile) {
            uint32_t active_inds = (uint32_t)m_indicators.size();
            uint32_t text_calls = 0, shape_calls = 0, chart_calls = 0;
            bool map_drawn = false;
            for (const auto& ind : m_indicators) {
                auto t = ind->GetType();
                if (t == SC_H_IND_TEXT || t == SC_H_IND_TIME_DISPLAY) text_calls++;
                else if (t == SC_H_IND_GAUGE || t == SC_H_IND_BAR_RULER_H || t == SC_H_IND_BAR_RULER_V || t == SC_H_IND_BAR_SEGMENTS) shape_calls++;
                else if (t == SC_H_IND_CHART) chart_calls++;
                else if (t == SC_H_IND_MAP) map_drawn = true;
            }
            double global_time = (m_config.fps_num > 0) ? (frame_idx * (double)m_config.fps_den / (double)m_config.fps_num) : 0.0;
            fprintf(pTimelineFile, "{\"frame_index\":%u,\"pts\":%lld,\"clip_index\":%u,\"global_time\":%.4f,\"number_of_active_indicators\":%u,\"number_of_text_draw_calls\":%u,\"number_of_shape_draw_calls\":%u,\"number_of_chart_draw_calls\":%u,\"map_drawn\":%s,\"d2d_hr\":\"0x%08X\",\"comp_ok\":%s,\"slot\":%d}\n",
                    frame_idx, (long long)pts, m_current_clip_idx, global_time, active_inds, text_calls, shape_calls, chart_calls,
                    map_drawn ? "true" : "false", (unsigned int)hr_d2d, comp_ok ? "true" : "false", slot);
            if (i % 30 == 0 || FAILED(hr_d2d) || !comp_ok) fflush(pTimelineFile);
        }

        if (i == 116 || FAILED(hr_d2d) || !comp_ok) {
            printf("[FRAME %u HUD STATUS] slot=%d hr_d2d=0x%08X comp_ok=%d\n", i, slot, (unsigned int)hr_d2d, comp_ok ? 1 : 0);
            fflush(stdout);
        }

        // Live Render Preview Tap (Stage 8L.4): Non-blocking downscale and readback
        if (m_preview_tap_enabled && m_pPreviewVP && m_pVideoContext && slot < (int)m_ring_preview_in_views.size()) {
            double now = GetQpcTimeSec();
            // 1. Check if prior in-flight preview readback finished
            if (m_preview_capture_in_flight) {
                BOOL queryData = FALSE;
                HRESULT hrQ = m_pContext->GetData(m_preview_query[m_preview_in_flight_slot], &queryData, sizeof(queryData), D3D11_ASYNC_GETDATA_DONOTFLUSH);
                if (hrQ == S_OK && queryData) {
                    D3D11_MAPPED_SUBRESOURCE mapSub{};
                    HRESULT hrMap = m_pContext->Map(m_preview_staging_tex[m_preview_in_flight_slot], 0, D3D11_MAP_READ, D3D11_MAP_FLAG_DO_NOT_WAIT, &mapSub);
                    if (SUCCEEDED(hrMap) && mapSub.pData) {
                        {
                            std::lock_guard<std::mutex> lock(m_preview_mutex);
                            size_t rowBytes = (size_t)m_preview_tap_width * 4;
                            if (m_preview_ram_buffer.size() != rowBytes * m_preview_tap_height) {
                                m_preview_ram_buffer.resize(rowBytes * m_preview_tap_height);
                            }
                            FastCopyFromGpuStaging(m_preview_ram_buffer.data(), (const uint8_t*)mapSub.pData, rowBytes, mapSub.RowPitch, m_preview_tap_height);
                            m_preview_has_new_frame = true;
                            m_preview_ready_frame_idx = m_preview_in_flight_frame;
                            m_preview_ready_pts = m_preview_in_flight_pts;
                        }
                        m_pContext->Unmap(m_preview_staging_tex[m_preview_in_flight_slot], 0);
                        m_preview_capture_in_flight = false;
                    }
                }
            }

            // 2. Submit new preview downscale capture if throttle interval elapsed
            if (!m_preview_capture_in_flight && (now - m_preview_last_submit_time >= m_preview_interval_sec)) {
                uint32_t tap_slot = m_preview_next_slot;
                D3D11_VIDEO_PROCESSOR_STREAM stream{};
                stream.Enable = TRUE;
                stream.pInputSurface = m_ring_preview_in_views[slot];

                HRESULT hrBlt = m_pVideoContext->VideoProcessorBlt(m_pPreviewVP, m_preview_output_view[tap_slot], 0, 1, &stream);
                if (SUCCEEDED(hrBlt)) {
                    m_pContext->CopyResource(m_preview_staging_tex[tap_slot], m_preview_output_tex[tap_slot]);
                    m_pContext->End(m_preview_query[tap_slot]);

                    m_preview_capture_in_flight = true;
                    m_preview_in_flight_slot = tap_slot;
                    m_preview_in_flight_frame = frame_idx;
                    m_preview_in_flight_pts = (double)pts / 10000000.0;
                    m_preview_last_submit_time = now;
                    m_preview_next_slot = (tap_slot + 1) % 2;
                }
            }
        }
        // 5 & 6. NVENC Encode & Bitstream
        double submit_sec = 0.0, bs_sec = 0.0;
        ScHEncodeDiagInfo diag{};
        bool enc_ok = EncodeFrame(slot, i, frame_idx, hOutputFile, submit_sec, bs_sec, &diag);
        t_nvenc_total += submit_sec;
        t_bs_total += bs_sec;

        if (i == 0) {
            m_slot0_last_input = 0;
            LogSlot0State("after_submit_frame_0");
        }
        if (i == 64) {
            m_slot0_last_input = 64;
            LogSlot0State("after_submit_frame_64");
        }

        if (pRingTransitionFile) {
            if (diag.is_first_bitstream) {
                fprintf(pRingTransitionFile, "{\"event\":\"FIRST_BITSTREAM_READY\",\"input_frame\":%u,\"encoded_frame\":%u,\"bitstream_slot\":%d,\"surface_slot\":%d,\"pending_count\":%u}\n",
                        i, diag.bitstream_frame_index, diag.bitstream_slot, diag.released_slot, diag.pending_count);
                fflush(pRingTransitionFile);
                printf("[FIRST_BITSTREAM_READY] input_frame=%u encoded_frame=%u bs_slot=%d surface_slot=%d pending=%u\n",
                       i, diag.bitstream_frame_index, diag.bitstream_slot, diag.released_slot, diag.pending_count);
                fflush(stdout);
            }
            if (i >= 15 && i <= 45) {
                fprintf(pRingTransitionFile, "{\"input_frame\":%u,\"pts\":%lld,\"producer_index\":%u,\"consumer_index\":%u,\"selected_ring_slot\":%d,\"hud_texture_slot\":%d,\"hud_texture_pointer_or_identity\":\"0x%p\",\"video_texture_slot\":\"0x%p\",\"p010_output_slot\":%d,\"vp_hud_input_view_slot\":%d,\"vp_video_input_view_slot\":\"0x%p\",\"vp_output_slot\":%d,\"nvenc_input_slot\":%d,\"encode_picture_status\":%u,\"pending_encode_count\":%u,\"bitstream_ready\":%s,\"bitstream_slot\":%d,\"bitstream_frame_index\":%u,\"bitstream_picture_type\":%u,\"slot_released\":%s,\"released_slot\":%d,\"slot_reused\":%s,\"nonzero_alpha\":%u}\n",
                        i, (long long)pts, i, m_consumer_index, slot, slot, (void*)m_ring_hud_textures[slot], (void*)pVideoInView, slot, slot, (void*)pVideoInView, slot, slot,
                        diag.encode_status, diag.pending_count, diag.bitstream_ready ? "true" : "false", diag.bitstream_slot, diag.bitstream_frame_index, diag.bitstream_picture_type,
                        (diag.released_slot >= 0) ? "true" : "false", diag.released_slot, diag.slot_reused ? "true" : "false", hud_nonzero_alpha);
                fflush(pRingTransitionFile);
            }
        }

        if (pRingAuditFile && frame_idx >= 230 && frame_idx <= 300) {
            int slot_in_flight_after = (slot >= 0 && slot < (int)m_slot_in_flight.size()) ? m_slot_in_flight[slot] : -1;
            int lock_frame_idx = m_ring_release_diags.empty() ? -1 : (int)m_ring_release_diags.back().lock_frame_idx;
            int released_slot = m_ring_release_diags.empty() ? -1 : m_ring_release_diags.back().released_slot;
            int released_previous_owner = m_ring_release_diags.empty() ? -1 : m_ring_release_diags.back().released_slot_previous_owner;
            int ownership_input_frame = m_ring_release_diags.empty() ? -1 : (int)m_ring_release_diags.back().submitted_input_frame;
            int ownership_slot = m_ring_release_diags.empty() ? -1 : m_ring_release_diags.back().owned_ring_slot;
            bool lock_matches_owner = m_ring_release_diags.empty() ? false : m_ring_release_diags.back().lock_frame_matches_owner;
            std::string release_details;
            for (const auto& release : m_ring_release_diags) {
                char detail[256];
                snprintf(detail, sizeof(detail),
                         "%s{\"submitted_input_frame\":%u,\"lockBs.frameIdx\":%u,\"owned_ring_slot\":%d,\"released_slot\":%d,\"released_slot_previous_owner\":%d,\"lock_frame_matches_owner\":%s}",
                         release_details.empty() ? "" : ",",
                         release.submitted_input_frame, release.lock_frame_idx,
                         release.owned_ring_slot, release.released_slot,
                         release.released_slot_previous_owner,
                         release.lock_frame_matches_owner ? "true" : "false");
                release_details += detail;
            }
            fprintf(pRingAuditFile,
                    "{\"input_frame\":%u,\"input_pts\":%lld,\"slot\":%d,\"slot_in_flight_before\":%d,\"slot_owner_input_frame\":%d,\"hud_texture_slot\":%d,\"vp_hud_view_slot\":%d,\"nvenc_input_slot\":%d,\"nvenc_submit_frame\":%u,\"lockBs.frameIdx\":%d,\"released_slot\":%d,\"released_slot_previous_owner\":%d,\"ownership_input_frame\":%d,\"ownership_ring_slot\":%d,\"lock_frame_matches_owner\":%s,\"pending_count\":%zu,\"slot_in_flight_after\":%d,\"slot_in_flight_after_guard\":%d,\"release_events\":%zu,\"release_details\":[%s],\"encode_ok\":%s}\n",
                    frame_idx, (long long)pts, slot, slot_in_flight_before, slot_in_flight_before,
                    slot, slot, slot, frame_idx, lock_frame_idx, released_slot,
                    released_previous_owner, ownership_input_frame, ownership_slot,
                    lock_matches_owner ? "true" : "false", m_in_flight_bitstream_buffers.size(),
                    slot_in_flight_after, slot_in_flight_after_guard, m_ring_release_diags.size(),
                    release_details.c_str(), enc_ok ? "true" : "false");
            fflush(pRingAuditFile);
        }

// Diagnostic ring audit removed for performance

        // Continuous GPU command drain
        m_pContext->Flush();

        if (m_config.enable_debug_layer && ((i < 5) || (i >= 26 && i <= 31))) {
            printf("[DIAG FRAME %u] comp_ok=%d enc_ok=%d slot=%d pts=%lld\n", i, comp_ok, enc_ok, slot, (long long)pts);
            fflush(stdout);
        }

        if (m_lifecycle_collecting) {
        FrameLifecycleLog logEntry{};
        logEntry.frame_index = frame_idx;
        LARGE_INTEGER qpc;
        QueryPerformanceCounter(&qpc);
        logEntry.qpc_timestamp = (uint64_t)qpc.QuadPart;
        logEntry.ring_slot = slot;
        logEntry.wrap_count = (int)(frame_idx / m_config.ring_size);
        logEntry.slot_owner_before = slot_in_flight_before;
        logEntry.slot_in_flight = slot_in_flight_after_guard;
        logEntry.submitted_input_frame = frame_idx;
        logEntry.submitted_slot = slot;
        logEntry.ownership_queue_depth = m_in_flight_bitstream_buffers.size();

        logEntry.hud_texture_ptr = (slot >= 0 && slot < (int)m_ring_hud_textures.size()) ? (void*)m_ring_hud_textures[slot] : nullptr;
        logEntry.d2d_target_ptr = (slot >= 0 && slot < (int)m_ring_d2d_bitmap_targets.size()) ? (void*)m_ring_d2d_bitmap_targets[slot] : nullptr;
        logEntry.vp_hud_input_view_ptr = (slot >= 0 && slot < (int)m_ring_vp_in_view_huds.size()) ? (void*)m_ring_vp_in_view_huds[slot] : nullptr;

        logEntry.hud_query_status_before_reuse = (int)hud_q_status_before;
        logEntry.vp_query_status_before_reuse = (int)vp_q_status_before;

        logEntry.begin_draw_status = (m_pD2DContext != nullptr) ? 0 : -1;
        logEntry.end_draw_hresult = (uint32_t)hr_d2d;
        logEntry.d2d_flush_hresult = (uint32_t)m_last_d2d_flush_hr;
        logEntry.d2d_tag1 = m_last_d2d_tag1;
        logEntry.d2d_tag2 = m_last_d2d_tag2;
        logEntry.composite_result = comp_ok;
        logEntry.vp_blt_hresult = (uint32_t)m_last_vp_blt_hr;

        logEntry.encoded_frame = diag.bitstream_ready ? (int)diag.bitstream_frame_index : -1;
        logEntry.released_input_frame = m_ring_release_diags.empty() ? -1 : (int)m_ring_release_diags.back().submitted_input_frame;
        logEntry.released_slot = m_ring_release_diags.empty() ? -1 : (int)m_ring_release_diags.back().released_slot;
        logEntry.slot_owner_after = (slot >= 0 && slot < (int)m_slot_in_flight.size()) ? m_slot_in_flight[slot] : -1;

        logEntry.active_indicators = (uint32_t)m_indicators.size();
        logEntry.device_removed_reason = m_pDevice ? (uint32_t)m_pDevice->GetDeviceRemovedReason() : 0;

        lifecycle_sink.write(logEntry);
        m_lifecycle_collecting = lifecycle_sink.active();

        }

        double frame_t1 = GetQpcTimeSec();
        latencies.push_back((frame_t1 - frame_t0) * 1000.0);
        if (!m_hud_timing_path.empty() && include_hud && !m_hud_timing.empty() && m_hud_timing.back().frame == cur_state.frame_index) {
            auto& tr = m_hud_timing.back();
            tr.decode_ms = (tdec1 - tdec0) * 1000.0;
            tr.vp_ms = (tvp1 - tvp0) * 1000.0;
            tr.enc_ms = (submit_sec + bs_sec) * 1000.0;
            tr.frame_ms = (frame_t1 - frame_t0) * 1000.0;
        }
        completed++;

        // Periodic throttled progress update (~10 Hz)
        if (frame_t1 - last_progress_t >= 0.1 || i + 1 == frame_count) {
            double cur_elapsed = frame_t1 - wall_t0;
            std::lock_guard<std::mutex> lock(m_progress_mutex);
            m_progress.completed_frames = completed;
            m_progress.elapsed_sec = cur_elapsed;
            m_progress.current_fps = (cur_elapsed > 0.0) ? (completed / cur_elapsed) : 0.0;
            last_progress_t = frame_t1;

            uint64_t cur_ram = QueryRam();
            if (cur_ram > m_stats.ram_peak_bytes) m_stats.ram_peak_bytes = cur_ram;
        }
    }

    // Drain any in-flight preview capture
    if (m_preview_tap_enabled && m_preview_capture_in_flight && m_pContext) {
        for (int wait_iter = 0; wait_iter < 20; ++wait_iter) {
            BOOL queryData = FALSE;
            HRESULT hrQ = m_pContext->GetData(m_preview_query[m_preview_in_flight_slot], &queryData, sizeof(queryData), D3D11_ASYNC_GETDATA_DONOTFLUSH);
            if (hrQ == S_OK && queryData) {
                D3D11_MAPPED_SUBRESOURCE mapSub{};
                if (SUCCEEDED(m_pContext->Map(m_preview_staging_tex[m_preview_in_flight_slot], 0, D3D11_MAP_READ, 0, &mapSub)) && mapSub.pData) {
                    {
                        std::lock_guard<std::mutex> lock(m_preview_mutex);
                        size_t rowBytes = (size_t)m_preview_tap_width * 4;
                        if (m_preview_ram_buffer.size() != rowBytes * m_preview_tap_height) {
                            m_preview_ram_buffer.resize(rowBytes * m_preview_tap_height);
                        }
                        FastCopyFromGpuStaging(m_preview_ram_buffer.data(), (const uint8_t*)mapSub.pData, rowBytes, mapSub.RowPitch, m_preview_tap_height);
                        m_preview_has_new_frame = true;
                        m_preview_ready_frame_idx = m_preview_in_flight_frame;
                        m_preview_ready_pts = m_preview_in_flight_pts;
                    }
                    m_pContext->Unmap(m_preview_staging_tex[m_preview_in_flight_slot], 0);
                }
                m_preview_capture_in_flight = false;
                break;
            }
            Sleep(1);
        }
    }

    // Drain NVENC
    double t_drain0 = GetQpcTimeSec();
    DrainNvenc(hOutputFile);
    double t_drain1 = GetQpcTimeSec();
    t_bs_total += (t_drain1 - t_drain0);
    HudTimingWrite();
    if (hOutputFile != INVALID_HANDLE_VALUE) {
        FlushFileBuffers(hOutputFile);
        CloseHandle(hOutputFile);
        hOutputFile = INVALID_HANDLE_VALUE;
    }
    if (m_config.encoder_config.compression_csv_path[0] != L'\0') {
        ExportCompressionCsv(m_config.encoder_config.compression_csv_path);
    }

    double wall_t1 = GetQpcTimeSec();
    double wall_time_sec = wall_t1 - wall_t0;

    EndNvencSession();
    CloseDecoder();

    // Finalize statistics
    {
        std::lock_guard<std::mutex> lock(m_progress_mutex);
        m_stats.completed_frames = completed;
        m_stats.wall_time_sec = wall_time_sec;
        m_stats.throughput_fps = (wall_time_sec > 0.0) ? (completed / wall_time_sec) : 0.0;
        if (completed > 0) {
            double dur_sec = (double)completed / (m_config.fps_num / (double)m_config.fps_den);
            m_stats.bitrate_mbps = (dur_sec > 0.0) ? ((m_stats.total_bitstream_bytes * 8.0) / dur_sec / 1000000.0) : 0.0;
            m_stats.decode_acquire_ms = (t_decode_total / completed) * 1000.0;
            m_stats.telemetry_lookup_ms = (t_telem_total / completed) * 1000.0;
            m_stats.hud_d2d_ms = (t_hud_total / completed) * 1000.0;
            m_stats.vp_composite_ms = (t_vp_total / completed) * 1000.0;
            m_stats.nvenc_submit_ms = (t_nvenc_total / completed) * 1000.0;
            m_stats.bitstream_handling_ms = (t_bs_total / completed) * 1000.0;
        }

        if (!latencies.empty()) {
            double sum = 0.0;
            double max_v = 0.0;
            for (double l : latencies) {
                sum += l;
                if (l > max_v) max_v = l;
            }
            m_stats.avg_latency_ms = sum / latencies.size();
            m_stats.median_latency_ms = CalcPercentile(latencies, 50.0);
            m_stats.p95_latency_ms = CalcPercentile(latencies, 95.0);
            m_stats.p99_latency_ms = CalcPercentile(latencies, 99.0);
            m_stats.max_latency_ms = max_v;
        }

        m_stats.ram_end_bytes = QueryRam();
        QueryVram(m_stats.vram_budget_bytes, m_stats.vram_usage_bytes);
        m_stats.clip_switch_ms = m_clip_switch_ms;

        m_progress.is_active = 0;
        m_progress.is_finished = 1;
        m_progress.completed_frames = completed;
        m_progress.elapsed_sec = wall_time_sec;
        m_progress.current_fps = m_stats.throughput_fps;
    }

    if (IsStage8L4C2MfLogEnabled()) {
        FILE* file = fopen("scratch/stage8l4c2_logs/mf_media_types.txt", "a");
        if (file) {
            fprintf(file, "native_completed_frames=%u requested_frames=%u result=%s\n",
                    completed, frame_count, completed == frame_count ? "PASS" : "FAIL");
            fclose(file);
        }
    }

    if (pTimelineFile) {
        fclose(pTimelineFile);
        pTimelineFile = nullptr;
    }
    if (pRingTransitionFile) {
        fclose(pRingTransitionFile);
        pRingTransitionFile = nullptr;
    }
    if (pRingAuditFile) {
        fclose(pRingAuditFile);
        pRingAuditFile = nullptr;
    }
    if (m_pSlot0File) {
        fclose(m_pSlot0File);
        m_pSlot0File = nullptr;
    }

    m_lifecycle_collecting = false;

    m_is_active = false;
    m_is_finished = true;
}

void D3D11NvencPipeline::GetProgress(ScHProgressInfo& out_progress) {
    std::lock_guard<std::mutex> lock(m_progress_mutex);
    out_progress = m_progress;
}

void D3D11NvencPipeline::GetStats(ScHPipelineStats& out_stats) {
    std::lock_guard<std::mutex> lock(m_progress_mutex);
    out_stats = m_stats;
}

void D3D11NvencPipeline::CloseVideo() {
    CloseDecoder();
}

void D3D11NvencPipeline::Destroy() {
    if (m_is_active) {
        Cancel();
    }
    if (m_worker_thread.joinable()) {
        if (std::this_thread::get_id() != m_worker_thread.get_id()) {
            m_worker_thread.join();
        }
    }

    EndNvencSession();
    CloseDecoder();

    for (auto* pView : m_ring_vp_out_views) SafeRelease(pView);
    for (auto* pTex : m_ring_nv12_textures) SafeRelease(pTex);
    for (auto* pInView : m_ring_vp_in_view_huds) SafeRelease(pInView);
    for (auto* pTarget : m_ring_d2d_bitmap_targets) SafeRelease(pTarget);
    for (auto* pTex : m_ring_hud_textures) SafeRelease(pTex);
    for (auto* pTex : m_ring_hud_resolved_textures) SafeRelease(pTex);
    for (auto* pQuery : m_ring_hud_queries) SafeRelease(pQuery);
    for (auto* pQuery : m_ring_vp_queries) SafeRelease(pQuery);
    m_ring_vp_out_views.clear();
    m_ring_nv12_textures.clear();
    m_ring_vp_in_view_huds.clear();
    m_ring_d2d_bitmap_targets.clear();
    m_ring_hud_textures.clear();
    m_ring_hud_resolved_textures.clear();
    m_ring_hud_queries.clear();
    m_ring_vp_queries.clear();
    m_pHudTexture = nullptr;
    SafeRelease(m_pStagingHudTex);
    SafeRelease(m_pHudSyncStagingTex);
    ReleaseUnpremultiplyResources();
    ReleaseColorCompositeResources();

    ReleasePreviewTap();

    SafeRelease(m_pVP);
    SafeRelease(m_pVPEnum);
    SafeRelease(m_pVideoContext1);
    SafeRelease(m_pVideoContext);
    SafeRelease(m_pVideoDevice);

    SafeRelease(m_brush_white);
    SafeRelease(m_brush_text_muted);
    SafeRelease(m_brush_cyan);
    SafeRelease(m_brush_coral);
    SafeRelease(m_brush_card_bg);
    SafeRelease(m_brush_card_border);
    SafeRelease(m_brush_shadow_fx);

    SafeRelease(m_fmt_time);
    SafeRelease(m_fmt_speed_val);
    SafeRelease(m_fmt_speed_unit);
    SafeRelease(m_fmt_hr_val);
    SafeRelease(m_fmt_hr_unit);
    SafeRelease(m_fmt_label);

    for (auto& ind : m_indicators) {
        ind->DiscardDeviceResources();
    }
    m_indicators.clear();
    ReleaseWidgetFx();
    m_font_cache.Clear();
    m_icon_cache.Clear();

    SafeRelease(m_pDWriteFactory);
    SafeRelease(m_pD2DContext);
    SafeRelease(m_pD2DDevice);

    SafeRelease(m_pContext);
    SafeRelease(m_pDevice);
    SafeRelease(m_pAdapter3);
    SafeRelease(m_pAdapter);
    SafeRelease(m_pFactory);

    if (m_hNvencDll) {
        FreeLibrary(m_hNvencDll);
        m_hNvencDll = nullptr;
    }



    m_configured = false;
    m_video_opened = false;
}

void D3D11NvencPipeline::QueryVram(uint64_t& out_budget, uint64_t& out_usage) {
    out_budget = 0;
    out_usage = 0;
    if (m_pAdapter3) {
        DXGI_QUERY_VIDEO_MEMORY_INFO memInfo{};
        HRESULT hr = m_pAdapter3->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &memInfo);
        if (SUCCEEDED(hr)) {
            out_budget = memInfo.Budget;
            out_usage = memInfo.CurrentUsage;
        }
    }
}

uint64_t D3D11NvencPipeline::QueryRam() {
    PROCESS_MEMORY_COUNTERS pmc{};
    if (GetProcessMemoryInfo(GetCurrentProcess(), &pmc, sizeof(pmc))) {
        return pmc.WorkingSetSize;
    }
    return 0;
}



void D3D11NvencPipeline::GetCompressionStats(ScHCompressionStats& out_stats) {
    std::lock_guard<std::mutex> lock(m_compression_mutex);
    uint32_t N = m_compression_stats.frames_analyzed;
    if (N > 0) {
        m_compression_stats.mean_qp = (double)m_qp_sum / (double)N;
        m_compression_stats.mean_bytes_per_frame = (double)m_compression_stats.total_encoded_bytes / (double)N;

        double fps = (m_config.fps_den > 0) ? ((double)m_config.fps_num / (double)m_config.fps_den) : 30.0;
        m_compression_stats.average_bitrate_mbps = (m_compression_stats.mean_bytes_per_frame * 8.0 * fps) / 1000000.0;

        if (m_compression_stats.i_frame_count > 0) {
            m_compression_stats.i_frame_mean_qp = (double)m_i_qp_sum / (double)m_compression_stats.i_frame_count;
        } else {
            m_compression_stats.i_frame_mean_qp = 0.0;
        }

        if (m_compression_stats.p_frame_count > 0) {
            m_compression_stats.p_frame_mean_qp = (double)m_p_qp_sum / (double)m_compression_stats.p_frame_count;
        } else {
            m_compression_stats.p_frame_mean_qp = 0.0;
        }

        if (m_compression_stats.b_frame_count > 0) {
            m_compression_stats.b_frame_mean_qp = (double)m_b_qp_sum / (double)m_compression_stats.b_frame_count;
        } else {
            m_compression_stats.b_frame_mean_qp = 0.0;
        }

        auto compute_percentile = [&](double pct) -> double {
            uint64_t target = (uint64_t)std::ceil(pct * (double)N);
            if (target < 1) target = 1;
            if (target > N) target = N;
            uint64_t accum = 0;
            for (int q = 0; q < 256; ++q) {
                accum += m_compression_stats.qp_histogram[q];
                if (accum >= target) {
                    return (double)q;
                }
            }
            return (double)m_compression_stats.max_qp;
        };

        m_compression_stats.p10_qp = compute_percentile(0.10);
        m_compression_stats.p50_qp = compute_percentile(0.50);
        m_compression_stats.median_qp = m_compression_stats.p50_qp;
        m_compression_stats.p90_qp = compute_percentile(0.90);
        m_compression_stats.p95_qp = compute_percentile(0.95);
    }
    out_stats = m_compression_stats;
}

bool D3D11NvencPipeline::ExportCompressionCsv(const wchar_t* csv_path) {
    if (!csv_path || csv_path[0] == L'\0') return false;
    std::lock_guard<std::mutex> lock(m_compression_mutex);
    if (m_compression_samples.empty()) return false;

    FILE* fp = _wfopen(csv_path, L"w");
    if (!fp) return false;

    fprintf(fp, "frame_idx,timestamp,frame_type,avg_qp,encoded_bytes\n");
    for (const auto& s : m_compression_samples) {
        fprintf(fp, "%u,%.3f,%c,%u,%u\n",
            s.frame_index,
            s.timestamp_sec,
            s.frame_type,
            (uint32_t)s.qp,
            s.encoded_bytes);
    }
    fclose(fp);
    return true;
}

void D3D11NvencPipeline::ReleasePreviewTap() {
    for (auto* pView : m_ring_preview_in_views) SafeRelease(pView);
    m_ring_preview_in_views.clear();

    for (int i = 0; i < 2; ++i) {
        SafeRelease(m_preview_output_view[i]);
        SafeRelease(m_preview_output_tex[i]);
        SafeRelease(m_preview_staging_tex[i]);
        SafeRelease(m_preview_query[i]);
    }

    SafeRelease(m_pPreviewVP);
    SafeRelease(m_pPreviewVPEnum);

    {
        std::lock_guard<std::mutex> lock(m_preview_mutex);
        m_preview_ram_buffer.clear();
        m_preview_has_new_frame = false;
        m_preview_ready_frame_idx = 0;
        m_preview_ready_pts = 0.0;
    }

    m_preview_tap_enabled = false;
    m_preview_capture_in_flight = false;
    m_preview_in_flight_slot = 0;
    m_preview_next_slot = 0;
}

bool D3D11NvencPipeline::ConfigurePreviewTap(uint32_t width, uint32_t height, double target_fps) {
    if (m_is_active) return false;
    ReleasePreviewTap();

    m_preview_tap_width = (width > 0) ? width : 960;
    m_preview_tap_height = (height > 0) ? height : 540;
    m_preview_interval_sec = (target_fps > 0.0) ? (1.0 / target_fps) : 0.125;
    m_preview_last_submit_time = 0.0;

    if (!m_pDevice || !m_pVideoDevice) {
        m_preview_tap_enabled = true;
        return true;
    }

    // 1. Create Preview VideoProcessor Enumerator & Processor
    D3D11_VIDEO_PROCESSOR_CONTENT_DESC previewVpDesc{};
    previewVpDesc.InputFrameFormat = D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
    previewVpDesc.InputFrameRate.Numerator = (m_config.fps_num > 0) ? m_config.fps_num : 60;
    previewVpDesc.InputFrameRate.Denominator = (m_config.fps_den > 0) ? m_config.fps_den : 1;
    previewVpDesc.InputWidth = (m_config.width > 0) ? m_config.width : 3840;
    previewVpDesc.InputHeight = (m_config.height > 0) ? m_config.height : 2160;
    previewVpDesc.OutputFrameRate.Numerator = previewVpDesc.InputFrameRate.Numerator;
    previewVpDesc.OutputFrameRate.Denominator = previewVpDesc.InputFrameRate.Denominator;
    previewVpDesc.OutputWidth = m_preview_tap_width;
    previewVpDesc.OutputHeight = m_preview_tap_height;
    previewVpDesc.Usage = D3D11_VIDEO_USAGE_PLAYBACK_NORMAL;

    HRESULT hr = m_pVideoDevice->CreateVideoProcessorEnumerator(&previewVpDesc, &m_pPreviewVPEnum);
    if (FAILED(hr)) {
        printf("[PREVIEW ERROR] Failed to create preview VP enumerator: 0x%08X\n", (unsigned int)hr);
        fflush(stdout);
        ReleasePreviewTap();
        return false;
    }

    hr = m_pVideoDevice->CreateVideoProcessor(m_pPreviewVPEnum, 0, &m_pPreviewVP);
    if (FAILED(hr)) {
        printf("[PREVIEW ERROR] Failed to create preview VideoProcessor: 0x%08X\n", (unsigned int)hr);
        fflush(stdout);
        ReleasePreviewTap();
        return false;
    }

    RECT srcRect = { 0, 0, (LONG)m_config.width, (LONG)m_config.height };
    RECT dstRect = { 0, 0, (LONG)m_preview_tap_width, (LONG)m_preview_tap_height };
    m_pVideoContext->VideoProcessorSetStreamSourceRect(m_pPreviewVP, 0, TRUE, &srcRect);
    m_pVideoContext->VideoProcessorSetStreamDestRect(m_pPreviewVP, 0, TRUE, &dstRect);
    m_pVideoContext->VideoProcessorSetOutputTargetRect(m_pPreviewVP, TRUE, &dstRect);
    ApplyPreviewColorSpaces();

    // 2. Create double-buffered preview render targets & staging textures & queries
    D3D11_TEXTURE2D_DESC outDesc{};
    outDesc.Width = m_preview_tap_width;
    outDesc.Height = m_preview_tap_height;
    outDesc.MipLevels = 1;
    outDesc.ArraySize = 1;
    outDesc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    outDesc.SampleDesc.Count = 1;
    outDesc.SampleDesc.Quality = 0;
    outDesc.Usage = D3D11_USAGE_DEFAULT;
    outDesc.BindFlags = D3D11_BIND_RENDER_TARGET;

    D3D11_TEXTURE2D_DESC stgDesc{};
    stgDesc.Width = m_preview_tap_width;
    stgDesc.Height = m_preview_tap_height;
    stgDesc.MipLevels = 1;
    stgDesc.ArraySize = 1;
    stgDesc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    stgDesc.SampleDesc.Count = 1;
    stgDesc.SampleDesc.Quality = 0;
    stgDesc.Usage = D3D11_USAGE_STAGING;
    stgDesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    stgDesc.BindFlags = 0;

    D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC vpOutViewDesc{};
    vpOutViewDesc.ViewDimension = D3D11_VPOV_DIMENSION_TEXTURE2D;
    vpOutViewDesc.Texture2D.MipSlice = 0;

    D3D11_QUERY_DESC qDesc{};
    qDesc.Query = D3D11_QUERY_EVENT;

    for (int i = 0; i < 2; ++i) {
        hr = m_pDevice->CreateTexture2D(&outDesc, nullptr, &m_preview_output_tex[i]);
        if (FAILED(hr)) { ReleasePreviewTap(); return false; }

        hr = m_pVideoDevice->CreateVideoProcessorOutputView(m_preview_output_tex[i], m_pPreviewVPEnum, &vpOutViewDesc, &m_preview_output_view[i]);
        if (FAILED(hr)) { ReleasePreviewTap(); return false; }

        hr = m_pDevice->CreateTexture2D(&stgDesc, nullptr, &m_preview_staging_tex[i]);
        if (FAILED(hr)) { ReleasePreviewTap(); return false; }

        hr = m_pDevice->CreateQuery(&qDesc, &m_preview_query[i]);
        if (FAILED(hr)) { ReleasePreviewTap(); return false; }
    }

    // 3. Create input views for ring NV12 textures if they already exist
    if (!m_ring_nv12_textures.empty()) {
        D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC inDesc{};
        inDesc.FourCC = 0;
        inDesc.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
        inDesc.Texture2D.MipSlice = 0;
        inDesc.Texture2D.ArraySlice = 0;

        for (size_t i = 0; i < m_ring_nv12_textures.size(); ++i) {
            ID3D11VideoProcessorInputView* pInView = nullptr;
            hr = m_pVideoDevice->CreateVideoProcessorInputView(m_ring_nv12_textures[i], m_pPreviewVPEnum, &inDesc, &pInView);
            if (SUCCEEDED(hr) && pInView) {
                m_ring_preview_in_views.push_back(pInView);
            }
        }
    }

    {
        std::lock_guard<std::mutex> lock(m_preview_mutex);
        m_preview_ram_buffer.assign((size_t)m_preview_tap_width * 4 * m_preview_tap_height, 0);
        m_preview_has_new_frame = false;
    }

    m_preview_tap_enabled = true;
    printf("[PREVIEW CONFIG %p] Configured native preview tap: %ux%u @ %.1f FPS (interval %.3f s)\n",
           this, m_preview_tap_width, m_preview_tap_height, (m_preview_interval_sec > 0.0) ? (1.0 / m_preview_interval_sec) : 0.0, m_preview_interval_sec);
    fflush(stdout);
    return true;
}

bool D3D11NvencPipeline::PollPreviewFrame(uint8_t* out_bgra, uint32_t buffer_size, uint32_t* out_width, uint32_t* out_height, uint32_t* out_frame_idx, double* out_pts) {
    if (!out_bgra || !out_width || !out_height || !out_frame_idx || !out_pts) return false;
    std::lock_guard<std::mutex> lock(m_preview_mutex);
    if (!m_preview_has_new_frame || m_preview_ram_buffer.empty()) {
        return false;
    }
    size_t required_size = (size_t)m_preview_tap_width * 4 * m_preview_tap_height;
    if (buffer_size < required_size) {
        return false;
    }
    memcpy(out_bgra, m_preview_ram_buffer.data(), required_size);
    *out_width = m_preview_tap_width;
    *out_height = m_preview_tap_height;
    *out_frame_idx = m_preview_ready_frame_idx;
    *out_pts = m_preview_ready_pts;
    m_preview_has_new_frame = false;
    return true;
}



void D3D11NvencPipeline::ReleaseWidgetFx() {
    for (auto& kv : m_widget_fx) {
        for (ID2D1Effect* e : kv.second.effects) {
            if (e) e->Release();
        }
        if (kv.second.pBitmap) kv.second.pBitmap->Release();
        if (kv.second.pLayer) kv.second.pLayer->Release();
    }
    m_widget_fx.clear();
}

// Widget shadow trail matching the CPU reference. The widget is rendered once
// into an offscreen bitmap (upright HUD coordinates); each trail step draws that
// bitmap's alpha (blurred for gauges) in black with MAX blending inside a layer
// whose opacity is the shadow opacity; the bitmap is then drawn 1:1 on top.
void D3D11NvencPipeline::RenderIndicatorWithFx(IndicatorBase* ind, const ScHFrameState& state) {
    ID2D1DeviceContext* dc = m_pD2DContext;
    WidgetShadowFx& fx = m_widget_fx[ind->GetKey()];
    D2D1_MATRIX_3X2_F prior;
    dc->GetTransform(&prior);

    if (!fx.has_bounds) {
        // One-off extent probe; values only move inside the widget, keep a margin.
        ID2D1CommandList* pProbe = nullptr;
        if (m_hud_profile_enabled) { ++m_hud_profile[ind->GetKey()].fx_resources; NoteHudResource(); }
        if (SUCCEEDED(dc->CreateCommandList(&pProbe))) {
            ID2D1Image* pTarget = nullptr;
            dc->GetTarget(&pTarget);
            dc->SetTarget(pProbe);
            dc->SetTransform(D2D1::Matrix3x2F::Identity());
            ind->Render(dc, state);
            dc->SetTarget(pTarget);
            if (pTarget) pTarget->Release();
            dc->SetTransform(prior);
            D2D1_RECT_F b = {};
            if (SUCCEEDED(pProbe->Close()) && SUCCEEDED(dc->GetImageLocalBounds(pProbe, &b)) && b.right > b.left) {
                const float m = 96.0f;
                fx.bounds = D2D1::RectF(std::floor(std::max(0.0f, b.left - m)), std::floor(std::max(0.0f, b.top - m)),
                                        std::ceil(std::min((float)m_config.width, b.right + m)),
                                        std::ceil(std::min((float)m_config.height, b.bottom + m)));
                fx.has_bounds = true;
            }
            pProbe->Release();
        }
        if (!fx.has_bounds) {
            ind->Render(dc, state);
            return;
        }
    }
    const UINT32 bw = (UINT32)(fx.bounds.right - fx.bounds.left);
    const UINT32 bh = (UINT32)(fx.bounds.bottom - fx.bounds.top);
    if (!fx.pBitmap) {
        D2D1_BITMAP_PROPERTIES1 bp = D2D1::BitmapProperties1(D2D1_BITMAP_OPTIONS_TARGET,
            D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED));
        if (m_hud_profile_enabled) { ++m_hud_profile[ind->GetKey()].fx_resources; NoteHudResource(); }
        if (FAILED(dc->CreateBitmap(D2D1::SizeU(bw, bh), nullptr, 0, &bp, &fx.pBitmap))) {
            fx.pBitmap = nullptr;
            ind->Render(dc, state);
            return;
        }
    }

    ID2D1Image* pTarget = nullptr;
    dc->GetTarget(&pTarget);
    dc->SetTarget(fx.pBitmap);
    dc->SetTransform(D2D1::Matrix3x2F::Identity());
    dc->Clear(D2D1::ColorF(0.0f, 0.0f, 0.0f, 0.0f));
    dc->SetTransform(D2D1::Matrix3x2F::Translation(-fx.bounds.left, -fx.bounds.top));
    ind->Render(dc, state);
    dc->SetTarget(pTarget);
    if (pTarget) pTarget->Release();
    dc->SetTransform(prior);

    const D2D1_RECT_F src = D2D1::RectF(0.0f, 0.0f, (float)bw, (float)bh);
    if (!fx.pLayer) {
        if (m_hud_profile_enabled) { ++m_hud_profile[ind->GetKey()].fx_resources; NoteHudResource(); }
        dc->CreateLayer(nullptr, &fx.pLayer);
    }
    if (fx.pLayer) {
        // Bound the layer to the shadow footprint: an infinite layer allocates a full-frame (4K) intermediate.
        float ex = 4.0f * fx.blur + 2.0f, mnx = 0.0f, mxx = 0.0f, mny = 0.0f, mxy = 0.0f;
        for (const auto& o : fx.offsets) {
            mnx = std::min(mnx, o.x); mxx = std::max(mxx, o.x);
            mny = std::min(mny, o.y); mxy = std::max(mxy, o.y);
        }
        D2D1_RECT_F lb = D2D1::RectF(fx.bounds.left + mnx - ex, fx.bounds.top + mny - ex,
                                     fx.bounds.right + mxx + ex, fx.bounds.bottom + mxy + ex);
        dc->PushLayer(D2D1::LayerParameters(lb, nullptr, D2D1_ANTIALIAS_MODE_PER_PRIMITIVE,
                                            D2D1::IdentityMatrix(), fx.opacity), fx.pLayer);
        dc->SetPrimitiveBlend((D2D1_PRIMITIVE_BLEND)4);  // D2D1_PRIMITIVE_BLEND_MAX (Windows 8.1+, missing in MinGW headers)
        if (fx.blur > 0.0f) {
            if (fx.effects.empty()) {
                for (size_t k = 0; k < fx.weights.size(); ++k) {
                    ID2D1Effect* e = nullptr;
                    if (m_hud_profile_enabled) { ++m_hud_profile[ind->GetKey()].fx_resources; NoteHudResource(); }
                    if (SUCCEEDED(dc->CreateEffect(CLSID_D2D1Shadow, &e))) {
                        e->SetValue(D2D1_SHADOW_PROP_BLUR_STANDARD_DEVIATION, fx.blur);
                        e->SetValue(D2D1_SHADOW_PROP_COLOR, D2D1::Vector4F(0.0f, 0.0f, 0.0f, std::max(0.0f, std::min(1.0f, fx.weights[k]))));
                    }
                    fx.effects.push_back(e);
                }
            }
            for (size_t k = 0; k < fx.effects.size(); ++k) {
                if (!fx.effects[k] || fx.weights[k] <= 0.0f) continue;
                fx.effects[k]->SetInput(0, fx.pBitmap);
                dc->DrawImage(fx.effects[k], D2D1::Point2F(fx.bounds.left + fx.offsets[k].x, fx.bounds.top + fx.offsets[k].y));
            }
        } else if (m_brush_shadow_fx || SUCCEEDED(dc->CreateSolidColorBrush(D2D1::ColorF(0, 0, 0, 1.0f), &m_brush_shadow_fx))) {
            D2D1_ANTIALIAS_MODE oldAa = dc->GetAntialiasMode();
            dc->SetAntialiasMode(D2D1_ANTIALIAS_MODE_ALIASED);   // required by FillOpacityMask
            for (size_t k = 0; k < fx.weights.size(); ++k) {
                if (fx.weights[k] <= 0.0f) continue;
                m_brush_shadow_fx->SetOpacity(std::min(1.0f, fx.weights[k]));
                D2D1_RECT_F dst = D2D1::RectF(fx.bounds.left + fx.offsets[k].x, fx.bounds.top + fx.offsets[k].y,
                                              fx.bounds.right + fx.offsets[k].x, fx.bounds.bottom + fx.offsets[k].y);
                dc->FillOpacityMask(fx.pBitmap, m_brush_shadow_fx, &dst, &src);
            }
            dc->SetAntialiasMode(oldAa);
        }
        dc->SetPrimitiveBlend(D2D1_PRIMITIVE_BLEND_SOURCE_OVER);
        dc->PopLayer();
    }
    D2D1_RECT_F dst = fx.bounds;
    dc->DrawBitmap(fx.pBitmap, &dst, 1.0f, D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR, &src);
    for (ID2D1Effect* e : fx.effects) {
        if (e) e->SetInput(0, nullptr);
    }
}


bool D3D11NvencPipeline::SetGaugeNeedleStyle(const char* indicator_key, float tip_width_px, float marker_radius_px, uint32_t marker_argb) {
    // Stored per key and applied when SetIndicators creates the gauge (same contract as the Generic DLL).
    GaugeNeedleStyle ns;
    ns.tip_w = tip_width_px > 0.0f ? tip_width_px : 0.0f;
    ns.marker_r = marker_radius_px > 0.0f ? marker_radius_px : 0.0f;
    ns.marker_argb = marker_argb;
    m_gauge_needle_styles[indicator_key] = ns;
    return true;
}


bool D3D11NvencPipeline::SetChartStatic(const char* indicator_key, const uint8_t* rgba, uint32_t width, uint32_t height, float x, float y) {
    ChartStatic cs;
    cs.rgba.assign(rgba, rgba + (size_t)width * height * 4);
    cs.w = width; cs.h = height; cs.x = x; cs.y = y;
    m_chart_statics[indicator_key] = cs;
    for (auto& ind : m_indicators) {
        if (ind->GetType() == SC_H_IND_CHART && ind->GetKey() == indicator_key)
            static_cast<ChartIndicator*>(ind.get())->SetStatic(rgba, width, height, x, y);
        else if (ind->GetType() == SC_H_IND_TEXT && ind->GetKey() == indicator_key)
            static_cast<TextIndicator*>(ind.get())->SetIcon(rgba, width, height, x, y);
        else if (ind->GetType() == SC_H_IND_TIME_DISPLAY && ind->GetKey() == indicator_key)
            static_cast<TimeDisplayIndicator*>(ind.get())->SetIcon(rgba, width, height);
    }
    return true;
}

// ---------------------------------------------------------------------------------------------
// P10.54J: premultiplied -> straight HUD conversion for the VideoProcessor composite
// ---------------------------------------------------------------------------------------------
namespace {
const char kUnpremulHlsl[] =
    "Texture2D<float4> src : register(t0);\n"
    "float4 VS(uint id : SV_VertexID) : SV_Position {\n"
    "  float2 uv = float2((id << 1) & 2, id & 2);\n"
    "  return float4(uv * float2(2.0, -2.0) + float2(-1.0, 1.0), 0.0, 1.0);\n"
    "}\n"
    "float4 PS(float4 pos : SV_Position) : SV_Target {\n"
    "  float4 c = src.Load(int3(pos.xy, 0));\n"
    "  if (c.a <= 0.0) return float4(0.0, 0.0, 0.0, 0.0);\n"
    "  return float4(saturate(c.rgb / c.a), c.a);\n"
    "}\n";

typedef HRESULT(WINAPI* PFN_D3DCOMPILE_P1054J)(LPCVOID, SIZE_T, LPCSTR, const D3D_SHADER_MACRO*, ID3DInclude*,
                                               LPCSTR, LPCSTR, UINT, UINT, ID3DBlob**, ID3DBlob**);
}  // namespace

void D3D11NvencPipeline::ReleaseUnpremultiplyResources() {
    for (auto* v : m_ring_hud_rtvs) SafeRelease(v);
    m_ring_hud_rtvs.clear();
    SafeRelease(m_pUnpremulScratchSRV);
    SafeRelease(m_pUnpremulScratch);
    SafeRelease(m_pUnpremulPS);
    SafeRelease(m_pUnpremulVS);
    m_unpremul_failed = false;
}

bool D3D11NvencPipeline::EnsureUnpremultiplyResources() {
    if (m_unpremul_failed) return false;
    if (m_pUnpremulVS && m_pUnpremulPS && m_pUnpremulScratchSRV && m_ring_hud_rtvs.size() == m_ring_hud_textures.size())
        return true;
    auto fail = [&](const char* what, HRESULT hr) {
        printf("[NV ALPHA] unpremultiply pass unavailable (%s, hr=0x%08X): legacy premultiplied composite\n", what, (unsigned)hr);
        fflush(stdout);
        m_unpremul_failed = true;
        return false;
    };
    if (!m_pDevice || !m_pContext || m_ring_hud_textures.empty()) return fail("no ring", E_FAIL);
    if (!m_pUnpremulVS || !m_pUnpremulPS) {
        // d3dcompiler_47.dll is part of Windows 10/11; loaded at run time so the DLL gains no import.
        HMODULE hc = LoadLibraryA("d3dcompiler_47.dll");
        PFN_D3DCOMPILE_P1054J compile = hc ? (PFN_D3DCOMPILE_P1054J)GetProcAddress(hc, "D3DCompile") : nullptr;
        if (!compile) return fail("d3dcompiler_47", E_FAIL);
        ID3DBlob* vs = nullptr; ID3DBlob* ps = nullptr; ID3DBlob* err = nullptr;
        HRESULT hr = compile(kUnpremulHlsl, sizeof(kUnpremulHlsl) - 1, "unpremul", nullptr, nullptr, "VS", "vs_4_0", 0, 0, &vs, &err);
        if (err) { err->Release(); err = nullptr; }
        if (FAILED(hr)) return fail("compile VS", hr);
        hr = compile(kUnpremulHlsl, sizeof(kUnpremulHlsl) - 1, "unpremul", nullptr, nullptr, "PS", "ps_4_0", 0, 0, &ps, &err);
        if (err) { err->Release(); err = nullptr; }
        if (FAILED(hr)) { vs->Release(); return fail("compile PS", hr); }
        hr = m_pDevice->CreateVertexShader(vs->GetBufferPointer(), vs->GetBufferSize(), nullptr, &m_pUnpremulVS);
        if (SUCCEEDED(hr)) hr = m_pDevice->CreatePixelShader(ps->GetBufferPointer(), ps->GetBufferSize(), nullptr, &m_pUnpremulPS);
        vs->Release(); ps->Release();
        if (FAILED(hr)) return fail("create shaders", hr);
    }
    if (!m_pUnpremulScratch) {
        D3D11_TEXTURE2D_DESC d{};
        m_ring_hud_textures[0]->GetDesc(&d);
        d.BindFlags = D3D11_BIND_SHADER_RESOURCE; d.MiscFlags = 0; d.CPUAccessFlags = 0; d.Usage = D3D11_USAGE_DEFAULT;
        HRESULT hr = m_pDevice->CreateTexture2D(&d, nullptr, &m_pUnpremulScratch);
        if (SUCCEEDED(hr)) hr = m_pDevice->CreateShaderResourceView(m_pUnpremulScratch, nullptr, &m_pUnpremulScratchSRV);
        if (FAILED(hr)) return fail("scratch texture", hr);
    }
    if (m_ring_hud_rtvs.size() != m_ring_hud_textures.size()) {
        for (auto* v : m_ring_hud_rtvs) SafeRelease(v);
        m_ring_hud_rtvs.clear();
        for (auto* t : m_ring_hud_textures) {
            ID3D11RenderTargetView* rtv = nullptr;
            HRESULT hr = m_pDevice->CreateRenderTargetView(t, nullptr, &rtv);
            if (FAILED(hr)) return fail("HUD RTV", hr);
            m_ring_hud_rtvs.push_back(rtv);
        }
    }
    return true;
}

// The HUD slot is cleared and fully redrawn by RenderHud() every frame, so it can be rewritten in place:
// copy -> scratch, then a full-screen pass writes straight colour back (alpha unchanged, a == 0 -> 0).
void D3D11NvencPipeline::UnpremultiplyHud(int slot) {
    if (slot < 0 || slot >= (int)m_ring_hud_textures.size() || !EnsureUnpremultiplyResources()) return;
    D3D11_TEXTURE2D_DESC d{};
    m_ring_hud_textures[slot]->GetDesc(&d);
    m_pContext->CopyResource(m_pUnpremulScratch, m_ring_hud_textures[slot]);
    m_pContext->IASetInputLayout(nullptr);
    m_pContext->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    m_pContext->VSSetShader(m_pUnpremulVS, nullptr, 0);
    m_pContext->PSSetShader(m_pUnpremulPS, nullptr, 0);
    ID3D11RenderTargetView* rtv = m_ring_hud_rtvs[slot];
    m_pContext->OMSetRenderTargets(1, &rtv, nullptr);
    m_pContext->PSSetShaderResources(0, 1, &m_pUnpremulScratchSRV);
    m_pContext->OMSetBlendState(nullptr, nullptr, 0xFFFFFFFF);
    m_pContext->OMSetDepthStencilState(nullptr, 0);
    m_pContext->RSSetState(nullptr);
    D3D11_VIEWPORT vp{ 0.0f, 0.0f, (float)d.Width, (float)d.Height, 0.0f, 1.0f };
    m_pContext->RSSetViewports(1, &vp);
    m_pContext->Draw(3, 0);
    ID3D11ShaderResourceView* nullSrv = nullptr;
    ID3D11RenderTargetView* nullRtv = nullptr;
    m_pContext->PSSetShaderResources(0, 1, &nullSrv);
    m_pContext->OMSetRenderTargets(1, &nullRtv, nullptr);
    m_pContext->VSSetShader(nullptr, nullptr, 0);
    m_pContext->PSSetShader(nullptr, nullptr, 0);
}

bool D3D11NvencPipeline::GetAdapterInfo(wchar_t* out_name, uint32_t name_chars, uint32_t* out_vendor_id, uint32_t* out_device_id, uint64_t* out_luid) const {
    if (!m_pAdapter) return false;
    if (out_name && name_chars) {
        wcsncpy_s(out_name, name_chars, m_adapter_desc.Description, _TRUNCATE);
    }
    if (out_vendor_id) *out_vendor_id = m_adapter_desc.VendorId;
    if (out_device_id) *out_device_id = m_adapter_desc.DeviceId;
    if (out_luid) *out_luid = ((uint64_t)(uint32_t)m_adapter_desc.AdapterLuid.HighPart << 32) | (uint64_t)m_adapter_desc.AdapterLuid.LowPart;
    return true;
}

bool D3D11NvencPipeline::DebugAlphaProbe(const float* alphas, uint32_t count, uint32_t bg_y10, int32_t unpremultiply, float* out) {
    if (!m_pDevice || !m_pD2DContext || !m_pVideoDevice || m_ring_hud_textures.empty() || m_ring_nv12_textures.empty()
        || m_ring_d2d_bitmap_targets.empty() || !alphas || !out || count == 0 || count > 16 || m_is_active) return false;
    const UINT W = m_config.width, H = m_config.height;
    if (W < 300 + count * 300 || H < 1000) return false;
    // 1. Known background: P010 frame with constant luma and neutral chroma (VP input, as decoded HLG video)
    std::vector<uint16_t> p010((size_t)W * H + (size_t)W * (H / 2));
    for (size_t i = 0; i < (size_t)W * H; ++i) p010[i] = (uint16_t)(bg_y10 << 6);
    for (size_t i = (size_t)W * H; i < p010.size(); ++i) p010[i] = (uint16_t)(512 << 6);
    D3D11_TEXTURE2D_DESC vd{};
    vd.Width = W; vd.Height = H; vd.MipLevels = 1; vd.ArraySize = 1; vd.Format = DXGI_FORMAT_P010;
    vd.SampleDesc.Count = 1; vd.Usage = D3D11_USAGE_DEFAULT; vd.BindFlags = 0;
    D3D11_SUBRESOURCE_DATA sd{ p010.data(), W * 2, 0 };
    ID3D11Texture2D* pVideo = nullptr;
    HRESULT hr = m_pDevice->CreateTexture2D(&vd, &sd, &pVideo);
    if (FAILED(hr)) { printf("[NV ALPHA PROBE] P010 texture failed 0x%08X\n", (unsigned)hr); return false; }
    D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC ivd{};
    ivd.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
    ID3D11VideoProcessorInputView* pIn = nullptr;
    hr = m_pVideoDevice->CreateVideoProcessorInputView(pVideo, m_pVPEnum, &ivd, &pIn);
    if (FAILED(hr)) { printf("[NV ALPHA PROBE] VP input view failed 0x%08X\n", (unsigned)hr); pVideo->Release(); return false; }

    // 2. Patches through the production D2D target (premultiplied): row 0 white, row 1 red, 200x200 each
    m_pD2DContext->SetTarget(m_ring_d2d_bitmap_targets[0]);
    m_pD2DContext->BeginDraw();
    m_pD2DContext->SetTransform(D2D1::Matrix3x2F::Identity());
    m_pD2DContext->Clear(D2D1::ColorF(0, 0, 0, 0));
    ID2D1SolidColorBrush* pB = nullptr;
    m_pD2DContext->CreateSolidColorBrush(D2D1::ColorF(1, 1, 1, 1), &pB);
    for (uint32_t k = 0; k < count && pB; ++k) {
        for (int row = 0; row < 2; ++row) {
            const float x = 200.0f + k * 300.0f, y = 300.0f + row * 400.0f;
            pB->SetColor(row == 0 ? D2D1::ColorF(1, 1, 1, alphas[k]) : D2D1::ColorF(1, 0, 0, alphas[k]));
            D2D1_RECT_F r = D2D1::RectF(x, y, x + 200.0f, y + 200.0f);
            m_pD2DContext->FillRectangle(&r, pB);
        }
    }
    if (pB) pB->Release();
    m_pD2DContext->EndDraw();
    m_pD2DContext->SetTarget(nullptr);
    m_pContext->Flush();

    auto readback = [&](ID3D11Texture2D* tex, std::vector<uint8_t>& dst, DXGI_FORMAT& fmt) -> UINT {
        D3D11_TEXTURE2D_DESC d{}; tex->GetDesc(&d);
        fmt = d.Format;
        d.Usage = D3D11_USAGE_STAGING; d.BindFlags = 0; d.CPUAccessFlags = D3D11_CPU_ACCESS_READ; d.MiscFlags = 0;
        ID3D11Texture2D* st = nullptr;
        if (FAILED(m_pDevice->CreateTexture2D(&d, nullptr, &st))) return 0;
        m_pContext->CopyResource(st, tex);
        D3D11_MAPPED_SUBRESOURCE m{};
        UINT pitch = 0;
        if (SUCCEEDED(m_pContext->Map(st, 0, D3D11_MAP_READ, 0, &m))) {
            pitch = m.RowPitch;
            const bool yuv = (d.Format == DXGI_FORMAT_P010 || d.Format == DXGI_FORMAT_NV12);
            const size_t bytes = yuv ? (size_t)m.RowPitch * d.Height * 3 / 2 : (size_t)m.RowPitch * d.Height;
            dst.assign((uint8_t*)m.pData, (uint8_t*)m.pData + bytes);
            m_pContext->Unmap(st, 0);
        }
        st->Release();
        return pitch;
    };
    DXGI_FORMAT f0 = DXGI_FORMAT_UNKNOWN, f1 = DXGI_FORMAT_UNKNOWN, fo = DXGI_FORMAT_UNKNOWN;
    std::vector<uint8_t> hudPre; const UINT hp = readback(m_ring_hud_textures[0], hudPre, f0);
    // 3. Production composite path for slot 0
    if (unpremultiply) UnpremultiplyHud(0);
    std::vector<uint8_t> hudIn; const UINT hi = readback(m_ring_hud_textures[0], hudIn, f1);
    const bool ok = Composite(pIn, 0, true);
    std::vector<uint8_t> yuv; const UINT yp = ok ? readback(m_ring_nv12_textures[0], yuv, fo) : 0;
    pIn->Release(); pVideo->Release();
    if (!ok || !hp || !hi || !yp) { printf("[NV ALPHA PROBE] composite=%d pitches %u %u %u\n", ok ? 1 : 0, hp, hi, yp); return false; }
    const bool p010_out = (fo == DXGI_FORMAT_P010);
    auto Y = [&](UINT x, UINT y) -> float {
        return p010_out ? (float)(*(const uint16_t*)&yuv[(size_t)y * yp + x * 2] >> 6) : (float)yuv[(size_t)y * yp + x];
    };
    auto UV = [&](UINT x, UINT y, int c) -> float {
        const size_t base = (size_t)yp * H + (size_t)(y / 2) * yp;
        return p010_out ? (float)(*(const uint16_t*)&yuv[base + (x / 2) * 4 + c * 2] >> 6) : (float)yuv[base + (x / 2) * 2 + c];
    };
    out[0] = Y(60, 60); out[1] = UV(60, 60, 0); out[2] = UV(60, 60, 1);
    size_t o = 3;
    for (uint32_t k = 0; k < count; ++k) {
        for (int row = 0; row < 2; ++row) {
            const UINT x = 300 + k * 300, y = 400 + row * 400;
            for (int c = 0; c < 4; ++c) out[o++] = hudPre[(size_t)y * hp + x * 4 + c];
            for (int c = 0; c < 4; ++c) out[o++] = hudIn[(size_t)y * hi + x * 4 + c];
            out[o++] = Y(x, y); out[o++] = UV(x, y, 0); out[o++] = UV(x, y, 1);
        }
    }
    printf("[NV ALPHA PROBE] ok count=%u unpremultiply=%d output=%s\n", count, (int)unpremultiply, p010_out ? "P010" : "NV12");
    fflush(stdout);
    return true;
}

// ---------------------------------------------------------------------------------------------
// P10.54L2: explicit colour signal. Depth (decode NV12/P010, output NV12/P010), matrix, transfer, primaries
// and range are independent. The NVIDIA D3D11 VideoProcessor has no BT.2020 YCbCr output (only BT.601/709,
// CheckVideoProcessorFormatConversion on RTX 5070 Ti), truncates 10 -> 8 bit and biases chroma by ~0.5 code, so
// the explicit path composites with a shader instead: the decoder frame is copied (codes unchanged), luma and
// chroma passes blend the premultiplied D2D HUD converted with the matrix of the signal (BT.709 or BT.2020 NCL,
// as Generic D3D11) in the range of the signal, round to the output depth (10 -> 8: code/4 limited,
// code*255/1023 full) and write the ring output planes. Transfer and primaries are only signalled (VUI /
// AV1 sequence header): no tone mapping is performed anywhere.
// ---------------------------------------------------------------------------------------------
namespace {
// Preview-tap VideoProcessor decode of the composited output (BT.709 matrix: the VP has no BT.2020 full input).
DXGI_COLOR_SPACE_TYPE PreviewYuvSpace(const ScHColorConfig& c) {
    return c.full_range ? DXGI_COLOR_SPACE_YCBCR_FULL_G22_LEFT_P709 : DXGI_COLOR_SPACE_YCBCR_STUDIO_G22_LEFT_P709;
}
const char* SignalName(uint32_t s) {
    return s == SC_H_NV_COLOR_SIGNAL_SDR_BT709 ? "SDR/BT.709" : (s == SC_H_NV_COLOR_SIGNAL_HLG_BT2020 ? "HLG/BT.2020" : "none");
}

const char kColorCompositeHlsl[] =
    "cbuffer P : register(b0) {\n"
    "  float4 kY;   // Kr, Kg, Kb, hud_enabled\n"
    "  float4 kCb;  // Cb' = dot(kCb.xyz, rgb)\n"
    "  float4 kCr;  // Cr' = dot(kCr.xyz, rgb)\n"
    "  float4 rng;  // y_off, y_span, c_mid, c_span (output code units)\n"
    "  float4 io;   // in unorm->code, out code->unorm, out max code,\n"
    "               // depth mode: 0 same, 1 limited 10->8, 2 full 10->8, 3 limited 8->10, 4 full 8->10\n"
    "};\n"
    "Texture2D<float>  VidY  : register(t0);\n"
    "Texture2D<float2> VidUV : register(t1);\n"
    "Texture2D<float4> Hud   : register(t2);\n"
    "float4 VS(uint id : SV_VertexID) : SV_Position {\n"
    "  float2 uv = float2((id << 1) & 2, id & 2);\n"
    "  return float4(uv * float2(2.0, -2.0) + float2(-1.0, 1.0), 0.0, 1.0);\n"
    "}\n"
    "float in_code(float v) { return round(v * io.x); }\n"
    "float conv_y(float c) {\n"
    "  if (io.w < 0.5) return c;\n"
    "  if (io.w < 1.5) return c * 0.25;\n"
    "  if (io.w < 2.5) return c * (255.0 / 1023.0);\n"
    "  if (io.w < 3.5) return c * 4.0;\n"
    "  return c * (1023.0 / 255.0);\n"
    "}\n"
    "float conv_c(float c) {\n"
    "  if (io.w < 0.5) return c;\n"
    "  if (io.w < 1.5) return c * 0.25;\n"
    "  if (io.w < 2.5) return (c - 512.0) * (255.0 / 1023.0) + 128.0;\n"
    "  if (io.w < 3.5) return c * 4.0;\n"
    "  return (c - 128.0) * (1023.0 / 255.0) + 512.0;\n"
    "}\n"
    "// Round half up (10 -> 8 limited: (code + 2) >> 2), deterministic across GPUs.\n"
    "float store(float code) { return clamp(floor(code + 0.5), 0.0, io.z) * io.y; }\n"
    "float PSY(float4 pos : SV_Position) : SV_Target {\n"
    "  int2 p = int2(pos.xy);\n"
    "  float v = conv_y(in_code(VidY.Load(int3(p, 0))));\n"
    "  if (kY.w > 0.5) {\n"
    "    float4 h = Hud.Load(int3(p, 0));\n"
    "    v = h.a * rng.x + rng.y * dot(kY.xyz, h.rgb) + (1.0 - h.a) * v;\n"
    "  }\n"
    "  return store(v);\n"
    "}\n"
    "float2 PSUV(float4 pos : SV_Position) : SV_Target {\n"
    "  int2 c = int2(pos.xy);\n"
    "  float2 s = VidUV.Load(int3(c, 0));\n"
    "  float2 v = float2(conv_c(in_code(s.x)), conv_c(in_code(s.y)));\n"
    "  if (kY.w > 0.5) {\n"
    "    int2 p = c * 2;\n"
    "    float4 h = 0.25 * (Hud.Load(int3(p, 0)) + Hud.Load(int3(p + int2(1, 0), 0)) +\n"
    "                       Hud.Load(int3(p + int2(0, 1), 0)) + Hud.Load(int3(p + int2(1, 1), 0)));\n"
    "    float2 hc = float2(h.a * rng.z + rng.w * dot(kCb.xyz, h.rgb), h.a * rng.z + rng.w * dot(kCr.xyz, h.rgb));\n"
    "    v = hc + (1.0 - h.a) * v;\n"
    "  }\n"
    "  return float2(store(v.x), store(v.y));\n"
    "}\n";

struct ColorCompositeParams {
    float kY[4], kCb[4], kCr[4], rng[4], io[4];
};

typedef HRESULT(WINAPI* PFN_D3DCOMPILE_P1054L2)(LPCVOID, SIZE_T, LPCSTR, const D3D_SHADER_MACRO*, ID3DInclude*,
                                                LPCSTR, LPCSTR, UINT, UINT, ID3DBlob**, ID3DBlob**);
}  // namespace

DXGI_FORMAT D3D11NvencPipeline::DecodeFormat() const {
    return (m_color_explicit && m_color.source_bit_depth == 8) ? DXGI_FORMAT_NV12 : DXGI_FORMAT_P010;
}

bool D3D11NvencPipeline::SetColorConfig(const ScHColorConfig& c) {
    auto reject = [&](const char* why) {
        printf("[NV COLOR ERROR] set_color_config rejected: %s\n", why);
        fflush(stdout);
        return false;
    };
    if (m_is_active) return reject("export running");
    if (m_configured) return reject("call before sc_h_nvenc_configure");
    if (c.struct_size < sizeof(ScHColorConfig)) return reject("struct_size");
    if (c.signal != SC_H_NV_COLOR_SIGNAL_SDR_BT709 && c.signal != SC_H_NV_COLOR_SIGNAL_HLG_BT2020) return reject("signal");
    if (c.full_range > 1) return reject("full_range");
    if (c.source_bit_depth != 8 && c.source_bit_depth != 10) return reject("source_bit_depth");
    if (c.signal == SC_H_NV_COLOR_SIGNAL_HLG_BT2020 && c.source_bit_depth != 10) return reject("HLG requires a 10-bit source");
    for (uint32_t r : c.reserved) if (r != 0) return reject("reserved fields must be 0");
    m_color = c;
    m_color.struct_size = sizeof(ScHColorConfig);
    m_color_explicit = true;
    return true;
}

bool D3D11NvencPipeline::ValidateColorSetup() {
    ScHColorInfo info{};
    info.struct_size = sizeof(ScHColorInfo);
    info.codec = m_config.encoder_config.codec;
    info.output_bit_depth = m_config.bit_depth;
    info.output_format = (uint32_t)OutputFormat();
    const bool av1 = (m_config.encoder_config.codec == SC_H_CODEC_AV1);
    if (!m_color_explicit) {
        // Legacy (pre-P10.54L2 callers): unchanged behaviour, reported as it is.
        info.source_bit_depth = 10;
        info.decode_format = (uint32_t)DXGI_FORMAT_P010;
        info.vp_color_space_video = info.vp_color_space_hud = info.vp_color_space_output = 0xFFFFFFFFu;
        if (av1 || m_config.bit_depth == 10) {
            info.signal = SC_H_NV_COLOR_SIGNAL_HLG_BT2020;
            info.full_range = info.vui_full_range = 1;
            info.vui_primaries = NV_ENC_VUI_COLOR_PRIMARIES_BT2020;
            info.vui_transfer = NV_ENC_VUI_TRANSFER_CHARACTERISTIC_ARIB_STD_B67;
            info.vui_matrix = NV_ENC_VUI_MATRIX_COEFFS_BT2020_NCL;
        }
        m_color_info = info;
        return true;
    }
    const bool hlg = (m_color.signal == SC_H_NV_COLOR_SIGNAL_HLG_BT2020);
    if (m_config.bit_depth != 8 && m_config.bit_depth != 10) {
        printf("[NV COLOR ERROR] unsupported output bit depth %u\n", m_config.bit_depth);
        fflush(stdout);
        return false;
    }
    if (hlg && m_config.bit_depth != 10) {
        // No tone mapping exists in this pipeline: HLG -> 8-bit SDR would only relabel HDR codes.
        printf("[NV COLOR ERROR] HLG source requires 10-bit output (HDR->SDR tone mapping is not implemented)\n");
        fflush(stdout);
        return false;
    }
    info.explicit_config = 1;
    info.signal = m_color.signal;
    info.full_range = m_color.full_range;
    info.source_bit_depth = m_color.source_bit_depth;
    info.decode_format = (uint32_t)DecodeFormat();
    info.compositor = 1;   // shader composite (the VideoProcessor is used only for the preview tap)
    info.vp_color_space_video = (uint32_t)PreviewYuvSpace(m_color);
    info.vp_color_space_hud = 0xFFFFFFFFu;
    info.vp_color_space_output = (uint32_t)DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P709;
    info.vui_full_range = m_color.full_range;
    info.vui_primaries = hlg ? NV_ENC_VUI_COLOR_PRIMARIES_BT2020 : NV_ENC_VUI_COLOR_PRIMARIES_BT709;
    info.vui_transfer = hlg ? NV_ENC_VUI_TRANSFER_CHARACTERISTIC_ARIB_STD_B67 : NV_ENC_VUI_TRANSFER_CHARACTERISTIC_BT709;
    info.vui_matrix = hlg ? NV_ENC_VUI_MATRIX_COEFFS_BT2020_NCL : NV_ENC_VUI_MATRIX_COEFFS_BT709;
    m_color_info = info;
    printf("[NV COLOR] explicit signal=%s range=%s source=%u-bit decode=%s output=%s (%u-bit) codec=%s vui=%u/%u/%u full=%u\n",
           SignalName(info.signal), info.full_range ? "full" : "limited", info.source_bit_depth,
           info.decode_format == (uint32_t)DXGI_FORMAT_NV12 ? "NV12" : "P010",
           info.output_format == (uint32_t)DXGI_FORMAT_NV12 ? "NV12" : "P010", info.output_bit_depth,
           av1 ? "AV1" : "HEVC", info.vui_primaries, info.vui_transfer, info.vui_matrix, info.vui_full_range);
    fflush(stdout);
    return true;
}

void D3D11NvencPipeline::ApplyPreviewColorSpaces() {
    if (!m_color_explicit || !m_pVideoContext1 || !m_pPreviewVP) return;
    // Preview tap reads the composited output with the range of the signal (BT.709 matrix, no tone mapping).
    m_pVideoContext1->VideoProcessorSetStreamColorSpace1(m_pPreviewVP, 0, PreviewYuvSpace(m_color));
    m_pVideoContext1->VideoProcessorSetOutputColorSpace1(m_pPreviewVP, DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P709);
}

void D3D11NvencPipeline::ReleaseColorCompositeResources() {
    for (auto* v : m_cc_hud_srvs) SafeRelease(v);
    for (auto* v : m_cc_out_rtv_y) SafeRelease(v);
    for (auto* v : m_cc_out_rtv_uv) SafeRelease(v);
    m_cc_hud_srvs.clear();
    m_cc_out_rtv_y.clear();
    m_cc_out_rtv_uv.clear();
    SafeRelease(m_pCcVideoY);
    SafeRelease(m_pCcVideoUV);
    SafeRelease(m_pCcVideo);
    SafeRelease(m_pCcParamsHud);
    SafeRelease(m_pCcParamsNoHud);
    SafeRelease(m_pCcPSY);
    SafeRelease(m_pCcPSUV);
    SafeRelease(m_pCcVS);
    m_cc_failed = false;
    m_cc_logged_source = false;
}

bool D3D11NvencPipeline::EnsureColorCompositeResources() {
    if (m_cc_failed) return false;
    if (m_pCcVS && m_pCcVideo && m_cc_out_rtv_uv.size() == m_ring_nv12_textures.size() &&
        m_cc_hud_srvs.size() == m_ring_hud_textures.size()) return true;
    auto fail = [&](const char* what, HRESULT hr) {
        printf("[NV COLOR ERROR] shader composite unavailable (%s, hr=0x%08X)\n", what, (unsigned)hr);
        fflush(stdout);
        m_cc_failed = true;
        return false;
    };
    if (!m_pDevice || !m_pContext || m_ring_nv12_textures.empty() || m_ring_hud_textures.empty()) return fail("no ring", E_FAIL);
    HRESULT hr = S_OK;
    if (!m_pCcVS) {
        HMODULE hc = LoadLibraryA("d3dcompiler_47.dll");   // part of Windows 10/11, no import added
        PFN_D3DCOMPILE_P1054L2 compile = hc ? (PFN_D3DCOMPILE_P1054L2)GetProcAddress(hc, "D3DCompile") : nullptr;
        if (!compile) return fail("d3dcompiler_47", E_FAIL);
        const char* entries[3] = { "VS", "PSY", "PSUV" };
        const char* targets[3] = { "vs_4_0", "ps_4_0", "ps_4_0" };
        ID3DBlob* blobs[3] = {};
        for (int k = 0; k < 3; ++k) {
            ID3DBlob* err = nullptr;
            hr = compile(kColorCompositeHlsl, sizeof(kColorCompositeHlsl) - 1, "p1054l2_color", nullptr, nullptr,
                         entries[k], targets[k], D3DCOMPILE_OPTIMIZATION_LEVEL3, 0, &blobs[k], &err);
            if (err) {
                if (FAILED(hr)) printf("[NV COLOR ERROR] %s: %s\n", entries[k], (const char*)err->GetBufferPointer());
                err->Release();
            }
            if (FAILED(hr)) { for (auto* b : blobs) SafeRelease(b); return fail("compile", hr); }
        }
        hr = m_pDevice->CreateVertexShader(blobs[0]->GetBufferPointer(), blobs[0]->GetBufferSize(), nullptr, &m_pCcVS);
        if (SUCCEEDED(hr)) hr = m_pDevice->CreatePixelShader(blobs[1]->GetBufferPointer(), blobs[1]->GetBufferSize(), nullptr, &m_pCcPSY);
        if (SUCCEEDED(hr)) hr = m_pDevice->CreatePixelShader(blobs[2]->GetBufferPointer(), blobs[2]->GetBufferSize(), nullptr, &m_pCcPSUV);
        for (auto* b : blobs) SafeRelease(b);
        if (FAILED(hr)) return fail("create shaders", hr);
    }
    if (!m_pCcParamsHud) {
        const bool hlg = (m_color.signal == SC_H_NV_COLOR_SIGNAL_HLG_BT2020);
        const bool full = (m_color.full_range != 0);
        const bool out10 = (m_config.bit_depth == 10);
        const float kr = hlg ? 0.2627f : 0.2126f, kb = hlg ? 0.0593f : 0.0722f, kg = 1.0f - kr - kb;
        ColorCompositeParams p{};
        p.kY[0] = kr; p.kY[1] = kg; p.kY[2] = kb; p.kY[3] = 1.0f;
        p.kCb[0] = -kr / (2.0f * (1.0f - kb)); p.kCb[1] = -kg / (2.0f * (1.0f - kb)); p.kCb[2] = 0.5f;
        p.kCr[0] = 0.5f; p.kCr[1] = -kg / (2.0f * (1.0f - kr)); p.kCr[2] = -kb / (2.0f * (1.0f - kr));
        const float maxc = out10 ? 1023.0f : 255.0f;
        if (full) {   // ITU-T H.273 full range: Y = (2^n - 1) Y', C = 2^(n-1) + (2^n - 1) C'
            p.rng[0] = 0.0f; p.rng[1] = maxc; p.rng[2] = out10 ? 512.0f : 128.0f; p.rng[3] = maxc;
        } else {      // limited range: 16/219/128/224 * 2^(n-8)
            const float s = out10 ? 4.0f : 1.0f;
            p.rng[0] = 16.0f * s; p.rng[1] = 219.0f * s; p.rng[2] = 128.0f * s; p.rng[3] = 224.0f * s;
        }
        const bool in10 = (DecodeFormat() == DXGI_FORMAT_P010);
        p.io[0] = in10 ? (65535.0f / 64.0f) : 255.0f;
        p.io[1] = out10 ? (64.0f / 65535.0f) : (1.0f / 255.0f);
        p.io[2] = maxc;
        p.io[3] = (in10 && !out10) ? (full ? 2.0f : 1.0f) : 0.0f;
        if (!in10 && out10) {   // 8 -> 10 bit: exact code scaling of the source (limited: *4, full: *1023/255)
            p.io[3] = full ? 4.0f : 3.0f;
        }
        D3D11_BUFFER_DESC bd{};
        bd.ByteWidth = sizeof(ColorCompositeParams); bd.Usage = D3D11_USAGE_IMMUTABLE; bd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
        D3D11_SUBRESOURCE_DATA sd{ &p, 0, 0 };
        hr = m_pDevice->CreateBuffer(&bd, &sd, &m_pCcParamsHud);
        p.kY[3] = 0.0f;
        if (SUCCEEDED(hr)) hr = m_pDevice->CreateBuffer(&bd, &sd, &m_pCcParamsNoHud);
        if (FAILED(hr)) return fail("constant buffers", hr);
    }
    const bool in10 = (DecodeFormat() == DXGI_FORMAT_P010), out10 = (m_config.bit_depth == 10);
    if (!m_pCcVideo) {
        D3D11_TEXTURE2D_DESC d{};
        d.Width = m_config.width; d.Height = m_config.height; d.MipLevels = 1; d.ArraySize = 1; d.Format = DecodeFormat();
        d.SampleDesc.Count = 1; d.Usage = D3D11_USAGE_DEFAULT; d.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        hr = m_pDevice->CreateTexture2D(&d, nullptr, &m_pCcVideo);
        if (FAILED(hr)) return fail("video copy texture", hr);
        D3D11_SHADER_RESOURCE_VIEW_DESC sv{};
        sv.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2D; sv.Texture2D.MipLevels = 1;
        sv.Format = in10 ? DXGI_FORMAT_R16_UNORM : DXGI_FORMAT_R8_UNORM;
        hr = m_pDevice->CreateShaderResourceView(m_pCcVideo, &sv, &m_pCcVideoY);
        sv.Format = in10 ? DXGI_FORMAT_R16G16_UNORM : DXGI_FORMAT_R8G8_UNORM;
        if (SUCCEEDED(hr)) hr = m_pDevice->CreateShaderResourceView(m_pCcVideo, &sv, &m_pCcVideoUV);
        if (FAILED(hr)) return fail("video plane SRVs", hr);
    }
    if (m_cc_out_rtv_uv.size() != m_ring_nv12_textures.size()) {
        for (auto* v : m_cc_out_rtv_y) SafeRelease(v);
        for (auto* v : m_cc_out_rtv_uv) SafeRelease(v);
        m_cc_out_rtv_y.clear(); m_cc_out_rtv_uv.clear();
        for (auto* t : m_ring_nv12_textures) {
            D3D11_RENDER_TARGET_VIEW_DESC rv{};
            rv.ViewDimension = D3D11_RTV_DIMENSION_TEXTURE2D;
            rv.Format = out10 ? DXGI_FORMAT_R16_UNORM : DXGI_FORMAT_R8_UNORM;
            ID3D11RenderTargetView* y = nullptr; ID3D11RenderTargetView* uv = nullptr;
            hr = m_pDevice->CreateRenderTargetView(t, &rv, &y);
            rv.Format = out10 ? DXGI_FORMAT_R16G16_UNORM : DXGI_FORMAT_R8G8_UNORM;
            if (SUCCEEDED(hr)) hr = m_pDevice->CreateRenderTargetView(t, &rv, &uv);
            if (FAILED(hr)) { SafeRelease(y); SafeRelease(uv); return fail("output plane RTVs", hr); }
            m_cc_out_rtv_y.push_back(y); m_cc_out_rtv_uv.push_back(uv);
        }
    }
    if (m_cc_hud_srvs.size() != m_ring_hud_textures.size()) {
        for (auto* v : m_cc_hud_srvs) SafeRelease(v);
        m_cc_hud_srvs.clear();
        for (auto* t : m_ring_hud_textures) {
            ID3D11ShaderResourceView* s = nullptr;
            hr = m_pDevice->CreateShaderResourceView(t, nullptr, &s);
            if (FAILED(hr)) return fail("HUD SRV", hr);
            m_cc_hud_srvs.push_back(s);
        }
    }
    return true;
}

bool D3D11NvencPipeline::CompositeExplicit(ID3D11VideoProcessorInputView* pVideoInView, int ring_slot, bool include_hud) {
    if (!pVideoInView || ring_slot < 0 || ring_slot >= (int)m_ring_nv12_textures.size()) return false;
    if (!EnsureColorCompositeResources()) return false;
    // 1. Decoder frame -> SRV-capable copy (same format, codes unchanged)
    ID3D11Resource* pRes = nullptr;
    pVideoInView->GetResource(&pRes);
    if (!pRes) return false;
    D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC ivd{};
    pVideoInView->GetDesc(&ivd);
    ID3D11Texture2D* pTex = nullptr;
    D3D11_TEXTURE2D_DESC td{};
    if (FAILED(pRes->QueryInterface(__uuidof(ID3D11Texture2D), (void**)&pTex)) || !pTex) { pRes->Release(); return false; }
    pTex->GetDesc(&td);
    pTex->Release();
    if (td.Format != DecodeFormat() || td.Width < m_config.width || td.Height < m_config.height) {
        printf("[NV COLOR ERROR] decoder frame format=%u %ux%u, expected format=%u >= %ux%u\n", (unsigned)td.Format,
               td.Width, td.Height, (unsigned)DecodeFormat(), m_config.width, m_config.height);
        fflush(stdout);
        pRes->Release();
        return false;
    }
    if (!m_cc_logged_source) {
        printf("[NV COLOR] shader composite: decoder surface %ux%u format=%u array=%u -> copy %ux%u\n", td.Width, td.Height,
               (unsigned)td.Format, td.ArraySize, m_config.width, m_config.height);
        fflush(stdout);
        m_cc_logged_source = true;
    }
    const UINT sub = D3D11CalcSubresource(ivd.Texture2D.MipSlice, ivd.Texture2D.ArraySlice, td.MipLevels);
    D3D11_BOX box{ 0, 0, 0, m_config.width, m_config.height, 1 };
    m_pContext->CopySubresourceRegion(m_pCcVideo, 0, 0, 0, 0, pRes, sub, &box);
    pRes->Release();

    // 2. Luma and chroma passes into the ring output planes
    m_pContext->IASetInputLayout(nullptr);
    m_pContext->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    m_pContext->VSSetShader(m_pCcVS, nullptr, 0);
    ID3D11Buffer* cb = include_hud ? m_pCcParamsHud : m_pCcParamsNoHud;
    m_pContext->PSSetConstantBuffers(0, 1, &cb);
    ID3D11ShaderResourceView* srvs[3] = { m_pCcVideoY, m_pCcVideoUV, include_hud ? m_cc_hud_srvs[ring_slot] : nullptr };
    m_pContext->OMSetBlendState(nullptr, nullptr, 0xFFFFFFFF);
    m_pContext->OMSetDepthStencilState(nullptr, 0);
    m_pContext->RSSetState(nullptr);
    ID3D11RenderTargetView* rtv = m_cc_out_rtv_y[ring_slot];
    m_pContext->OMSetRenderTargets(1, &rtv, nullptr);
    m_pContext->PSSetShaderResources(0, 3, srvs);
    D3D11_VIEWPORT vp{ 0.0f, 0.0f, (float)m_config.width, (float)m_config.height, 0.0f, 1.0f };
    m_pContext->RSSetViewports(1, &vp);
    m_pContext->PSSetShader(m_pCcPSY, nullptr, 0);
    m_pContext->Draw(3, 0);
    rtv = m_cc_out_rtv_uv[ring_slot];
    m_pContext->OMSetRenderTargets(1, &rtv, nullptr);
    vp.Width = (float)(m_config.width / 2); vp.Height = (float)(m_config.height / 2);
    m_pContext->RSSetViewports(1, &vp);
    m_pContext->PSSetShader(m_pCcPSUV, nullptr, 0);
    m_pContext->Draw(3, 0);
    ID3D11ShaderResourceView* nullSrv[3] = {};
    ID3D11RenderTargetView* nullRtv = nullptr;
    ID3D11Buffer* nullCb = nullptr;
    m_pContext->PSSetShaderResources(0, 3, nullSrv);
    m_pContext->OMSetRenderTargets(1, &nullRtv, nullptr);
    m_pContext->PSSetConstantBuffers(0, 1, &nullCb);
    m_pContext->VSSetShader(nullptr, nullptr, 0);
    m_pContext->PSSetShader(nullptr, nullptr, 0);
    return true;
}

bool D3D11NvencPipeline::GetColorInfo(ScHColorInfo& out) const {
    if (!m_configured || out.struct_size < sizeof(ScHColorInfo)) return false;
    out = m_color_info;
    return true;
}

bool D3D11NvencPipeline::DebugCompositeFrame(const void* video_planes, uint32_t video_bytes, const void* hud_bgra,
                                             uint32_t hud_bytes, int32_t hud_premultiplied, void* out_planes,
                                             uint32_t out_bytes) {
    if (!m_configured || m_is_active || !m_pDevice || !m_pContext || !m_pVideoDevice || !m_pVPEnum
        || m_ring_hud_textures.empty() || m_ring_nv12_textures.empty() || !video_planes || !out_planes) return false;
    const UINT W = m_config.width, H = m_config.height;
    const DXGI_FORMAT inFmt = DecodeFormat(), outFmt = OutputFormat();
    const UINT inBps = (inFmt == DXGI_FORMAT_P010) ? 2 : 1, outBps = (outFmt == DXGI_FORMAT_P010) ? 2 : 1;
    const size_t inNeed = (size_t)W * H * 3 / 2 * inBps, outNeed = (size_t)W * H * 3 / 2 * outBps;
    if (video_bytes < inNeed || out_bytes < outNeed) return false;
    if (hud_bgra && hud_bytes < (size_t)W * H * 4) return false;

    D3D11_TEXTURE2D_DESC vd{};
    vd.Width = W; vd.Height = H; vd.MipLevels = 1; vd.ArraySize = 1; vd.Format = inFmt;
    vd.SampleDesc.Count = 1; vd.Usage = D3D11_USAGE_DEFAULT; vd.BindFlags = 0;
    D3D11_SUBRESOURCE_DATA sd{ video_planes, W * inBps, 0 };
    ID3D11Texture2D* pVideo = nullptr;
    HRESULT hr = m_pDevice->CreateTexture2D(&vd, &sd, &pVideo);
    if (FAILED(hr)) { printf("[NV COLOR PROBE] input texture failed 0x%08X\n", (unsigned)hr); fflush(stdout); return false; }
    D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC ivd{};
    ivd.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
    ID3D11VideoProcessorInputView* pIn = nullptr;
    hr = m_pVideoDevice->CreateVideoProcessorInputView(pVideo, m_pVPEnum, &ivd, &pIn);
    if (FAILED(hr)) { printf("[NV COLOR PROBE] input view failed 0x%08X\n", (unsigned)hr); fflush(stdout); pVideo->Release(); return false; }

    const bool include_hud = (hud_bgra != nullptr);
    if (include_hud) {
        if (m_color_explicit && !hud_premultiplied) {
            // The explicit shader composite consumes premultiplied BGRA (as rendered by D2D).
            std::vector<uint8_t> pm((const uint8_t*)hud_bgra, (const uint8_t*)hud_bgra + (size_t)W * H * 4);
            for (size_t i = 0; i < pm.size(); i += 4)
                for (int c = 0; c < 3; ++c) pm[i + c] = (uint8_t)((pm[i + c] * pm[i + 3] + 127) / 255);
            m_pContext->UpdateSubresource(m_ring_hud_textures[0], 0, nullptr, pm.data(), W * 4, 0);
        } else {
            m_pContext->UpdateSubresource(m_ring_hud_textures[0], 0, nullptr, hud_bgra, W * 4, 0);
        }
        if (!m_color_explicit && hud_premultiplied && m_hud_unpremultiply) UnpremultiplyHud(0);
    }
    const bool ok = Composite(pIn, 0, include_hud);
    pIn->Release();
    pVideo->Release();
    if (!ok) { printf("[NV COLOR PROBE] composite failed\n"); fflush(stdout); return false; }

    D3D11_TEXTURE2D_DESC od{};
    m_ring_nv12_textures[0]->GetDesc(&od);
    od.Usage = D3D11_USAGE_STAGING; od.BindFlags = 0; od.CPUAccessFlags = D3D11_CPU_ACCESS_READ; od.MiscFlags = 0;
    ID3D11Texture2D* pStage = nullptr;
    if (FAILED(m_pDevice->CreateTexture2D(&od, nullptr, &pStage))) return false;
    m_pContext->CopyResource(pStage, m_ring_nv12_textures[0]);
    D3D11_MAPPED_SUBRESOURCE m{};
    hr = m_pContext->Map(pStage, 0, D3D11_MAP_READ, 0, &m);
    if (FAILED(hr)) { pStage->Release(); return false; }
    const size_t row = (size_t)W * outBps;
    uint8_t* dst = static_cast<uint8_t*>(out_planes);
    const uint8_t* src = static_cast<const uint8_t*>(m.pData);
    for (UINT y = 0; y < H; ++y) memcpy(dst + y * row, src + (size_t)y * m.RowPitch, row);              // luma
    const uint8_t* srcUv = src + (size_t)m.RowPitch * H;
    for (UINT y = 0; y < H / 2; ++y) memcpy(dst + (size_t)H * row + y * row, srcUv + (size_t)y * m.RowPitch, row);  // CbCr
    m_pContext->Unmap(pStage, 0);
    pStage->Release();
    printf("[NV COLOR PROBE] ok input=%s output=%s hud=%d premultiplied=%d explicit=%d\n",
           inFmt == DXGI_FORMAT_P010 ? "P010" : "NV12", outFmt == DXGI_FORMAT_P010 ? "P010" : "NV12",
           include_hud ? 1 : 0, (int)hud_premultiplied, m_color_explicit ? 1 : 0);
    fflush(stdout);
    return true;
}

namespace {

static uint32_t NutCrc32(const uint8_t* data, size_t len) {
    uint32_t crc = 0;
    for (size_t i = 0; i < len; ++i) {
        crc ^= (static_cast<uint32_t>(data[i]) << 24);
        for (int b = 0; b < 8; ++b) {
            crc = (crc & 0x80000000u) ? ((crc << 1) ^ 0x04C11DB7u) : (crc << 1);
        }
    }
    return crc;
}

static void NutPutV(std::vector<uint8_t>& dst, uint64_t val) {
    uint8_t tmp[10];
    int n = 0;
    do {
        tmp[n++] = static_cast<uint8_t>(val & 0x7Fu);
        val >>= 7;
    } while (val != 0);
    for (int i = n - 1; i >= 0; --i) {
        dst.push_back(i > 0 ? static_cast<uint8_t>(tmp[i] | 0x80u) : tmp[i]);
    }
}

static void NutPutU32BE(std::vector<uint8_t>& dst, uint32_t v) {
    dst.push_back(static_cast<uint8_t>((v >> 24) & 0xFFu));
    dst.push_back(static_cast<uint8_t>((v >> 16) & 0xFFu));
    dst.push_back(static_cast<uint8_t>((v >> 8) & 0xFFu));
    dst.push_back(static_cast<uint8_t>(v & 0xFFu));
}

static void NutPutU64BE(std::vector<uint8_t>& dst, uint64_t v) {
    for (int shift = 56; shift >= 0; shift -= 8) {
        dst.push_back(static_cast<uint8_t>((v >> shift) & 0xFFu));
    }
}

static void NutPutVB(std::vector<uint8_t>& dst, const uint8_t* data, size_t len) {
    NutPutV(dst, static_cast<uint64_t>(len));
    if (len > 0 && data) {
        dst.insert(dst.end(), data, data + len);
    }
}

static void NutAppendPacket(std::vector<uint8_t>& dst, uint64_t startcode, const std::vector<uint8_t>& body) {
    const size_t pkt_start = dst.size();
    NutPutU64BE(dst, startcode);
    NutPutV(dst, static_cast<uint64_t>(body.size()) + 4u);
    if (body.size() + 4u > 4096u) {
        const uint32_t hcrc = NutCrc32(dst.data() + pkt_start, dst.size() - pkt_start);
        NutPutU32BE(dst, hcrc);
    }
    dst.insert(dst.end(), body.begin(), body.end());
    NutPutU32BE(dst, NutCrc32(body.data(), body.size()));
}

static bool WriteAllHandle(HANDLE hFile, const uint8_t* data, size_t size) {
    size_t offset = 0;
    while (offset < size) {
        const size_t rem = size - offset;
        const DWORD chunk = (rem > 0x40000000u) ? 0x40000000u : static_cast<DWORD>(rem);
        DWORD written = 0;
        if (!WriteFile(hFile, data + offset, chunk, &written, NULL) || written == 0) {
            return false;
        }
        offset += written;
    }
    return true;
}

} // namespace

bool D3D11NvencPipeline::SetStreamConfig(const ScHNvStreamConfig& config) {
    if (m_is_active) return false;
    if (config.struct_size != sizeof(ScHNvStreamConfig)) return false;
    if (config.mode > SC_H_NV_STREAM_NUT) return false;
    for (int i = 0; i < 4; ++i) {
        if (config.reserved[i] != 0) return false;
    }
    m_stream_config = config;
    if (config.write_header != 0) {
        m_nut_header_written = false;
        m_nut_sync_written = false;
        m_nut_bytes_written = 0;
        m_nut_last_sync_bytes = 0;
        m_nut_max_seen_pts = 0;
    }
    return true;
}

bool D3D11NvencPipeline::WriteNutHeaders(HANDLE hOutputFile) {
    if (m_nut_header_written) return true;
    const uint32_t fps_num = (m_config.fps_num > 0) ? m_config.fps_num : 30000u;
    const uint32_t fps_den = (m_config.fps_den > 0) ? m_config.fps_den : 1001u;
    const uint8_t* fourcc = reinterpret_cast<const uint8_t*>("HEVC");
    if (m_config.encoder_config.codec == SC_H_CODEC_AV1) {
        fourcc = reinterpret_cast<const uint8_t*>("AV01");
    } else if (m_config.encoder_config.codec == 2u) {
        fourcc = reinterpret_cast<const uint8_t*>("H264");
    }

    static const char kNutFileId[] = "nut/multimedia container";
    std::vector<uint8_t> out;
    out.reserve(256);
    out.insert(out.end(), reinterpret_cast<const uint8_t*>(kNutFileId),
               reinterpret_cast<const uint8_t*>(kNutFileId) + sizeof(kNutFileId)); // includes '\0' (25 bytes)

    std::vector<uint8_t> main_body;
    main_body.reserve(64);
    NutPutV(main_body, 3);      // version
    NutPutV(main_body, 1);      // stream_count
    NutPutV(main_body, 65536);  // max_distance
    NutPutV(main_body, 1);      // time_base_count
    NutPutV(main_body, fps_den);
    NutPutV(main_body, fps_num);
    // frame_code[0]: FLAG_CODED (4096), fields=2 (pts=0, mul=1); 1..77: FLAG_INVALID; 78('N') skipped; 79..255: FLAG_INVALID
    for (uint64_t v : { 4096u, 2u, 0u, 1u,
                        8192u, 6u, 0u, 1u, 0u, 0u, 0u, 77u,
                        8192u, 6u, 0u, 1u, 0u, 0u, 0u, 177u,
                        0u, 0u }) { // header_count_minus1 = 0, main_flags = 0
        NutPutV(main_body, v);
    }
    NutAppendPacket(out, 0x4E4D7A561F5F04ADULL, main_body);

    std::vector<uint8_t> stream_body;
    stream_body.reserve(64);
    NutPutV(stream_body, 0);    // stream_id
    NutPutV(stream_body, 0);    // stream_class = video
    NutPutVB(stream_body, fourcc, 4);
    NutPutV(stream_body, 0);    // time_base_id
    NutPutV(stream_body, 7);    // msb_pts_shift
    NutPutV(stream_body, 1u << 20); // max_pts_distance
    NutPutV(stream_body, m_nut_decode_delay);
    NutPutV(stream_body, 0);    // stream_flags
    NutPutVB(stream_body, nullptr, 0); // codec_specific_data (repeatSPSPPS/repeatSeqHdr carry in-band headers)
    NutPutV(stream_body, m_config.width);
    NutPutV(stream_body, m_config.height);
    NutPutV(stream_body, 1);    // sample_width
    NutPutV(stream_body, 1);    // sample_height
    NutPutV(stream_body, 0);    // colorspace_type
    NutAppendPacket(out, 0x4E5311405BF2F9DBULL, stream_body);

    if (!WriteAllHandle(hOutputFile, out.data(), out.size())) {
        return false;
    }
    m_nut_bytes_written += out.size();
    m_nut_header_written = true;
    return true;
}

bool D3D11NvencPipeline::WriteNutFrame(HANDLE hOutputFile, uint64_t pts, NV_ENC_PIC_TYPE picType, const uint8_t* data, uint32_t size) {
    if (m_stream_config.write_header != 0 && !m_nut_header_written) {
        if (!WriteNutHeaders(hOutputFile)) return false;
    }
    const bool is_key = (picType == NV_ENC_PIC_TYPE_I ||
                         picType == NV_ENC_PIC_TYPE_IDR ||
                         picType == NV_ENC_PIC_TYPE_INTRA_REFRESH);
    const bool need_csum = (size > 32768u);
    const bool need_sync = !m_nut_sync_written || is_key ||
                           ((m_nut_bytes_written - m_nut_last_sync_bytes + 64u + size) > 65536u);

    std::vector<uint8_t> prefix;
    prefix.reserve(64);
    if (need_sync) {
        const uint64_t sync_offset = m_nut_bytes_written;
        const uint64_t back_ptr_div16 = m_nut_sync_written
            ? std::max<uint64_t>(1u, (sync_offset - m_nut_last_sync_bytes) / 16u)
            : 0u;
        const uint64_t key_pts = static_cast<uint64_t>(std::max<int64_t>(m_nut_max_seen_pts, static_cast<int64_t>(pts)));
        std::vector<uint8_t> sync_body;
        sync_body.reserve(20);
        NutPutV(sync_body, key_pts);
        NutPutV(sync_body, back_ptr_div16);
        NutAppendPacket(prefix, 0x4E4BE4ADEECA4569ULL, sync_body);
        m_nut_last_sync_bytes = sync_offset;
        m_nut_sync_written = true;
    }

    const size_t fhdr_start = prefix.size();
    const uint64_t flags = (is_key ? 1u : 0u) | 8u | 32u | (need_csum ? 64u : 0u);
    prefix.push_back(0x00u); // frame_code = 0 (FLAG_CODED, size_mul = 1, size_lsb = 0)
    NutPutV(prefix, flags);
    NutPutV(prefix, pts + (1ULL << 7));
    NutPutV(prefix, static_cast<uint64_t>(size));
    if (need_csum) {
        const uint32_t fcrc = NutCrc32(prefix.data() + fhdr_start, prefix.size() - fhdr_start);
        NutPutU32BE(prefix, fcrc);
    }

    if (!WriteAllHandle(hOutputFile, prefix.data(), prefix.size())) return false;
    if (!WriteAllHandle(hOutputFile, data, size)) return false;
    m_nut_bytes_written += prefix.size() + size;
    if (static_cast<int64_t>(pts) > m_nut_max_seen_pts) {
        m_nut_max_seen_pts = static_cast<int64_t>(pts);
    }
    return true;
}
