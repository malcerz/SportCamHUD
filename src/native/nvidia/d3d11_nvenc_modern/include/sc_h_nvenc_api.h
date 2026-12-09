#ifndef SC_H_NVENC_API_H
#define SC_H_NVENC_API_H

#include <stdint.h>
#include <wchar.h>

#ifdef __cplusplus
extern "C" {
#endif

#ifdef SC_H_NVENC_BUILD_DLL
    #define SC_H_NVENC_API __declspec(dllexport)
#else
    #define SC_H_NVENC_API __declspec(dllimport)
#endif

#pragma pack(push, 1)

// Expanded per-frame telemetry state for all production indicators
typedef struct ScHFrameState {
    uint32_t frame_index;
    double   timestamp_sec;
    
    // Raw numeric values for dynamic positioning (marker, needle, fill, cursor)
    float    speed_kmh;
    float    heart_rate_bpm;
    float    cadence_rpm;
    float    power_w;
    float    distance_km;
    float    altitude_m;
    float    solar_pct;
    float    garmin_battery_pct;
    float    gopro_battery_pct;
    float    temperature_c;      // GoPro camera temperature (GPMF TMPC) -> temp_text
    float    iso;
    float    exposure_denom;
    float    avg_speed_kmh;
    double   elapsed_sec;
    float    activity_progress; // 0.0 to 1.0 for chart cursor

    // Exact pre-formatted display strings (guarantees 100% telemetry text parity with Python)
    char     time_display_date[32];      // e.g. "2026-07-28"
    char     time_display_time[32];      // e.g. "14:32:15"
    char     time_display_elapsed[32];   // e.g. "00:03" or "01:23:45"
    char     time_display_avg_speed[32]; // e.g. "14.2 km/h"
    
    char     speed_str[32];              // e.g. "22.4"
    char     hr_str[32];                 // e.g. "90"
    char     cad_str[32];                // e.g. "75"
    char     power_str[32];              // e.g. "185"
    char     distance_str[32];           // e.g. "0.00"
    char     altitude_str[32];           // e.g. "35.20"
    char     solar_str[32];              // e.g. "0"
    char     garmin_battery_str[32];     // e.g. "98.0"
    char     gopro_battery_str[32];      // e.g. "100.0%"
    char     temp_str[32];               // e.g. "27.0°C"
    char     iso_str[32];                // e.g. "100"
    char     exposure_str[32];           // e.g. "1/590"

    // Map telemetry
    double   map_latitude;
    double   map_longitude;
    float    map_heading_deg;
    int32_t  has_map_heading;

    // Lean indicator telemetry
    float    lean_roll_deg;
    char     lean_str[32];

    // Garmin FIT ambient temperature (record.temperature -> fit_temperature_text).
    // Independent of temperature_c (GPMF): no fallback in either direction.
    float    fit_temperature_c;
    int32_t  has_fit_temperature;   // 0 = no FIT sample -> "--"
} ScHFrameState;
#ifdef __cplusplus
// Python (src/ffmpeg/nvidia_config.py ScHFrameState) uploads 656-byte records to sc_h_nvenc_native.dll.
// Only the legacy Pascal DLLs use 648 bytes; building THIS tree with another size desynchronises every state after the first.
static_assert(sizeof(ScHFrameState) == 656, "ScHFrameState ABI must stay 656 bytes (see tools/rtx_hud_telemetry_stride_check.py)");
#endif

// Telemetry field mapping enum
typedef enum ScHFieldId {
    SC_H_FIELD_NONE = 0,
    SC_H_FIELD_TIME_DISPLAY = 1,
    SC_H_FIELD_SPEED = 2,
    SC_H_FIELD_HEART_RATE = 3,
    SC_H_FIELD_CADENCE = 4,
    SC_H_FIELD_POWER = 5,
    SC_H_FIELD_DISTANCE = 6,
    SC_H_FIELD_ALTITUDE = 7,
    SC_H_FIELD_SOLAR = 8,
    SC_H_FIELD_GARMIN_BATTERY = 9,
    SC_H_FIELD_GOPRO_BATTERY = 10,
    SC_H_FIELD_TEMPERATURE = 11,
    SC_H_FIELD_ISO = 12,
    SC_H_FIELD_EXPOSURE = 13,
    SC_H_FIELD_LEAN = 14
} ScHFieldId;

// Indicator Types
typedef enum ScHIndicatorType {
    SC_H_IND_TEXT = 0,
    SC_H_IND_TIME_DISPLAY = 1,
    SC_H_IND_BAR_RULER_H = 2,
    SC_H_IND_BAR_RULER_V = 3,
    SC_H_IND_BAR_SEGMENTS = 4,
    SC_H_IND_GAUGE = 5,
    SC_H_IND_CHART = 6,
    SC_H_IND_MAP = 7,
    SC_H_IND_LEAN = 8
} ScHIndicatorType;

// Styles for individual indicator types
typedef struct ScHTextStyle {
    wchar_t  font_family[64];
    float    font_size;
    uint32_t text_color;     // 0xAARRGGBB
    uint32_t outline_color;  // 0xAARRGGBB
    float    outline_width;
    wchar_t  label[64];
    wchar_t  unit[32];
    char     icon_name[32];
    float    icon_size;
    int32_t  telemetry_field;
    float    canvas_x;       // exact top-left canvas X
    float    canvas_y;       // exact top-left canvas Y
    float    icon_offset_y;  // optical Y offset for icon
    float    text_offset_y;  // optical Y offset for text
    // CPU/Intel reference (text.py) placement in canvas px; the icon raster comes from
    // sc_h_nvenc_set_chart_static(key, ...). ref_text == 0 keeps the legacy layout.
    int32_t  ref_text;
    float    icon_x;
    float    icon_y;
    float    text_x;
    float    text_y;
    float    stroke;
} ScHTextStyle;

typedef struct ScHTimeDisplayStyle {
    wchar_t  font_family[64];
    float    global_font_size;
    float    outline_width;
    int32_t  show_date;
    int32_t  show_time;
    int32_t  show_elapsed;
    int32_t  show_avg_speed;
    wchar_t  date_label[32];
    wchar_t  time_label[32];
    wchar_t  elapsed_label[32];
    wchar_t  avg_speed_label[32];
    uint32_t date_color;
    uint32_t time_color;
    uint32_t elapsed_color;
    uint32_t avg_speed_color;
    float    date_font_size;
    float    time_font_size;
    float    elapsed_font_size;
    float    avg_speed_font_size;
    char     icon_name[32];
    float    icon_size;
    float    canvas_x;
    float    canvas_y;
    float    line_spacing;
} ScHTimeDisplayStyle;

typedef struct ScHBarStyle {
    wchar_t  font_family[64];
    float    title_font_size;
    float    range_font_size;
    float    value_font_size;
    float    outline_width;
    wchar_t  title[64];
    wchar_t  unit[32];
    int32_t  show_label;
    int32_t  show_range;
    int32_t  show_value;
    int32_t  show_mid;
    int32_t  show_tick_labels;
    int32_t  range_units;
    int32_t  major_divisions;
    int32_t  minor_per_major;
    float    major_step;
    float    min_val;
    float    max_val;
    uint32_t track_color;
    uint32_t tick_color;
    uint32_t text_color;
    uint32_t dim_text_color;
    uint32_t marker_color;
    uint32_t marker_border_color;
    float    track_width;
    float    major_len;
    float    minor_len;
    float    marker_size;
    int32_t  marker_style;   // 0 = dot, 1 = line
    int32_t  telemetry_field;
    float    track_canvas_x;
    float    track_canvas_y;
    float    track_len;
    float    title_canvas_x;
    float    title_canvas_y;
    float    range_canvas_y;
    float    value_canvas_y;
    float    value_offset_x;
    float    value_offset_y;
    // CPU/Intel reference (src/indicators/bar.py) style parameters, canvas px.
    // 0 / -1 keep the legacy native defaults.
    float    tick_width;        // ruler tick stroke width
    float    marker_radius_px;  // dot marker radius
    float    marker_border_px;  // dot marker border (horizontal) / inset (vertical)
    float    tick_label_gap;    // gap between tick end and its label
    int32_t  value_decimals;    // -1 = use preformatted state string
    int32_t  range_decimals;    // -1 = legacy heuristic
    float    raster_x0;         // bar.py ruler raster on canvas: text is clamped inside
    float    raster_y0;
    float    raster_x1;
    float    raster_y1;
    int32_t  title_anchor_v;    // PIL vertical anchor of the title: 'a', 's' or 'm' (0 = legacy)
    wchar_t  value_suffix[16];  // compositor formatting: "%" or " <unit>" appended to the number
} ScHBarStyle;

typedef struct ScHSegmentBarStyle {
    wchar_t  font_family[64];
    float    label_font_size;
    float    value_font_size;
    float    range_font_size;
    float    outline_width;
    wchar_t  label[64];
    wchar_t  unit[32];
    int32_t  segments;
    float    gap;
    float    radius;
    float    min_val;
    float    max_val;
    uint32_t active_color;
    uint32_t inactive_color;
    uint32_t text_color;
    uint32_t dim_color;
    int32_t  grow_height;
    float    grow_start;
    int32_t  telemetry_field;
    uint32_t active_color_start;
    uint32_t active_color_end;
    float    seg_canvas_x;
    float    seg_canvas_y;
    float    seg_width;
    float    seg_height;
    float    value_canvas_x;
    float    value_canvas_y;
    float    label_canvas_x;
    float    label_canvas_y;
    int32_t  show_value;
    int32_t  show_label;
    int32_t  show_min;
    int32_t  show_max;
    // CPU/Intel reference (bar.py _render_segments, ss=1) geometry in canvas px; ref_seg == 0 keeps legacy.
    int32_t  ref_seg;
    float    raster_x0;
    float    raster_y0;
    float    raster_x1;
    float    raster_y1;
    float    seg_x0;
    float    seg_bottom;
    float    seg_area_h;
    float    seg_w_f;
    float    seg_gap;
    float    seg_radius;
    float    shadow_off;
    float    value_x;
    float    value_y;
    int32_t  value_anchor_h;
    float    label_x;
    float    label_y;
    int32_t  label_anchor_h;
    int32_t  label_anchor_v;
    float    range_y;
    float    range_left_x;
    float    range_right_x;
    float    text_stroke;
    int32_t  value_decimals;
    wchar_t  value_suffix[16];
    wchar_t  min_text[16];
    wchar_t  max_text[16];
} ScHSegmentBarStyle;

typedef struct ScHGaugeStyle {
    wchar_t  font_family[64];
    float    gauge_font_size;
    float    value_font_size;
    float    unit_font_size;
    float    outline_width;
    wchar_t  unit[32];
    float    min_val;
    float    max_val;
    float    start_deg;
    float    sweep_deg;
    int32_t  ticks;
    float    step_val;
    int32_t  major_intervals;
    int32_t  sub_ticks_count;
    uint32_t needle_color;
    float    needle_length;
    float    needle_width;
    uint32_t tick_color;
    uint32_t text_color;
    int32_t  telemetry_field;
    float    text_offset_x;
    float    text_offset_y;
    // Compass parameters of the CPU/Intel reference (gauge.py _render_compass_indicator),
    // all in output pixels. ref_compass == 0 keeps the legacy native compass.
    int32_t  ref_compass;
    int32_t  rose_mode;          // 1 = rotating dial, 0 = rotating needle
    uint32_t ring_color;         // ARGB incl. alpha 235
    uint32_t dial_tick_color;    // ARGB incl. alpha 245
    uint32_t heading_color;
    float    ring_r;             // PIL ellipse bbox half-size
    float    ring_width;
    float    tick_w_minor;
    float    tick_w_major;
    float    tick_len_minor;
    float    tick_len_major;
    float    tick_step_deg;
    int32_t  ticks_per_major;
    float    label_radius;
    float    cardinal_stroke;
    float    needle_tip;
    float    needle_base;
    float    needle_half_w;
    float    marker_r;
    float    shadow_dx;
    float    shadow_dy;
    float    shadow_blur;        // gaussian sigma (PIL GaussianBlur radius)
    float    shadow_opacity;     // 0 disables shadows
    float    heading_dy;
    float    heading_stroke;
    int32_t  show_cardinals;
    int32_t  show_heading;
    // Speed gauge of the CPU/Intel reference (gauge.py _render_gauge_indicator, rendered at
    // supersample ss then downsampled): *_ss values are in supersampled px, others in output px,
    // tile_x/tile_y = raster top-left on the canvas. ref_speed == 0 keeps the legacy gauge.
    int32_t  ref_speed;
    float    tile_x;
    float    tile_y;
    float    ss;
    float    radius_ss;
    float    maj_len_ss;
    float    maj_w_ss;
    float    mid_len_ss;
    float    mid_w_ss;
    float    min_len_ss;
    float    min_w_ss;
    float    label_stroke_ss;
    float    needle_r_in;
    float    needle_r_out;
    float    value_cx;
    float    value_py;
    float    value_stroke;
    float    dial_s_dist_ss;
    float    dial_s_len_ss;
    float    dial_blur_ss;
    float    needle_s_dist;
    float    needle_s_len;
    float    shadow_fade;
    float    speed_shadow_opacity;
} ScHGaugeStyle;

typedef struct ScHChartStyle {
    wchar_t  font_family[64];
    float    header_font_size;
    float    axis_font_size;
    float    value_font_size;
    float    outline_width;
    wchar_t  label[64];
    wchar_t  unit[32];
    float    min_val;
    float    max_val;
    uint32_t line_color;
    uint32_t fill_color;
    float    fill_alpha;
    uint32_t grid_color;
    uint32_t text_color;
    int32_t  show_grid;
    int32_t  show_x_axis;
    int32_t  show_y_axis;
    int32_t  label_count;
    int32_t  telemetry_field;
    float    plot_canvas_x1;
    float    plot_canvas_y1;
    float    plot_canvas_x2;
    float    plot_canvas_y2;
    float    header_canvas_x;
    float    header_canvas_y;
    float    value_canvas_x;
    float    value_canvas_y;
    // CPU/Intel reference (chart.py split mode): the static chart layer comes from
    // sc_h_nvenc_set_chart_static(); the cursor per provider frame from the
    // "<key>#cx" / "<key>#cy" sample arrays (NaN = no cursor); canvas px.
    int32_t  ref_chart;
    float    plot_top;
    float    plot_bottom;
    float    cursor_w;
    float    dot_r;
    uint32_t dot_outline_color;
    float    value_right_x;
    float    value_top_y;
    int32_t  value_decimals;
    float    text_stroke;
    float    clip_left;
    float    clip_top;
    float    clip_right;
    float    clip_bottom;
    wchar_t  value_suffix[16];
} ScHChartStyle;

typedef struct ScHMapStyle {
    wchar_t  font_family[64];
    float    canvas_x;       // center X in pixels
    float    canvas_y;       // center Y in pixels
    float    width;          // pixel width
    float    height;         // pixel height
    int32_t  zoom;           // effective zoom level
    int32_t  rotate_map;     // 1 = track_up, 0 = north_up
    float    alpha;          // 0.0 .. 255.0
    float    track_width;    // rendered track line width in pixels
    uint32_t track_color;    // 0xAARRGGBB
    float    marker_radius;  // marker radius in pixels
    uint32_t marker_color;   // 0xAARRGGBB
    uint32_t marker_border_color; // 0xAARRGGBB
    uint32_t border_color;   // 0xAARRGGBB
    float    border_width;   // border stroke width in pixels
    float    corner_radius;  // corner radius in pixels
    int32_t  marker_style;   // 0 = dot, 1 = directional
    wchar_t  attribution_text[256];
    // helpers.py apply_map_pitch(): homography (row-major 3x3, D2D pixel-centre
    // convention) mapping map-box pixels to the pitched view. has_pitch == 0 = flat.
    int32_t  has_pitch;
    float    pitch_h[9];
} ScHMapStyle;

// Reserved preload key: sc_h_nvenc_preload_map_tile(z = SC_H_MAP_OVERLAY_Z, 0, 0, png)
// uploads the CPU attribution overlay (map-box sized, screen space, not pitched).
#define SC_H_MAP_OVERLAY_Z (-1)

typedef struct ScHLeanStyle {
    wchar_t  font_family[64];
    float    title_font_size;
    float    value_font_size;
    float    outline_width;
    wchar_t  title[64];
    wchar_t  unit[32];
    int32_t  show_label;
    int32_t  show_value;
    float    max_angle;
    float    sensitivity;
    float    calibration;
    int32_t  invert_axis;
    float    size_px;
    uint32_t text_color;
    int32_t  telemetry_field;
    int32_t  decimals;
    float    text_offset_x;
    float    text_offset_y;
    // CPU/Intel reference (lean.py + effects.py v2) placement, canvas px; ref_lean == 0 keeps legacy.
    int32_t  ref_lean;
    float    raster_x;
    float    raster_y;
    float    graphic_w;
    float    graphic_h;
    float    graphic_left;
    float    graphic_top;
    float    pivot_x;
    float    pivot_y;
    float    value_x;
    float    value_y;
    float    value_stroke;
    float    shadow_dx;
    float    shadow_dy;
    float    shadow_opacity;
} ScHLeanStyle;

// Unified descriptor for an active indicator
typedef struct ScHIndicatorDesc {
    ScHIndicatorType type;
    char               key[64];
    float              x;        // pixel position
    float              y;        // pixel position
    float              width;    // pixel width
    float              height;   // pixel height
    float              rotation; // 0, 90, 180, 270
    float              alpha;
    int32_t            z_order;
    
    union {
        ScHTextStyle         text;
        ScHTimeDisplayStyle  time_display;
        ScHBarStyle          bar;
        ScHSegmentBarStyle   segment_bar;
        ScHGaugeStyle        gauge;
        ScHChartStyle        chart;
        ScHMapStyle          map;
        ScHLeanStyle         lean;
    } style;
    // Widget drop-shadow trail of the CPU/Intel reference (effects.py v2 for bars,
    // gauge.py dial shadow for gauges): max over steps of the widget alpha * fx_w[i],
    // optionally gaussian-blurred, shifted by (fx_dx[i], fx_dy[i]), then * fx_opacity.
    float    fx_opacity;        // 0 = no generic shadow
    float    fx_blur;           // gaussian sigma, 0 = sharp
    int32_t  fx_steps;          // <= SC_H_FX_MAX_STEPS
    float    fx_dx[32];
    float    fx_dy[32];
    float    fx_w[32];
} ScHIndicatorDesc;
#define SC_H_FX_MAX_STEPS 32

// Multi-clip video sequence descriptor
typedef struct ScHVideoClipDesc {
    wchar_t  path[512];
    uint32_t frame_count;
    double   duration_sec;
    uint32_t fps_num;
    uint32_t fps_den;
    uint32_t global_start_frame;
    double   global_start_time;
} ScHVideoClipDesc;

// Codec & Quality Modes (Stage 8K.4)
typedef enum ScHCodec {
    SC_H_CODEC_HEVC = 0,
    SC_H_CODEC_AV1  = 1
} ScHCodec;

typedef enum ScHQualityMode {
    SC_H_QUALITY_FAST    = 0,
    SC_H_QUALITY_QUALITY = 1,
    SC_H_QUALITY_MAX     = 2
} ScHQualityMode;

typedef struct ScHEncoderConfig {
    uint32_t codec;              // 0 = HEVC, 1 = AV1
    uint32_t quality_mode;       // 0 = FAST, 1 = QUALITY, 2 = MAX
    uint32_t bit_depth;          // 8 or 10 (default 10)
    uint32_t bitrate_bps;        // e.g. 20000000 (20 Mbps baseline)
    uint32_t max_bitrate_bps;    // e.g. 25000000 (25 Mbps)
    uint32_t vbv_size_bits;      // e.g. 20000000 (20 Mb)
    uint32_t gop_length;         // e.g. 250 (0 = default 250)
    uint32_t b_frames;           // 0 = auto from profile, or explicit count
    uint32_t multipass;          // 0 = disabled, 1 = quarter-res, 2 = full-res
    uint32_t enable_lookahead;   // 0 or 1
    uint32_t lookahead_depth;    // e.g. 16 or 25
    uint32_t enable_aq;          // 0 or 1
    uint32_t aq_strength;        // 0 = auto, 1-15
    uint32_t enable_temporal_aq; // 0 or 1
    uint32_t enable_compression_analysis; // 0 = disabled, 1 = live compression analysis enabled
    wchar_t  compression_csv_path[512];   // Optional path to write per-frame time series CSV directly
} ScHEncoderConfig;

// Pipeline configuration
typedef struct ScHNvencConfig {
    uint32_t width;              // e.g. 3840
    uint32_t height;             // e.g. 2160
    uint32_t fps_num;            // e.g. 30000
    uint32_t fps_den;            // e.g. 1001
    uint32_t ring_size;          // e.g. 4 (or auto-sized by profile)
    uint32_t bit_depth;          // 8 (NV12) or 10 (P010 readiness)
    uint32_t preset_p1_to_p7;    // 1 = P1 Fastest, ..., 7 = P7 Slowest
    uint32_t tuning_info;        // 1 = HIGH_QUALITY, 5 = ULTRA_HIGH_QUALITY
    int      async_nvenc;        // 0 = sync lock bitstream, 1 = async event-driven
    int      enable_debug_layer; // 0 = off, 1 = D3D11 Debug Layer

    ScHEncoderConfig encoder_config;
} ScHNvencConfig;

// Thread-safe progress reporting
typedef struct ScHProgressInfo {
    uint32_t completed_frames;
    uint32_t total_frames;
    double   elapsed_sec;
    double   current_fps;
    int      is_active;
    int      is_cancelled;
    int      is_finished;
    int      error_code;
    char     error_message[256];
} ScHProgressInfo;

// Full pipeline benchmark and profiling statistics
typedef struct ScHPipelineStats {
    uint32_t completed_frames;
    double   wall_time_sec;
    double   throughput_fps;
    uint64_t total_bitstream_bytes;
    double   bitrate_mbps;
    
    // Latency metrics (ms)
    double   avg_latency_ms;
    double   median_latency_ms;
    double   p95_latency_ms;
    double   p99_latency_ms;
    double   max_latency_ms;

    // Timing breakdown per frame (ms)
    double   decode_acquire_ms;
    double   telemetry_lookup_ms;
    double   hud_d2d_ms;
    double   vp_composite_ms;
    double   nvenc_submit_ms;
    double   bitstream_handling_ms;

    // Memory metrics (bytes)
    uint64_t ram_start_bytes;
    uint64_t ram_peak_bytes;
    uint64_t ram_end_bytes;
    uint64_t vram_budget_bytes;
    uint64_t vram_usage_bytes;

    // Multi-clip transition metric (ms)
    double   clip_switch_ms;
} ScHPipelineStats;

// P10.54L2 (additive): explicit colour signal of the export. Depth, matrix, transfer, primaries and range
// are independent: ScHNvencConfig.bit_depth is the OUTPUT depth (NV12 / P010), this struct describes the
// signal and the SOURCE decode depth. With it the frame is composited by a shader (exact matrix of the signal,
// range, rounding and 10 -> 8 bit reduction; video codes pass through, no tone mapping) instead of the
// VideoProcessor blend, which on NVIDIA drivers has no BT.2020 YCbCr output. Without sc_h_nvenc_set_color_config()
// the DLL keeps the legacy behaviour (P010 decode, VideoProcessor blend with driver-default colour spaces,
// HEVC 10-bit and AV1 tagged BT.2020 HLG full range, HEVC 8-bit without colour description).
#define SC_H_NV_COLOR_SIGNAL_SDR_BT709   1u   // BT.709 primaries / transfer / matrix
#define SC_H_NV_COLOR_SIGNAL_HLG_BT2020  2u   // BT.2020 primaries, ARIB STD-B67 (HLG), BT.2020 NCL matrix

// sc_h_nvenc_get_color_caps() bits
#define SC_H_NV_COLOR_CAP_CONFIG         0x01u  // sc_h_nvenc_set_color_config / sc_h_nvenc_get_color_info exist
#define SC_H_NV_COLOR_CAP_SDR8_BT709     0x02u  // 8-bit source -> NV12 -> HEVC Main, BT.709
#define SC_H_NV_COLOR_CAP_SDR10_BT709    0x04u  // 10-bit SDR source -> P010 -> HEVC Main10 / AV1 10-bit, BT.709
#define SC_H_NV_COLOR_CAP_HLG10_BT2020   0x08u  // 10-bit HLG source -> P010 -> HEVC Main10 / AV1 10-bit, BT.2020 HLG
#define SC_H_NV_COLOR_CAP_SDR10_TO_SDR8  0x10u  // 10-bit SDR source -> NV12 (depth reduction, no tone mapping)
#define SC_H_NV_COLOR_CAP_AV1_SIGNAL     0x20u  // AV1 sequence header follows the signal (SDR or HLG)
#define SC_H_NV_COLOR_CAP_RANGE          0x40u  // full / limited range kept from the source and signalled
#define SC_H_NV_COLOR_CAP_DEBUG_FRAME    0x80u  // sc_h_nvenc_debug_composite_frame exists

typedef struct ScHColorConfig {
    uint32_t struct_size;        // sizeof(ScHColorConfig) (32); smaller values are rejected
    uint32_t signal;             // SC_H_NV_COLOR_SIGNAL_*
    uint32_t full_range;         // 0 = limited (tv), 1 = full (pc): range of the source, kept on output
    uint32_t source_bit_depth;   // 8 (NV12 decode) or 10 (P010 decode)
    uint32_t reserved[4];        // must be 0
} ScHColorConfig;

typedef struct ScHColorInfo {
    uint32_t struct_size;            // in: sizeof(ScHColorInfo) (96)
    uint32_t explicit_config;        // 1 = sc_h_nvenc_set_color_config applied, 0 = legacy behaviour
    uint32_t signal;                 // SC_H_NV_COLOR_SIGNAL_* (legacy: 2 for 10-bit, 0 for 8-bit)
    uint32_t full_range;             // range signalled in the bitstream
    uint32_t source_bit_depth;       // decode depth
    uint32_t output_bit_depth;       // NV12 = 8, P010 = 10
    uint32_t decode_format;          // DXGI_FORMAT requested from the decoder
    uint32_t output_format;          // DXGI_FORMAT of the VideoProcessor output / NVENC input
    uint32_t vp_color_space_video;   // DXGI_COLOR_SPACE_TYPE of the preview-tap VideoProcessor input, 0xFFFFFFFF = driver default
    uint32_t vp_color_space_hud;     // HUD stream colour space of the VideoProcessor, 0xFFFFFFFF = default / not used
    uint32_t vp_color_space_output;  // preview-tap VideoProcessor output colour space, 0xFFFFFFFF = driver default
    uint32_t vui_primaries;          // ISO/IEC 23091-4 codes written to the bitstream (0 = none)
    uint32_t vui_transfer;
    uint32_t vui_matrix;
    uint32_t vui_full_range;
    uint32_t codec;                  // ScHCodec
    uint32_t compositor;             // 0 = D3D11 VideoProcessor blend (legacy), 1 = P10.54L2 shader composite
    uint32_t reserved[7];
} ScHColorInfo;

// Map tile cache statistics
typedef struct ScHMapCacheStats {
    uint32_t total_tiles;
    uint32_t decoded_tiles;
    uint32_t cache_hits;
    uint32_t cache_misses;
    uint64_t vram_bytes;
    uint64_t peak_vram_bytes;
} ScHMapCacheStats;

// Live Compression Analysis Statistics (Stage 8K.5)
typedef struct ScHCompressionStats {
    uint32_t is_active;              // 1 if compression analysis is enabled, 0 if disabled
    uint32_t is_av1;                 // 1 for AV1 (Quantizer/QIndex), 0 for HEVC (QP)
    uint32_t frames_analyzed;        // Total frames analyzed so far
    
    // Live / instantaneous metrics
    uint32_t current_qp;             // QP / quantizer of the most recently encoded frame
    char     current_frame_type;     // 'I', 'P', 'B'
    double   current_bitrate_mbps;   // Instantaneous bitrate of last frame
    
    // Aggregated Quantizer / QP statistics
    double   mean_qp;
    double   median_qp;
    double   p10_qp;
    double   p50_qp;
    double   p90_qp;
    double   p95_qp;
    uint32_t min_qp;
    uint32_t max_qp;
    
    // Per-picture type breakdown
    uint32_t i_frame_count;
    uint32_t p_frame_count;
    uint32_t b_frame_count;
    double   i_frame_mean_qp;
    double   p_frame_mean_qp;
    double   b_frame_mean_qp;
    
    // Bitrate & byte statistics
    uint64_t total_encoded_bytes;
    double   mean_bytes_per_frame;
    double   peak_bitrate_mbps;
    double   average_bitrate_mbps;
    
    // Histogram: counts for QP/quantizer values 0..255 (256 bins)
    // HEVC uses range 0..51, AV1 uses base_q_idx / quantizer range 0..255
    uint32_t qp_histogram[256];
} ScHCompressionStats;

#pragma pack(pop)

typedef void* HScHNvenc;

// Lifecycle & Configuration
SC_H_NVENC_API HScHNvenc sc_h_nvenc_create(void);
SC_H_NVENC_API int         sc_h_nvenc_configure(HScHNvenc handle, const ScHNvencConfig* config);
SC_H_NVENC_API int         sc_h_nvenc_open_video(HScHNvenc handle, const wchar_t* video_path);
SC_H_NVENC_API int         sc_h_nvenc_set_video_sequence(HScHNvenc handle, const ScHVideoClipDesc* clips, uint32_t count);
SC_H_NVENC_API int         sc_h_nvenc_set_telemetry(HScHNvenc handle, const ScHFrameState* states, uint32_t count);
SC_H_NVENC_API int         sc_h_nvenc_set_indicators(HScHNvenc handle, const ScHIndicatorDesc* indicators, uint32_t count);
SC_H_NVENC_API void        sc_h_nvenc_set_hud_rotation(HScHNvenc handle, int rotate_180);
SC_H_NVENC_API int         sc_h_nvenc_set_chart_samples(HScHNvenc handle, const char* indicator_key, const float* samples, uint32_t sample_count);
// Static widget layer (straight RGBA, w*h*4 bytes) drawn 1:1 with its top-left at (x, y):
// the reference chart layer for chart widgets, the reference icon for text widgets.
SC_H_NVENC_API int         sc_h_nvenc_set_chart_static(HScHNvenc handle, const char* indicator_key, const void* rgba, uint32_t width, uint32_t height, float x, float y);
// P10.57D (additive): Pillow needle of a reference speed gauge (gauge.py needle_tip_width / show_marker),
// the same style the Generic DLL takes through sc_h_generic_hud_set_gauge_needle_style. Output px; tip 0 = sharp
// triangle, marker radius 0 = no centre marker. Call before sc_h_nvenc_set_indicators.
SC_H_NVENC_API int         sc_h_nvenc_set_gauge_needle_style(HScHNvenc handle, const char* indicator_key, float tip_width_px, float marker_radius_px, uint32_t marker_argb);
SC_H_NVENC_API int         sc_h_nvenc_set_map_route(HScHNvenc handle, const double* lats, const double* lons, uint32_t count);
SC_H_NVENC_API int         sc_h_nvenc_preload_map_tile(HScHNvenc handle, int32_t z, int32_t x, int32_t y, const void* data, uint32_t size_bytes);

// Visual Parity / Transparent HUD Extraction
SC_H_NVENC_API int         sc_h_nvenc_render_hud_frame_to_file(HScHNvenc handle, uint32_t frame_index, const wchar_t* output_png_path);
SC_H_NVENC_API int         sc_h_nvenc_render_hud_frame_to_buffer(HScHNvenc handle, uint32_t frame_index, void* out_bgra_buffer, uint32_t buffer_size, uint32_t* out_width, uint32_t* out_height, uint32_t* out_pitch);

// Execution
SC_H_NVENC_API int         sc_h_nvenc_start_export(HScHNvenc handle, const wchar_t* output_hevc_path, uint32_t start_frame, uint32_t frame_count, int include_hud);
SC_H_NVENC_API void        sc_h_nvenc_cancel(HScHNvenc handle);
SC_H_NVENC_API int         sc_h_nvenc_wait_completion(HScHNvenc handle, uint32_t timeout_ms);

// Monitoring & Statistics
SC_H_NVENC_API void        sc_h_nvenc_get_progress(HScHNvenc handle, ScHProgressInfo* out_progress);
SC_H_NVENC_API void        sc_h_nvenc_get_stats(HScHNvenc handle, ScHPipelineStats* out_stats);
SC_H_NVENC_API void        sc_h_nvenc_get_map_cache_stats(HScHNvenc handle, ScHMapCacheStats* out_stats);
SC_H_NVENC_API void        sc_h_nvenc_get_compression_stats(HScHNvenc handle, ScHCompressionStats* out_stats);
SC_H_NVENC_API int         sc_h_nvenc_export_compression_csv(HScHNvenc handle, const wchar_t* csv_path);

// Cleanup
SC_H_NVENC_API void        sc_h_nvenc_close_video(HScHNvenc handle);
SC_H_NVENC_API void        sc_h_nvenc_destroy(HScHNvenc handle);

// Live Render Preview Tap (Stage 8L.4)
SC_H_NVENC_API int         sc_h_nvenc_set_preview_tap(HScHNvenc handle, int enabled, uint32_t width, uint32_t height, double target_fps);
SC_H_NVENC_API int         sc_h_nvenc_poll_preview_frame(HScHNvenc handle, uint8_t* out_bgra, uint32_t buffer_size, uint32_t* out_width, uint32_t* out_height, uint32_t* out_frame_idx, double* out_pts);

// P10.54J (additive): DXGI adapter used by the pipeline after sc_h_nvenc_configure(). Returns 1 on success.
SC_H_NVENC_API int         sc_h_nvenc_get_adapter_info(HScHNvenc handle, wchar_t* out_name, uint32_t name_chars, uint32_t* out_vendor_id, uint32_t* out_device_id, uint64_t* out_luid);
// P10.54J (additive, diagnostics): draws white and red patches with the given alphas (count <= 16) over a
// constant background (10-bit luma bg_y10, neutral chroma), runs the production VideoProcessor composite
// with (unpremultiply=1) or without (0) the premultiplied->straight pass and reads the output before NVENC.
// out_values: [bg Y,U,V] then per alpha, per row (white, red): HUD BGRA as rendered (4), HUD BGRA fed to
// the VP (4), output Y,U,V (3) -> 3 + count*22 floats, 10-bit code values (8-bit for NV12 outputs).
SC_H_NVENC_API int         sc_h_nvenc_debug_alpha_probe(HScHNvenc handle, const float* alphas, uint32_t count, uint32_t bg_y10, int32_t unpremultiply, float* out_values);

// P10.54L2 (additive): colour capabilities of this build (SC_H_NV_COLOR_CAP_* bits).
SC_H_NVENC_API uint32_t    sc_h_nvenc_get_color_caps(void);
// P10.54L2 (additive): explicit colour signal; call before sc_h_nvenc_configure(). Returns 0 for invalid values
// (unknown signal, HLG from an 8-bit source, non-zero reserved fields) without changing the pipeline.
SC_H_NVENC_API int         sc_h_nvenc_set_color_config(HScHNvenc handle, const ScHColorConfig* config);
// P10.54L2 (additive): colour setup actually applied after sc_h_nvenc_configure().
SC_H_NVENC_API int         sc_h_nvenc_get_color_info(HScHNvenc handle, ScHColorInfo* out_info);
// P10.54L2 (additive, diagnostics): production composite of one frame read back before NVENC.
// video_planes: tightly packed decode-format frame (NV12: W*H luma bytes + W*H/2 interleaved CbCr bytes; P010: the
// same layout in 16-bit words, code << 6). hud_bgra: W*H*4 bytes or NULL (no HUD stream); hud_premultiplied = 1 runs
// the production premultiplied -> straight pass first. out_planes receives the output frame in the same packed
// layout of the OUTPUT format (NV12 / P010). Requires sc_h_nvenc_configure() and no running export.
SC_H_NVENC_API int         sc_h_nvenc_debug_composite_frame(HScHNvenc handle, const void* video_planes, uint32_t video_bytes, const void* hud_bgra, uint32_t hud_bytes, int32_t hud_premultiplied, void* out_planes, uint32_t out_bytes);

// P10.56G (additive): timestamped streaming output capabilities and mode.
#define SC_H_NV_STREAM_CAP_NUT_TIMESTAMPS 0x01u

typedef enum ScHNvStreamMode {
    SC_H_NV_STREAM_RAW = 0, // Legacy raw Annex-B / OBU stream (no per-packet timestamps)
    SC_H_NV_STREAM_NUT = 1  // Self-contained NUT container stream carrying exact NVENC outputTimeStamp PTS
} ScHNvStreamMode;

#pragma pack(push, 1)
typedef struct ScHNvStreamConfig {
    uint32_t struct_size;    // sizeof(ScHNvStreamConfig)
    uint32_t mode;           // ScHNvStreamMode
    uint32_t write_header;   // 1 = emit container headers before packet 0; 0 = continuation segment
    uint32_t pts_offset;     // Base output frame index added to session frame index for inputTimeStamp
    uint32_t reserved[4];    // Must be zero
} ScHNvStreamConfig;
#pragma pack(pop)

SC_H_NVENC_API uint32_t    sc_h_nvenc_get_stream_caps(void);
SC_H_NVENC_API int         sc_h_nvenc_set_stream_config(HScHNvenc handle, const ScHNvStreamConfig* config);

#ifdef __cplusplus
}
#endif

#endif // SC_H_NVENC_API_H
