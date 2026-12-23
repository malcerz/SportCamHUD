#include "gpmf_extractor.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <algorithm>
#include <utility>
#include <vector>

#include "GPMF_parser.h"
#include "demo/GPMF_mp4reader.h"

namespace {

constexpr double GPS_EPOCH_UNIX = 946684800.0; // 2000-01-01 00:00:00 UTC
constexpr double QUICKTIME_EPOCH_OFFSET = 2082844800.0; // 1904-01-01 to 1970-01-01
constexpr double PI = 3.14159265358979323846;
constexpr double DEG2RAD = PI / 180.0;
constexpr double RAD2DEG = 180.0 / PI;
constexpr double EARTH_RADIUS_M = 6371000.0;

// Unified GPMF GPS fix/DOP validation constants (P10.53C — identical rule in src/telemetry_extract.py).
constexpr double MAX_VALID_GPS_DOP = 20.0;
constexpr double MAX_GPS_SPEED_KMH = 500.0;
constexpr double MAX_GPS_STEP_DT_S = 3.0;
constexpr double MAX_GPS_VERT_RATE_MPS = 35.0;
constexpr double MIN_GPS_3D_HORIZ_M = 0.2;
constexpr double TRAILING_NO_FIX_GRACE_S = 0.5;

bool IsValidCoords(double lat, double lon) {
    return std::isfinite(lat) && std::isfinite(lon) &&
           lat >= -90.0 && lat <= 90.0 && lon >= -180.0 && lon <= 180.0 &&
           !(lat == 0.0 && lon == 0.0);
}

bool IsValidDop(const GpsPoint& pt) {
    if (!pt.has_dop) return true;
    return std::isfinite(pt.dop) && pt.dop >= 0.0 && pt.dop <= MAX_VALID_GPS_DOP;
}

bool IsValidFix2D(const GpsPoint& pt) {
    if (!IsValidCoords(pt.lat, pt.lon)) return false;
    if (!IsValidDop(pt)) return false;
    if (!pt.has_fix) return true;
    return pt.fix == 2 || pt.fix == 3;
}

bool IsValidFix3D(const GpsPoint& pt) {
    if (!IsValidCoords(pt.lat, pt.lon)) return false;
    if (!IsValidDop(pt)) return false;
    if (!pt.has_fix) return true;
    return pt.fix == 3;
}

struct VectorBlock {
    uint64_t stmp = 0;
    uint32_t tsmp = 0;
    std::vector<Vector3> samples;
};

struct IntBlock {
    uint64_t stmp = 0;
    uint32_t tsmp = 0;
    std::vector<int32_t> samples;
};

struct DoubleBlock {
    uint64_t stmp = 0;
    uint32_t tsmp = 0;
    std::vector<double> samples;
};

double HaversineM(double lat1, double lon1, double lat2, double lon2) {
    double phi1 = lat1 * DEG2RAD;
    double phi2 = lat2 * DEG2RAD;
    double dphi = (lat2 - lat1) * DEG2RAD;
    double dlambda = (lon2 - lon1) * DEG2RAD;
    double a = std::sin(dphi * 0.5) * std::sin(dphi * 0.5) +
               std::cos(phi1) * std::cos(phi2) *
               std::sin(dlambda * 0.5) * std::sin(dlambda * 0.5);
    double c = 2.0 * std::atan2(std::sqrt(a), std::sqrt(1.0 - a));
    return EARTH_RADIUS_M * c;
}

double CalculateBearing(double lat1, double lon1, double lat2, double lon2) {
    double phi1 = lat1 * DEG2RAD;
    double phi2 = lat2 * DEG2RAD;
    double dlambda = (lon2 - lon1) * DEG2RAD;
    double y = std::sin(dlambda) * std::cos(phi2);
    double x = std::cos(phi1) * std::sin(phi2) -
               std::sin(phi1) * std::cos(phi2) * std::cos(dlambda);
    double b = std::atan2(y, x) * RAD2DEG;
    return std::fmod(b + 360.0, 360.0);
}

// Format unix epoch seconds to ISO UTC datetime string "YYYY-MM-DD HH:MM:SS.mmm"
std::string FormatUtcIso(double ts) {
    if (ts <= 0.0) return "";
    time_t sec = (time_t)std::floor(ts);
    int ms = (int)std::round((ts - std::floor(ts)) * 1000.0);
    if (ms >= 1000) { sec += 1; ms -= 1000; }
    tm tm_utc;
#ifdef _WIN32
    gmtime_s(&tm_utc, &sec);
#else
    gmtime_r(&sec, &tm_utc);
#endif
    char buf[64];
    std::snprintf(buf, sizeof(buf), "%04d-%02d-%02d %02d:%02d:%02d.%03d",
                  tm_utc.tm_year + 1900, tm_utc.tm_mon + 1, tm_utc.tm_mday,
                  tm_utc.tm_hour, tm_utc.tm_min, tm_utc.tm_sec, ms);
    return std::string(buf);
}

// P10.51 chapter time anchor.  GoPro STMP counts from the start of the
// recording *session*; a chapter file (GX02..) therefore starts at a large
// STMP.  The file-local position of a sample is STMP - session_offset, where
// session_offset is the smallest STMP of the file's first payload when that
// exceeds CHAPTER_STMP_MIN_S (0 for a first chapter).  STMP only maps to media
// time when it advances in real time between payload 0 and 1 (not TimeWarp /
// timelapse); otherwise the local position is unknown and taken as 0.
// The SAME rule is implemented in src/multifile.py (_stmp_time_base).
constexpr double CHAPTER_STMP_MIN_S = 2.0;
constexpr double REALTIME_STMP_MIN_S = 0.5;
constexpr double REALTIME_STMP_MAX_S = 2.0;

// Smallest STMP (microseconds) of payload p, or -1 when the payload has none.
double MinStmpOfPayload(size_t mp4, uint32_t p) {
    uint32_t size = GetPayloadSize(mp4, p);
    size_t res = GetPayloadResource(mp4, 0, size);
    uint32_t* payload = GetPayload(mp4, res, p);
    double best = -1.0;
    GPMF_stream ms;
    if (payload && GPMF_Init(&ms, payload, size) == GPMF_OK) {
        while (GPMF_FindNext(&ms, STR2FOURCC("STMP"), (GPMF_LEVELS)(GPMF_RECURSE_LEVELS | GPMF_TOLERANT)) == GPMF_OK) {
            double v = (double)BYTESWAP64(*(uint64_t*)GPMF_RawData(&ms));
            if (best < 0.0 || v < best) best = v;
        }
    }
    FreePayloadResource(mp4, res);
    return best;
}

// --- P10.61E3: CORI/GRAV for the hybrid compass ---------------------------------------------
// Walks the KLV tree exactly like src/telemetry_gpmf_new.parse_gpmf_tree (DEVC -> STRM -> leaf).

struct Klv {
    const uint8_t* data = nullptr;
    uint32_t size = 0;      // bytes per repeat
    uint32_t repeat = 0;
    char type = 0;
    bool found = false;
    uint32_t bytes() const { return size * repeat; }
};

uint32_t TypeSize(char t) {
    switch (t) {
    case 's': case 'S': return 2;
    case 'l': case 'L': case 'f': return 4;
    case 'd': return 8;
    default: return 0;
    }
}

double ReadBE(const uint8_t* p, char t) {
    uint64_t v = 0;
    const uint32_t n = TypeSize(t);
    for (uint32_t i = 0; i < n; i++) v = (v << 8) | p[i];
    switch (t) {
    case 's': return (double)(int16_t)v;
    case 'S': return (double)(uint16_t)v;
    case 'l': return (double)(int32_t)v;
    case 'L': return (double)(uint32_t)v;
    case 'f': { uint32_t b = (uint32_t)v; float f; std::memcpy(&f, &b, 4); return (double)f; }
    case 'd': { double d; std::memcpy(&d, &v, 8); return d; }
    default: return std::nan("");
    }
}

// Reads one KLV header at off; false at the end or when the element overruns its parent.
bool NextKlv(const uint8_t* buf, size_t end, size_t& off, char key[5], Klv& out) {
    if (off + 8 > end) return false;
    std::memcpy(key, buf + off, 4);
    key[4] = 0;
    out.type = (char)buf[off + 4];
    out.size = buf[off + 5];
    out.repeat = ((uint32_t)buf[off + 6] << 8) | buf[off + 7];
    const size_t start = off + 8;
    if (start + out.bytes() > end) return false;
    out.data = buf + start;
    out.found = true;
    off = start + ((out.bytes() + 3u) & ~3u);
    return true;
}

// Scale values of a STRM; empty = no SCAL (scale 1).
bool ReadScale(const Klv& scal, std::vector<double>& out) {
    out.clear();
    if (!scal.found) return true;
    const uint32_t ts = TypeSize(scal.type);
    if (!ts || !scal.bytes() || scal.bytes() % ts) return false;
    for (uint32_t i = 0; i < scal.bytes() / ts; i++) out.push_back(ReadBE(scal.data + i * ts, scal.type));
    return true;
}

constexpr uint32_t FourCC(const char* k) {
    return (uint32_t)(uint8_t)k[0] << 24 | (uint32_t)(uint8_t)k[1] << 16 | (uint32_t)(uint8_t)k[2] << 8 | (uint8_t)k[3];
}

void CollectOrientation(const uint8_t* payload, size_t bytes, OrientationData& out) {
    if (!out.supported) return;
    auto unsupported = [&](const char* why) { out.supported = false; out.reason = why; };
    size_t off = 0;
    char key[5];
    Klv dev;
    while (off < bytes) {
        if (!NextKlv(payload, bytes, off, key, dev)) return unsupported("truncated GPMF block");
        if (dev.type != 0) continue;                      // zero padding or a stray leaf
        size_t doff = 0;
        Klv strm;
        while (NextKlv(dev.data, dev.bytes(), doff, key, strm)) {
            if (std::strcmp(key, "STRM") != 0) continue;
            Klv stmp, scal, type, gyro, accl, cori, grav, gps9, orin, orio, siun;
            size_t soff = 0;
            Klv leaf;
            while (NextKlv(strm.data, strm.bytes(), soff, key, leaf)) {
                const uint32_t name = FourCC(key);
                if (out.seen_codes.insert(name).second) out.seen.push_back(key);
                if (name == FourCC("STMP")) stmp = leaf;
                else if (name == FourCC("SCAL")) scal = leaf;
                else if (name == FourCC("TYPE")) type = leaf;
                else if (name == FourCC("GYRO")) gyro = leaf;
                else if (name == FourCC("ACCL")) accl = leaf;
                else if (name == FourCC("CORI")) cori = leaf;
                else if (name == FourCC("GRAV")) grav = leaf;
                else if (name == FourCC("GPS9")) gps9 = leaf;
                else if (name == FourCC("ORIN")) orin = leaf;
                else if (name == FourCC("ORIO")) orio = leaf;
                else if (name == FourCC("SIUN")) siun = leaf;
            }
            const bool wanted = gyro.found || accl.found || cori.found || grav.found || gps9.found;
            if (!wanted || !stmp.found) continue;
            if (stmp.type != 'J' || stmp.bytes() != 8) return unsupported("unexpected STMP type");
            uint64_t raw_stmp = 0;
            for (int i = 0; i < 8; i++) raw_stmp = (raw_stmp << 8) | stmp.data[i];
            const double stamp = (double)raw_stmp;

            for (const char* family : {"GYRO", "ACCL"}) {
                if (!(family[0] == 'G' ? gyro.found : accl.found)) continue;
                if (!out.has_origin || stamp < out.origin_stmp_us) out.origin_stmp_us = stamp;
                out.has_origin = true;
                bool known = false;
                for (const auto& t : out.tags) known = known || t.family == family;
                if (known) continue;
                out.tags.push_back({family, "", ""});      // first occurrence only, even without tags
                const std::pair<const char*, const Klv*> tags[] = {{"ORIN", &orin}, {"ORIO", &orio}, {"SIUN", &siun}};
                for (const auto& t : tags) {
                    if (!t.second->found) continue;
                    if (t.second->type != 'c') return unsupported("unexpected axis/unit tag type");
                    out.tags.push_back({family, t.first, std::string((const char*)t.second->data, t.second->bytes())});
                }
            }

            std::vector<double> scale;
            if ((cori.found || grav.found || gps9.found) && !ReadScale(scal, scale)) return unsupported("unexpected SCAL type");
            for (int k = 0; k < 2; k++) {
                const Klv& node = k ? grav : cori;
                OrientationBlocks& blocks = k ? out.grav : out.cori;
                if (!node.found) continue;
                const uint32_t ts = TypeSize(node.type);
                if (!ts || !node.repeat || !node.size || node.size % ts) return unsupported("unexpected CORI/GRAV type");
                const uint32_t width = node.size / ts;
                if (blocks.width && blocks.width != width) return unsupported("CORI/GRAV width changed");
                if (scale.size() > 1 && scale.size() != width) return unsupported("CORI/GRAV scale count");
                blocks.width = width;
                blocks.stmp_us.push_back(stamp);
                blocks.counts.push_back(node.repeat);
                for (uint32_t r = 0; r < node.repeat; r++) {
                    for (uint32_t c = 0; c < width; c++) {
                        const double raw = ReadBE(node.data + r * node.size + c * ts, node.type);
                        const double div = scale.empty() ? 1.0 : scale[scale.size() == 1 ? 0 : c];
                        blocks.values.push_back(raw / div);
                    }
                }
            }
            if (gps9.found && type.found) {
                uint32_t offsets[9], pos = 0;
                if (type.bytes() != 9 || scale.size() != 9) return unsupported("unexpected GPS9 layout");
                for (int i = 0; i < 9; i++) {
                    const uint32_t ts = TypeSize((char)type.data[i]);
                    if (!ts) return unsupported("unexpected GPS9 field type");
                    offsets[i] = pos;
                    pos += ts;
                }
                for (uint32_t r = 0; r < gps9.bytes() / pos; r++) {
                    for (int i = 5; i < 9; i++) {
                        out.gps_quality.push_back(ReadBE(gps9.data + r * pos + offsets[i], (char)type.data[i]) / scale[i]);
                    }
                }
            }
        }
    }
}

} // anonymous namespace

bool ExtractOrientationData(const std::string& mp4_path, OrientationData& out, std::string& error) {
    size_t mp4 = OpenMP4Source((char*)mp4_path.c_str(), MOV_GPMF_TRAK_TYPE, MOV_GPMF_TRAK_SUBTYPE, 0);
    if (!mp4) {
        error = "Failed to open MP4 GPMF track";
        return false;
    }
    const uint32_t payloads = GetNumberPayloads(mp4);
    size_t res = 0;
    bool ok = payloads > 0;
    for (uint32_t p = 0; ok && p < payloads && out.supported; p++) {
        const uint32_t size = GetPayloadSize(mp4, p);
        res = GetPayloadResource(mp4, res, size);
        uint32_t* payload = GetPayload(mp4, res, p);
        if (payload) CollectOrientation((const uint8_t*)payload, size, out);
        else ok = false;
    }
    if (res) FreePayloadResource(mp4, res);
    CloseSource(mp4);
    if (!ok) error = "Incomplete GPMF track";
    return ok;
}

void IntegrateGyroAttitude(const double* ts, const double* r, const double* a, size_t n,
                           const double q0[4], double* quats) {
    double qw = q0[0], qx = q0[1], qy = q0[2], qz = q0[3];
    if (n) { quats[0] = qw; quats[1] = qx; quats[2] = qy; quats[3] = qz; }
    auto step = [&](double dqw, double dqx, double dqy, double dqz) {
        const double nw = qw*dqw - qx*dqx - qy*dqy - qz*dqz;
        const double nx = qw*dqx + qx*dqw + qy*dqz - qz*dqy;
        const double ny = qw*dqy - qx*dqz + qy*dqw + qz*dqx;
        const double nz = qw*dqz + qx*dqy - qy*dqx + qz*dqw;
        const double inv = 1.0 / std::sqrt(nw*nw + nx*nx + ny*ny + nz*nz);
        qw = nw * inv; qx = nx * inv; qy = ny * inv; qz = nz * inv;
    };
    for (size_t i = 1; i < n; i++) {
        const double dt = ts[i] - ts[i-1];
        const double om_x = 0.5 * (r[3*(i-1)] + r[3*i]);
        const double om_y = 0.5 * (r[3*(i-1)+1] + r[3*i+1]);
        const double om_z = 0.5 * (r[3*(i-1)+2] + r[3*i+2]);
        const double angle = std::sqrt(om_x*om_x + om_y*om_y + om_z*om_z) * dt;
        const double half = angle * 0.5;
        const double s = angle > 1e-12 ? std::sin(half) * dt / angle : dt * 0.5;
        step(std::cos(half), om_x * s, om_y * s, om_z * s);

        const double ax = a[3*i], ay = a[3*i+1], az = a[3*i+2];
        const double an = std::sqrt(ax*ax + ay*ay + az*az);
        if (an >= 8.3 && an <= 11.3) {
            const double ex = 2.0 * (-qw*qy + qz*qx);
            const double ey = 2.0 * (qw*qx + qz*qy);
            const double ez = 1.0 - 2.0 * (qx*qx + qy*qy);
            const double inv_an = 1.0 / an;
            const double cx = ax * inv_an, cy = ay * inv_an, cz = az * inv_an;
            const double k = 0.25 * dt;
            step(1.0, (cy*ez - cz*ey) * k, (cz*ex - cx*ez) * k, (cx*ey - cy*ex) * k);
        }
        double* q = quats + 4*i;
        q[0] = qw; q[1] = qx; q[2] = qy; q[3] = qz;
    }
}

void ApplyReferenceCorrection(const double* ts, double* predicted, uint8_t* permitted, const int64_t* oi, size_t n,
                              const double* obs, size_t m, double calibration_end_ts,
                              double min_speed_kmh, double mount_offset_deg) {
    double correction = 0.0, target = 0.0, last_good = calibration_end_ts;
    int64_t previous = -1;
    for (size_t k = 0; k < n; k++) {
        const double t = ts[k];
        if (t < calibration_end_ts) continue;
        const int64_t j = oi[k];
        if (j >= 0 && j < (int64_t)m && j != previous) {
            previous = j;
            const double* row = obs + 4*j;
            if (row[3] != 0.0 && std::isfinite(row[1]) && row[2] >= min_speed_kmh) {
                // numpy/Python modulo: the result has the sign of the divisor.
                double w = std::fmod(row[1] + mount_offset_deg - predicted[k] - correction + 180.0, 360.0);
                if (w < 0.0) w += 360.0;
                const double innovation = w - 180.0;
                if (std::fabs(innovation) <= 25.0) {
                    target = correction + innovation;
                    last_good = t;
                }
            }
        }
        const double dt = k ? ts[k] - ts[k-1] : 0.0;
        correction += (1.0 - std::exp(-dt / 2.0)) * (target - correction);
        predicted[k] += correction;
        permitted[k] = (t - last_good) <= 10.0;
    }
}

GpmfResult ExtractGpmfData(const std::string& mp4_path, bool metadata_only) {
    GpmfResult result;

    size_t mp4 = OpenMP4Source((char*)mp4_path.c_str(), MOV_GPMF_TRAK_TYPE, MOV_GPMF_TRAK_SUBTYPE, 0);
    if (!mp4) {
        result.success = false;
        result.error_message = "Failed to open MP4 GPMF track in: " + mp4_path;
        return result;
    }

    uint32_t payloads = GetNumberPayloads(mp4);
    result.payload_count = payloads;
    if (payloads == 0) {
        CloseSource(mp4);
        result.success = false;
        result.error_message = "No GPMF payloads found in: " + mp4_path;
        return result;
    }

    result.duration_sec = GetDuration(mp4);

    std::vector<GpsPoint> raw_gps;
    std::vector<VectorBlock> accl_blocks;
    std::vector<VectorBlock> gyro_blocks;
    std::vector<VectorBlock> grav_blocks;
    std::vector<VectorBlock> cori_blocks;
    std::vector<IntBlock> isoe_blocks;
    std::vector<IntBlock> shut_blocks;
    std::vector<DoubleBlock> tmpc_blocks;

    uint32_t raw_accl_tmpc_count = 0;
    uint32_t raw_gyro_tmpc_count = 0;

    double first_gpsu_ts = 0.0;
    // The first valid GPS9 sample may occur well after video frame 0 (GPS
    // lock).  Keep its absolute time and GPMF-local STMP position so the
    // anchor remains on the video timeline instead of shifting all dynamic
    // streams to the GPS-lock instant.
    double first_gps9_abs_ts = 0.0;
    double first_gps9_local_s = 0.0;
    double first_gpsu_local_s = 0.0;

    // P10.51: file-local STMP base (see MinStmpOfPayload).
    const double stmp_p0 = MinStmpOfPayload(mp4, 0);
    const double stmp_p1 = payloads > 1 ? MinStmpOfPayload(mp4, 1) : -1.0;
    const double session_offset_s = (stmp_p0 >= 0.0 && stmp_p0 / 1000000.0 >= CHAPTER_STMP_MIN_S)
        ? stmp_p0 / 1000000.0 : 0.0;
    bool stmp_realtime = true;
    if (stmp_p0 >= 0.0 && stmp_p1 >= 0.0) {
        const double d = (stmp_p1 - stmp_p0) / 1000000.0;
        stmp_realtime = d >= REALTIME_STMP_MIN_S && d <= REALTIME_STMP_MAX_S;
    }
    result.session_offset_s = session_offset_s;
    result.stmp_realtime = stmp_realtime;
    char camera_name[64] = {0};

    size_t res = 0;
    GPMF_stream ms;

    for (uint32_t p = 0; p < payloads; p++) {
        if (metadata_only && p >= 20 && (first_gps9_abs_ts > 0.0 || raw_gps.size() > 0)) { break; }
        if (metadata_only && p > 2000) { break; }

        uint32_t payloadsize = GetPayloadSize(mp4, p);
        res = GetPayloadResource(mp4, res, payloadsize);
        uint32_t* payload = GetPayload(mp4, res, p);
        if (!payload) {
            result.orientation.supported = false;
            result.orientation.reason = "unreadable GPMF payload";
            continue;
        }
        if (!metadata_only) CollectOrientation((const uint8_t*)payload, payloadsize, result.orientation);

        if (GPMF_Init(&ms, payload, payloadsize) != GPMF_OK) continue;

        // Camera name
        if (camera_name[0] == 0) {
            GPMF_DeviceName(&ms, camera_name, sizeof(camera_name));
        }

        DoubleBlock payload_tmpc_accl;
        bool has_tmpc_accl = false;
        DoubleBlock payload_tmpc_gyro;
        bool has_tmpc_gyro = false;
        DoubleBlock payload_tmpc_standalone;
        bool has_tmpc_standalone = false;

        // Iterate through all STRM blocks
        while (GPMF_FindNext(&ms, STR2FOURCC("STRM"), (GPMF_LEVELS)(GPMF_RECURSE_LEVELS | GPMF_TOLERANT)) == GPMF_OK) {
            GPMF_stream strm = ms;
            if (GPMF_SeekToSamples(&strm) == GPMF_OK) {
                uint32_t key = GPMF_Key(&strm);
                uint32_t samples = GPMF_PayloadSampleCount(&strm);
                uint32_t elements = GPMF_ElementsInStruct(&strm);

                if (samples == 0) continue;

                char fourcc[5];
                fourcc[0] = (char)((key >> 0) & 0xff);
                fourcc[1] = (char)((key >> 8) & 0xff);
                fourcc[2] = (char)((key >> 16) & 0xff);
                fourcc[3] = (char)((key >> 24) & 0xff);
                fourcc[4] = '\0';
                result.present_channels.push_back(std::string(fourcc));

                // 1. GPS9
                if (key == STR2FOURCC("GPS9")) {
                    result.gps_quality.gps_format = "GPS9";
                    GPMF_stream find_stream = strm;
                    uint64_t stmp = 0;
                    if (GPMF_FindPrev(&find_stream, STR2FOURCC("STMP"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        stmp = BYTESWAP64(*(uint64_t*)GPMF_RawData(&find_stream));
                    }
                    std::vector<double> buf(samples * elements);
                    if (GPMF_ScaledData(&strm, buf.data(), (uint32_t)(buf.size() * sizeof(double)), 0, samples, GPMF_TYPE_DOUBLE) == GPMF_OK) {
                        for (uint32_t s = 0; s < samples; s++) {
                            double lat = buf[s * elements + 0];
                            double lon = buf[s * elements + 1];
                            double alt = buf[s * elements + 2];
                            double s2d = buf[s * elements + 3] * 3.6; // m/s -> km/h
                            double s3d = buf[s * elements + 4] * 3.6;
                            double days = buf[s * elements + 5];
                            double secs = buf[s * elements + 6];
                            double dop = buf[s * elements + 7];
                            double fix = buf[s * elements + 8];

                            // GoPro emits pre-GPS-lock GPS9 samples as (0,0).
                            // They are numerically in range but carry no
                            // absolute position/time and must not become the
                            // global telemetry anchor (GX010246 exposes this
                            // as stale 2021 blocks before the real 2026 data).
                            // Note: time anchor preserves P10.51 rule (do NOT shift
                            // film anchor to first valid fix; preserve IMU/DST/chapter sync).
                            if (IsValidCoords(lat, lon)) {
                                double ts = GPS_EPOCH_UNIX + days * 86400.0 + secs;
                                if (first_gps9_abs_ts <= 0.0) {
                                    first_gps9_abs_ts = ts;
                                    // File-local position of this sample (P10.51): STMP is
                                    // session-relative in chapter files.
                                    first_gps9_local_s = stmp_realtime
                                        ? ((double)stmp / 1000000.0 - session_offset_s) + (double)s * 0.1
                                        : 0.0;
                                }
                                int32_t fix_int = std::isfinite(fix) ? (int32_t)std::llround(fix) : 0;
                                raw_gps.push_back({ts, lat, lon, alt, s2d, s3d, dop, fix_int, true, true});
                            }
                        }
                    }
                }
                // 2. GPS5 (Hero 5/6/7/8/9/10/11 legacy)
                else if (key == STR2FOURCC("GPS5")) {
                    if (result.gps_quality.gps_format == "none") {
                        result.gps_quality.gps_format = "GPS5";
                    }
                    // Check GPSU in same STRM
                    GPMF_stream find_stream = strm;
                    if (first_gpsu_ts <= 0.0 && GPMF_FindPrev(&find_stream, STR2FOURCC("GPSU"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        char* u = (char*)GPMF_RawData(&find_stream);
                        int year, month, day, hour, min, sec;
                        float fsec = 0;
                        if (std::sscanf(u, "%02d%02d%02d%02d%02d%f", &year, &month, &day, &hour, &min, &fsec) == 6) {
                            tm t{};
                            t.tm_year = year + 100; // 2000+
                            t.tm_mon = month - 1;
                            t.tm_mday = day;
                            t.tm_hour = hour;
                            t.tm_min = min;
                            t.tm_sec = (int)fsec;
#ifdef _WIN32
                            first_gpsu_ts = (double)_mkgmtime(&t) + (fsec - (int)fsec);
#else
                            first_gpsu_ts = (double)timegm(&t) + (fsec - (int)fsec);
#endif
                            // GPSU belongs to this STRM's STMP instant (P10.51).
                            GPMF_stream stmp_stream = strm;
                            uint64_t gpsu_stmp = 0;
                            if (stmp_realtime && GPMF_FindPrev(&stmp_stream, STR2FOURCC("STMP"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                                gpsu_stmp = BYTESWAP64(*(uint64_t*)GPMF_RawData(&stmp_stream));
                                first_gpsu_local_s = (double)gpsu_stmp / 1000000.0 - session_offset_s;
                            }
                        }
                    }
                    // Read GPSF (fix: 0=none, 2=2D, 3=3D) and GPSP (DOP * 100) from same STRM
                    bool gps5_has_fix = false;
                    int32_t gps5_fix = -1;
                    GPMF_stream gpsf_stream = strm;
                    if (GPMF_FindPrev(&gpsf_stream, STR2FOURCC("GPSF"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        double fix_val = 0.0;
                        if (GPMF_ScaledData(&gpsf_stream, &fix_val, sizeof(double), 0, 1, GPMF_TYPE_DOUBLE) == GPMF_OK &&
                            std::isfinite(fix_val)) {
                            gps5_fix = (int32_t)std::llround(fix_val);
                            gps5_has_fix = true;
                        }
                    }
                    bool gps5_has_dop = false;
                    double gps5_dop = std::nan("");
                    GPMF_stream gpsp_stream = strm;
                    if (GPMF_FindPrev(&gpsp_stream, STR2FOURCC("GPSP"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        double dop_raw = 0.0;
                        if (GPMF_ScaledData(&gpsp_stream, &dop_raw, sizeof(double), 0, 1, GPMF_TYPE_DOUBLE) == GPMF_OK &&
                            std::isfinite(dop_raw)) {
                            // GPMF spec: GPSP is Dilution of Precision * 100 (e.g. 500 = DOP 5.0, 9999 = 99.99)
                            gps5_dop = dop_raw / 100.0;
                            gps5_has_dop = true;
                        }
                    }
                    double in_time = 0, out_time = 0;
                    GetPayloadTime(mp4, p, &in_time, &out_time);
                    // Media time 0 of this file = GPSU - its file-local position.
                    double base_time = first_gpsu_ts > 0.0 ? ((first_gpsu_ts - first_gpsu_local_s) + in_time) : in_time;
                    double dt_step = samples > 1 ? ((double)(out_time - in_time) / samples) : 0.05;

                    std::vector<double> buf(samples * elements);
                    if (GPMF_ScaledData(&strm, buf.data(), (uint32_t)(buf.size() * sizeof(double)), 0, samples, GPMF_TYPE_DOUBLE) == GPMF_OK) {
                        for (uint32_t s = 0; s < samples; s++) {
                            double lat = buf[s * elements + 0];
                            double lon = buf[s * elements + 1];
                            double alt = buf[s * elements + 2];
                            double s2d = buf[s * elements + 3] * 3.6;
                            double s3d = buf[s * elements + 4] * 3.6;
                            if (IsValidCoords(lat, lon)) {
                                double ts = base_time + s * dt_step;
                                raw_gps.push_back({ts, lat, lon, alt, s2d, s3d, gps5_dop, gps5_fix, gps5_has_fix, gps5_has_dop});
                            }
                        }
                    }
                }
                // 3. Motion vectors: ACCL, GYRO, GRAV, CORI
                else if ((key == STR2FOURCC("ACCL") || key == STR2FOURCC("GYRO") ||
                          key == STR2FOURCC("GRAV") || key == STR2FOURCC("CORI")) && elements >= 3) {
                    GPMF_stream find_stream = strm;
                    uint64_t stmp = 0;
                    uint32_t tsmp = 0;
                    if (GPMF_FindPrev(&find_stream, STR2FOURCC("STMP"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        stmp = BYTESWAP64(*(uint64_t*)GPMF_RawData(&find_stream));
                    }
                    find_stream = strm;
                    if (GPMF_FindPrev(&find_stream, STR2FOURCC("TSMP"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        tsmp = BYTESWAP32(*(uint32_t*)GPMF_RawData(&find_stream));
                    }
                    std::vector<double> buf(samples * elements);
                    if (GPMF_ScaledData(&strm, buf.data(), (uint32_t)(buf.size() * sizeof(double)), 0, samples, GPMF_TYPE_DOUBLE) == GPMF_OK) {
                        VectorBlock block;
                        block.stmp = stmp;
                        block.tsmp = tsmp;
                        block.samples.reserve(samples);
                        for (uint32_t s = 0; s < samples; s++) {
                            // GoPro raw coordinate order is ZXY -> convert to canonical XYZ:
                            // canonical.x = raw.y, canonical.y = raw.z, canonical.z = raw.x
                            double rx = buf[s * elements + 0];
                            double ry = buf[s * elements + 1];
                            double rz = buf[s * elements + 2];
                            block.samples.push_back({ry, rz, rx});
                        }
                        if (key == STR2FOURCC("ACCL")) {
                            accl_blocks.push_back(std::move(block));
                            // Extract canonical TMPC from ACCL stream (raw 32-bit big-endian float; do not scale by ACCL SCAL)
                            GPMF_stream find_tmpc = strm;
                            if (GPMF_FindPrev(&find_tmpc, STR2FOURCC("TMPC"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                                if (GPMF_RawDataSize(&find_tmpc) >= sizeof(float)) {
                                    uint32_t raw_bits = BYTESWAP32(*(uint32_t*)GPMF_RawData(&find_tmpc));
                                    float temp_c = 0.0f;
                                    std::memcpy(&temp_c, &raw_bits, sizeof(float));
                                    payload_tmpc_accl.stmp = stmp;
                                    payload_tmpc_accl.tsmp = tsmp;
                                    payload_tmpc_accl.samples.clear();
                                    payload_tmpc_accl.samples.push_back((double)temp_c);
                                    has_tmpc_accl = true;
                                    raw_accl_tmpc_count++;
                                }
                            }
                        }
                        else if (key == STR2FOURCC("GYRO")) {
                            gyro_blocks.push_back(std::move(block));
                            // Extract duplicate/fallback TMPC from GYRO stream
                            GPMF_stream find_tmpc = strm;
                            if (GPMF_FindPrev(&find_tmpc, STR2FOURCC("TMPC"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                                if (GPMF_RawDataSize(&find_tmpc) >= sizeof(float)) {
                                    uint32_t raw_bits = BYTESWAP32(*(uint32_t*)GPMF_RawData(&find_tmpc));
                                    float temp_c = 0.0f;
                                    std::memcpy(&temp_c, &raw_bits, sizeof(float));
                                    payload_tmpc_gyro.stmp = stmp;
                                    payload_tmpc_gyro.tsmp = tsmp;
                                    payload_tmpc_gyro.samples.clear();
                                    payload_tmpc_gyro.samples.push_back((double)temp_c);
                                    has_tmpc_gyro = true;
                                    raw_gyro_tmpc_count++;
                                }
                            }
                        }
                        else if (key == STR2FOURCC("GRAV")) grav_blocks.push_back(std::move(block));
                        else if (key == STR2FOURCC("CORI")) cori_blocks.push_back(std::move(block));
                    }
                }
                // 4. ISOE
                else if (key == STR2FOURCC("ISOE")) {
                    GPMF_stream find_stream = strm;
                    uint64_t stmp = 0;
                    uint32_t tsmp = 0;
                    if (GPMF_FindPrev(&find_stream, STR2FOURCC("STMP"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        stmp = BYTESWAP64(*(uint64_t*)GPMF_RawData(&find_stream));
                    }
                    find_stream = strm;
                    if (GPMF_FindPrev(&find_stream, STR2FOURCC("TSMP"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        tsmp = BYTESWAP32(*(uint32_t*)GPMF_RawData(&find_stream));
                    }
                    std::vector<double> buf(samples * elements);
                    if (GPMF_ScaledData(&strm, buf.data(), (uint32_t)(buf.size() * sizeof(double)), 0, samples, GPMF_TYPE_DOUBLE) == GPMF_OK) {
                        IntBlock block;
                        block.stmp = stmp;
                        block.tsmp = tsmp;
                        for (uint32_t s = 0; s < samples; s++) {
                            block.samples.push_back((int32_t)std::round(buf[s * elements]));
                        }
                        isoe_blocks.push_back(std::move(block));
                    }
                }
                // 5. SHUT
                else if (key == STR2FOURCC("SHUT")) {
                    GPMF_stream find_stream = strm;
                    uint64_t stmp = 0;
                    uint32_t tsmp = 0;
                    if (GPMF_FindPrev(&find_stream, STR2FOURCC("STMP"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        stmp = BYTESWAP64(*(uint64_t*)GPMF_RawData(&find_stream));
                    }
                    find_stream = strm;
                    if (GPMF_FindPrev(&find_stream, STR2FOURCC("TSMP"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        tsmp = BYTESWAP32(*(uint32_t*)GPMF_RawData(&find_stream));
                    }
                    std::vector<double> buf(samples * elements);
                    if (GPMF_ScaledData(&strm, buf.data(), (uint32_t)(buf.size() * sizeof(double)), 0, samples, GPMF_TYPE_DOUBLE) == GPMF_OK) {
                        IntBlock block;
                        block.stmp = stmp;
                        block.tsmp = tsmp;
                        for (uint32_t s = 0; s < samples; s++) {
                            double val = buf[s * elements];
                            int32_t denom = val > 1e-9 ? (int32_t)std::round(1.0 / val) : 0;
                            block.samples.push_back(denom);
                        }
                        shut_blocks.push_back(std::move(block));
                    }
                }
                // 6. TMPC (standalone stream fallback)
                else if (key == STR2FOURCC("TMPC")) {
                    GPMF_stream find_stream = strm;
                    uint64_t stmp = 0;
                    uint32_t tsmp = 0;
                    if (GPMF_FindPrev(&find_stream, STR2FOURCC("STMP"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        stmp = BYTESWAP64(*(uint64_t*)GPMF_RawData(&find_stream));
                    }
                    find_stream = strm;
                    if (GPMF_FindPrev(&find_stream, STR2FOURCC("TSMP"), GPMF_CURRENT_LEVEL) == GPMF_OK) {
                        tsmp = BYTESWAP32(*(uint32_t*)GPMF_RawData(&find_stream));
                    }
                    if (GPMF_RawDataSize(&strm) >= sizeof(float)) {
                        uint32_t raw_bits = BYTESWAP32(*(uint32_t*)GPMF_RawData(&strm));
                        float temp_c = 0.0f;
                        std::memcpy(&temp_c, &raw_bits, sizeof(float));
                        payload_tmpc_standalone.stmp = stmp;
                        payload_tmpc_standalone.tsmp = tsmp;
                        payload_tmpc_standalone.samples.clear();
                        payload_tmpc_standalone.samples.push_back((double)temp_c);
                        has_tmpc_standalone = true;
                    }
                }
            }
        }

        // Deduplicate TMPC: prefer ACCL canonical, fallback to GYRO, fallback to standalone
        if (has_tmpc_accl) {
            tmpc_blocks.push_back(std::move(payload_tmpc_accl));
        } else if (has_tmpc_gyro) {
            tmpc_blocks.push_back(std::move(payload_tmpc_gyro));
        } else if (has_tmpc_standalone) {
            tmpc_blocks.push_back(std::move(payload_tmpc_standalone));
        }
    }

    if (res) FreePayloadResource(mp4, res);
    CloseSource(mp4);

    result.camera_model = camera_name[0] ? camera_name : "GoPro";

    // Sort raw GPS points and deduplicate identical timestamps
    std::sort(raw_gps.begin(), raw_gps.end(), [](const GpsPoint& a, const GpsPoint& b) {
        return a.timestamp < b.timestamp;
    });

    std::vector<GpsPoint> deduped_gps;
    for (const auto& pt : raw_gps) {
        if (deduped_gps.empty() || std::abs(pt.timestamp - deduped_gps.back().timestamp) > 1e-4) {
            deduped_gps.push_back(pt);
        }
    }
    result.gps = std::move(deduped_gps);

    // Global timing anchor
    // Same plausibility guard as src/multifile.py: a local position outside
    // [-1 s, duration + 1 s] is unknowable -> use the GPS time itself.
    auto plausible = [&](double local_s) {
        return local_s >= -1.0 && (result.duration_sec <= 0.0 || local_s <= result.duration_sec + 1.0);
    };
    if (!plausible(first_gps9_local_s)) first_gps9_local_s = 0.0;
    if (!plausible(first_gpsu_local_s)) first_gpsu_local_s = 0.0;
    double anchor_ts = 0.0;
    if (first_gps9_abs_ts > 0.0) {
        // Align the first valid GPS9 sample to its file-local position.
        // This preserves the pre-lock interval before the first GPS sample.
        anchor_ts = first_gps9_abs_ts - first_gps9_local_s;
        result.anchor_method = "gps9_stmp_v2";
    } else if (first_gpsu_ts > 0.0) {
        anchor_ts = first_gpsu_ts - first_gpsu_local_s;
        result.anchor_method = "gpsu_stmp_v2";
    } else if (!result.gps.empty()) {
        anchor_ts = result.gps[0].timestamp;
        result.anchor_method = "first_gps_sample";
    } else {
        result.anchor_method = "none";
    }
    result.start_dt_utc = anchor_ts;
    result.start_dt_str = FormatUtcIso(anchor_ts);

    // Navigation streams derived from fix/DOP-qualified GPS (P10.53C)
    result.gps_quality.max_dop_threshold = MAX_VALID_GPS_DOP;
    result.gps_quality.raw_samples = (uint32_t)result.gps.size();

    if (!result.gps.empty()) {
        double cum_2d_m = 0.0;
        bool has_prev_2d = false;
        GpsPoint prev_2d{};
        bool had_invalid_2d = false;
        bool saw_invalid_after_2d = false;

        double cum_3d_m = 0.0;
        bool has_prev_3d = false;
        GpsPoint prev_3d{};
        bool had_invalid_3d = false;
        bool saw_invalid_after_3d = false;

        for (const auto& pt : result.gps) {
            if (pt.has_fix) {
                result.gps_quality.has_fix_field = true;
                if (pt.fix == 0) result.gps_quality.fix_0_count++;
                else if (pt.fix == 2) result.gps_quality.fix_2_count++;
                else if (pt.fix == 3) result.gps_quality.fix_3_count++;
                else result.gps_quality.fix_unknown_count++;
            } else {
                result.gps_quality.fix_unknown_count++;
            }
            if (pt.has_dop) {
                result.gps_quality.has_dop_field = true;
            }

            // --- 2D-qualified stream (position/map, 2D distance, 2D speed, heading) ---
            if (!IsValidFix2D(pt)) {
                had_invalid_2d = true;
                if (has_prev_2d) saw_invalid_after_2d = true;
                if (!IsValidCoords(pt.lat, pt.lon)) {
                    result.gps_quality.rejected_coords++;
                } else if (pt.has_fix && pt.fix != 2 && pt.fix != 3) {
                    result.gps_quality.rejected_no_fix++;
                } else if (!IsValidDop(pt)) {
                    result.gps_quality.rejected_dop++;
                }
            } else {
                saw_invalid_after_2d = false;
                bool is_gap_2d = false;
                double step_2d = 0.0;
                if (has_prev_2d) {
                    double dt_s = pt.timestamp - prev_2d.timestamp;
                    if (had_invalid_2d || dt_s > MAX_GPS_STEP_DT_S || dt_s <= 0.0) {
                        is_gap_2d = true;
                        step_2d = 0.0;
                    } else {
                        double d = HaversineM(prev_2d.lat, prev_2d.lon, pt.lat, pt.lon);
                        double max_plausible_m = std::max(500.0, dt_s * MAX_GPS_SPEED_KMH / 3.6);
                        if (!std::isfinite(d) || d > max_plausible_m) {
                            is_gap_2d = true;
                            step_2d = 0.0;
                        } else {
                            step_2d = d;
                        }
                    }
                    cum_2d_m += step_2d;
                } else {
                    result.gps_quality.first_valid_2d_ts = pt.timestamp;
                }

                if (is_gap_2d) {
                    result.gps_2d_segment_start_indices.push_back(result.valid_gps_2d.size());
                }
                result.valid_gps_2d.push_back(pt);
                result.cumulative_distance.push_back({pt.timestamp, cum_2d_m});

                double spd2 = -1.0;
                if (std::isfinite(pt.speed2d) && pt.speed2d >= 0.0 && pt.speed2d <= MAX_GPS_SPEED_KMH) {
                    spd2 = pt.speed2d;
                } else if (std::isfinite(pt.speed3d) && pt.speed3d >= 0.0 && pt.speed3d <= MAX_GPS_SPEED_KMH) {
                    spd2 = pt.speed3d;
                }
                if (spd2 >= 0.0) {
                    if (is_gap_2d && !result.speed_2d.empty()) {
                        result.speed_2d_segment_start_indices.push_back(result.speed_2d.size());
                    }
                    result.speed_2d.push_back({pt.timestamp, spd2});
                }

                // Heading (bearing) only across contiguous valid 2D segments
                if (has_prev_2d && !is_gap_2d) {
                    double brg = CalculateBearing(prev_2d.lat, prev_2d.lon, pt.lat, pt.lon);
                    result.heading.push_back({pt.timestamp, brg});
                }

                prev_2d = pt;
                has_prev_2d = true;
                had_invalid_2d = false;
            }

            // --- 3D-qualified stream (altitude, 3D speed, 3D distance, slope) ---
            if (!IsValidFix3D(pt)) {
                had_invalid_3d = true;
                if (has_prev_3d) saw_invalid_after_3d = true;
            } else {
                saw_invalid_after_3d = false;
                bool is_gap_3d = false;
                double step_3d = 0.0;
                double horiz_m = 0.0;
                if (has_prev_3d) {
                    double dt_s = pt.timestamp - prev_3d.timestamp;
                    if (had_invalid_3d || dt_s > MAX_GPS_STEP_DT_S || dt_s <= 0.0) {
                        is_gap_3d = true;
                        step_3d = 0.0;
                    } else {
                        double d_2d = HaversineM(prev_3d.lat, prev_3d.lon, pt.lat, pt.lon);
                        double max_plausible_m = std::max(500.0, dt_s * MAX_GPS_SPEED_KMH / 3.6);
                        if (!std::isfinite(d_2d) || d_2d > max_plausible_m) {
                            is_gap_3d = true;
                            step_3d = 0.0;
                        } else {
                            horiz_m = d_2d;
                            if (d_2d < MIN_GPS_3D_HORIZ_M || !std::isfinite(pt.alt) || !std::isfinite(prev_3d.alt)) {
                                step_3d = d_2d;
                            } else {
                                double dh = std::abs(pt.alt - prev_3d.alt);
                                if ((dh / dt_s) > MAX_GPS_VERT_RATE_MPS) {
                                    dh = 0.0;
                                }
                                step_3d = std::sqrt(d_2d * d_2d + dh * dh);
                            }
                        }
                    }
                    cum_3d_m += step_3d;
                } else {
                    result.gps_quality.first_valid_3d_ts = pt.timestamp;
                }

                if (is_gap_3d) {
                    result.gps_3d_segment_start_indices.push_back(result.cumulative_distance_3d.size());
                }
                result.cumulative_distance_3d.push_back({pt.timestamp, cum_3d_m});

                if (std::isfinite(pt.alt)) {
                    if (is_gap_3d && !result.altitude.empty()) {
                        result.alt_segment_start_indices.push_back(result.altitude.size());
                    }
                    result.altitude.push_back({pt.timestamp, pt.alt});
                }
                if (std::isfinite(pt.speed3d) && pt.speed3d >= 0.0 && pt.speed3d <= MAX_GPS_SPEED_KMH) {
                    if (is_gap_3d && !result.speed_3d.empty()) {
                        result.speed_3d_segment_start_indices.push_back(result.speed_3d.size());
                    }
                    result.speed_3d.push_back({pt.timestamp, pt.speed3d});
                }

                if (has_prev_3d && !is_gap_3d && std::isfinite(pt.alt) && std::isfinite(prev_3d.alt)) {
                    double slope_pct = horiz_m > 0.5 ? ((pt.alt - prev_3d.alt) / horiz_m) * 100.0 : 0.0;
                    result.slope.push_back({pt.timestamp, slope_pct});
                }

                prev_3d = pt;
                has_prev_3d = true;
                had_invalid_3d = false;
            }
        }

        result.gps_quality.valid_2d_samples = (uint32_t)result.valid_gps_2d.size();
        result.gps_quality.valid_3d_samples = (uint32_t)result.cumulative_distance_3d.size();

        if (has_prev_2d && saw_invalid_after_2d) {
            result.gps_2d_trailing_no_fix_after = prev_2d.timestamp + TRAILING_NO_FIX_GRACE_S;
        }
        if (has_prev_3d && saw_invalid_after_3d) {
            result.gps_3d_trailing_no_fix_after = prev_3d.timestamp + TRAILING_NO_FIX_GRACE_S;
        }
        if (!result.heading.empty() && !result.valid_gps_2d.empty()) {
            result.heading.insert(result.heading.begin(), {result.valid_gps_2d[0].timestamp, result.heading[0].value});
        }
        if (!result.slope.empty() && !result.cumulative_distance_3d.empty()) {
            result.slope.insert(result.slope.begin(), {result.cumulative_distance_3d[0].timestamp, result.slope[0].value});
        }
    }

    // Motion synthesis helper
    auto synthesize_vectors = [&](const std::vector<VectorBlock>& blocks) -> std::vector<TimedVector3> {
        std::vector<TimedVector3> out;
        if (blocks.empty() || anchor_ts <= 0.0) return out;
        std::vector<double> steps;
        for (size_t idx = 0; idx < blocks.size(); idx++) {
            if (idx + 1 < blocks.size()) {
                double dt = (double)(blocks[idx + 1].stmp - blocks[idx].stmp);
                if (!blocks[idx].samples.empty()) {
                    steps.push_back(dt / blocks[idx].samples.size());
                    continue;
                }
            }
            if (!steps.empty()) steps.push_back(steps.back());
            else steps.push_back(0.0);
        }
        uint64_t base_stmp = blocks[0].stmp;
        for (size_t b = 0; b < blocks.size(); b++) {
            double step_us = steps[b];
            double block_offset_s = (double)(blocks[b].stmp - base_stmp) * 1e-6;
            for (size_t s = 0; s < blocks[b].samples.size(); s++) {
                double ts = anchor_ts + block_offset_s + (s * step_us) * 1e-6;
                out.push_back({ts, blocks[b].samples[s]});
            }
        }
        return out;
    };

    result.accl = synthesize_vectors(accl_blocks);
    result.gyro = synthesize_vectors(gyro_blocks);
    result.grav = synthesize_vectors(grav_blocks);
    result.cori = synthesize_vectors(cori_blocks);

    // Timed ints synthesis helper (ISOE, SHUT)
    auto synthesize_ints = [&](const std::vector<IntBlock>& blocks) -> std::vector<TimedInt> {
        std::vector<TimedInt> out;
        if (blocks.empty() || anchor_ts <= 0.0) return out;
        std::vector<double> steps;
        for (size_t idx = 0; idx < blocks.size(); idx++) {
            if (idx + 1 < blocks.size()) {
                double dt = (double)(blocks[idx + 1].stmp - blocks[idx].stmp);
                if (!blocks[idx].samples.empty()) {
                    steps.push_back(dt / blocks[idx].samples.size());
                    continue;
                }
            }
            if (!steps.empty()) steps.push_back(steps.back());
            else steps.push_back(0.0);
        }
        uint64_t base_stmp = blocks[0].stmp;
        for (size_t b = 0; b < blocks.size(); b++) {
            double step_us = steps[b];
            double block_offset_s = (double)(blocks[b].stmp - base_stmp) * 1e-6;
            for (size_t s = 0; s < blocks[b].samples.size(); s++) {
                double ts = anchor_ts + block_offset_s + (s * step_us) * 1e-6;
                out.push_back({ts, blocks[b].samples[s]});
            }
        }
        return out;
    };

    result.isoe = synthesize_ints(isoe_blocks);
    result.shut = synthesize_ints(shut_blocks);

    // Timed double synthesis helper (TMPC)
    auto synthesize_doubles = [&](const std::vector<DoubleBlock>& blocks) -> std::vector<TimedDouble> {
        std::vector<TimedDouble> out;
        if (blocks.empty() || anchor_ts <= 0.0) return out;
        std::vector<double> steps;
        for (size_t idx = 0; idx < blocks.size(); idx++) {
            if (idx + 1 < blocks.size()) {
                double dt = (double)(blocks[idx + 1].stmp - blocks[idx].stmp);
                if (!blocks[idx].samples.empty()) {
                    steps.push_back(dt / blocks[idx].samples.size());
                    continue;
                }
            }
            if (!steps.empty()) steps.push_back(steps.back());
            else steps.push_back(0.0);
        }
        uint64_t base_stmp = blocks[0].stmp;
        for (size_t b = 0; b < blocks.size(); b++) {
            double step_us = steps[b];
            double block_offset_s = (double)(blocks[b].stmp - base_stmp) * 1e-6;
            for (size_t s = 0; s < blocks[b].samples.size(); s++) {
                double ts = anchor_ts + block_offset_s + (s * step_us) * 1e-6;
                out.push_back({ts, blocks[b].samples[s]});
            }
        }
        return out;
    };

    result.tmpc = synthesize_doubles(tmpc_blocks);
    result.raw_accl_tmpc = raw_accl_tmpc_count;
    result.raw_gyro_tmpc = raw_gyro_tmpc_count;

    if (!result.tmpc.empty()) {
        std::printf("[TMPC Native] raw_accl=%u raw_gyro=%u logical=%zu first=%.6f C last=%.6f C\n",
                    raw_accl_tmpc_count, raw_gyro_tmpc_count, result.tmpc.size(),
                    result.tmpc.front().value, result.tmpc.back().value);
        std::fflush(stdout);
    }

    std::sort(result.present_channels.begin(), result.present_channels.end());
    result.present_channels.erase(std::unique(result.present_channels.begin(), result.present_channels.end()), result.present_channels.end());

    result.success = true;

    return result;
}
