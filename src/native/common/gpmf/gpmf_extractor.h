#pragma once

#include <string>
#include <unordered_set>
#include <vector>
#include <cstdint>

struct GpsPoint {
    double timestamp; // Unix epoch seconds
    double lat;
    double lon;
    double alt;
    double speed2d;   // km/h
    double speed3d;   // km/h
    double dop;       // Dilution of Precision (NaN when absent)
    int32_t fix;      // 0 = no lock, 2 = 2D lock, 3 = 3D lock, -1 = absent
    bool has_fix = false;
    bool has_dop = false;
};

struct GpsQualitySummary {
    uint32_t raw_samples = 0;
    uint32_t valid_2d_samples = 0;
    uint32_t valid_3d_samples = 0;
    uint32_t rejected_no_fix = 0;
    uint32_t rejected_dop = 0;
    uint32_t rejected_coords = 0;
    uint32_t fix_0_count = 0;
    uint32_t fix_2_count = 0;
    uint32_t fix_3_count = 0;
    uint32_t fix_unknown_count = 0;
    bool has_fix_field = false;
    bool has_dop_field = false;
    double max_dop_threshold = 20.0;
    double first_valid_2d_ts = 0.0;
    double first_valid_3d_ts = 0.0;
    std::string gps_format = "none";
};

struct Vector3 {
    double x;
    double y;
    double z;
};

struct TimedVector3 {
    double timestamp; // Unix epoch seconds
    Vector3 vec;
};

struct TimedInt {
    double timestamp; // Unix epoch seconds
    int32_t value;
};

struct TimedDouble {
    double timestamp; // Unix epoch seconds
    double value;
};

// Raw CORI/GRAV blocks plus the metadata the hybrid compass needs (P10.61E3).
// Time synthesis stays in src/telemetry_compass_orientation.py, so the native and the
// FFmpeg readers share one time grid, one cache format and one validation.
struct OrientationBlocks {
    std::vector<double> stmp_us;    // STMP of every block
    std::vector<int64_t> counts;    // rows in every block
    std::vector<double> values;     // row-major, scaled, camera component order
    uint32_t width = 0;             // components per row
};

struct OrientationData {
    bool supported = true;          // false: unusual layout, the caller must use the FFmpeg reader
    std::string reason;
    OrientationBlocks cori;         // w, x, y, z
    OrientationBlocks grav;
    std::vector<double> gps_quality; // rows [days since 2000-01-01, seconds, DOP, fix]
    bool has_origin = false;
    double origin_stmp_us = 0.0;    // smallest GYRO/ACCL STMP
    std::vector<std::string> seen;  // every KLV key inside STRM
    std::unordered_set<uint32_t> seen_codes;  // same keys as seen, for a fast lookup
    // family ("GYRO"/"ACCL"), key ("ORIN"/"ORIO"/"SIUN"), raw bytes of the first occurrence
    struct StreamTag { std::string family, key, raw; };
    std::vector<StreamTag> tags;
};

struct GpmfResult {
    OrientationData orientation;

    // GPS & derived navigation
    std::vector<GpsPoint> gps;                      // All decoded GPS points (including fix=0 for diagnostics)
    std::vector<GpsPoint> valid_gps_2d;             // Fix/DOP-qualified 2D/3D points
    std::vector<TimedDouble> speed_2d;              // (timestamp, km/h) from valid 2D/3D points
    std::vector<TimedDouble> speed_3d;              // (timestamp, km/h) from valid 3D points
    std::vector<TimedDouble> altitude;              // (timestamp, m) from valid 3D points
    std::vector<TimedDouble> cumulative_distance;   // (timestamp, metres) 2D, gap-safe
    std::vector<TimedDouble> cumulative_distance_3d;// (timestamp, metres) 3D, gap-safe
    std::vector<TimedDouble> heading;               // (timestamp, degrees)
    std::vector<TimedDouble> slope;                 // (timestamp, percent)
    std::vector<size_t> gps_2d_segment_start_indices;
    std::vector<size_t> gps_3d_segment_start_indices;
    std::vector<size_t> speed_2d_segment_start_indices;
    std::vector<size_t> speed_3d_segment_start_indices;
    std::vector<size_t> alt_segment_start_indices;
    double gps_2d_trailing_no_fix_after = 0.0;      // Unix ts after which trailing fix=0 occurred (0 = none)
    double gps_3d_trailing_no_fix_after = 0.0;
    GpsQualitySummary gps_quality;

    // Motion & Orientation
    std::vector<TimedVector3> accl;
    std::vector<TimedVector3> gyro;
    std::vector<TimedVector3> grav;
    std::vector<TimedVector3> cori;

    // Camera settings
    std::vector<TimedInt> isoe;
    std::vector<TimedInt> shut;
    std::vector<TimedDouble> tmpc;

    std::vector<std::string> present_channels;
    
    // Metadata
    double start_dt_utc = 0.0;
    std::string start_dt_str;
    // P10.51 chapter anchor diagnostics (identical rule in src/multifile.py)
    std::string anchor_method;
    double session_offset_s = 0.0;
    bool stmp_realtime = true;
    std::string camera_model;
    double duration_sec = 0.0;
    uint32_t payload_count = 0;
    uint32_t raw_accl_tmpc = 0;
    uint32_t raw_gyro_tmpc = 0;
    bool success = false;
    std::string error_message;
};

GpmfResult ExtractGpmfData(const std::string& mp4_path, bool metadata_only = false);

// CORI/GRAV only, for a project whose other telemetry comes from the disk cache.
bool ExtractOrientationData(const std::string& mp4_path, OrientationData& out, std::string& error);

// Body->world quaternion integration with gated gravity correction. Same operations, in the same
// order, as src/telemetry_compass_hybrid.integrate_segment_python. rates/accel: n rows of 3.
void IntegrateGyroAttitude(const double* ts, const double* rates, const double* accel, size_t n,
                           const double q0[4], double* quats);

// Short time-constant GPS correction, same as telemetry_compass_hybrid.apply_reference_python.
// observations: m rows of [ts, heading, speed_kmh, good]; oi: index of the last row at or before ts.
void ApplyReferenceCorrection(const double* ts, double* predicted, uint8_t* permitted, const int64_t* oi, size_t n,
                              const double* observations, size_t m, double calibration_end_ts,
                              double min_speed_kmh, double mount_offset_deg);
