#include <pybind11/pybind11.h>
#include <cmath>
#include <cstring>
#include <pybind11/stl.h>
#include <pybind11/numpy.h>

#include "gpmf_extractor.h"

namespace py = pybind11;

// High-rate IMU series as one contiguous float64 array, rows [timestamp, x, y, z].
// The values are the same doubles the former list of (timestamp, (x, y, z)) tuples carried; building
// one array instead of ~200 Python objects per second of video needs no GIL-yield sleeps.
static py::array_t<double> TimedVectorsToArray(const std::vector<TimedVector3>& samples) {
    py::array_t<double> arr({static_cast<py::ssize_t>(samples.size()), static_cast<py::ssize_t>(4)});
    auto out = arr.mutable_unchecked<2>();
    for (py::ssize_t i = 0; i < static_cast<py::ssize_t>(samples.size()); ++i) {
        const TimedVector3& v = samples[static_cast<size_t>(i)];
        out(i, 0) = v.timestamp;
        out(i, 1) = v.vec.x;
        out(i, 2) = v.vec.y;
        out(i, 3) = v.vec.z;
    }
    return arr;
}

static py::array_t<double> ToArray(const std::vector<double>& v, size_t width) {
    const size_t rows = width ? v.size() / width : 0;
    py::array_t<double> arr({static_cast<py::ssize_t>(rows), static_cast<py::ssize_t>(width)});
    if (!v.empty()) std::memcpy(arr.mutable_data(), v.data(), rows * width * sizeof(double));
    return arr;
}

static py::dict OrientationToDict(const OrientationData& o) {
    py::dict out;
    out["supported"] = o.supported;
    out["reason"] = o.reason;
    if (!o.supported) return out;
    for (const auto& f : {std::make_pair("CORI", &o.cori), std::make_pair("GRAV", &o.grav)}) {
        const OrientationBlocks& b = *f.second;
        if (b.counts.empty()) continue;
        out[f.first] = py::make_tuple(py::array_t<double>(b.stmp_us.size(), b.stmp_us.data()),
                                      py::array_t<int64_t>(b.counts.size(), b.counts.data()),
                                      ToArray(b.values, b.width));
    }
    out["gps_quality"] = ToArray(o.gps_quality, 4);
    out["origin_stmp_us"] = o.has_origin ? py::object(py::float_(o.origin_stmp_us)) : py::object(py::none());
    py::list seen;
    for (const auto& key : o.seen) seen.append(py::bytes(key));
    out["seen"] = seen;
    py::list tags;
    for (const auto& t : o.tags) tags.append(py::make_tuple(t.family, t.key, py::bytes(t.raw)));
    out["tags"] = tags;
    return out;
}

using InArray = py::array_t<double, py::array::c_style | py::array::forcecast>;

static py::array_t<double> IntegrateGyroAttitudePy(InArray ts, InArray rates, InArray accel, InArray q0) {
    const py::ssize_t n = ts.size();
    if (ts.ndim() != 1 || rates.ndim() != 2 || accel.ndim() != 2 || rates.shape(0) != n || accel.shape(0) != n ||
        rates.shape(1) != 3 || accel.shape(1) != 3 || q0.size() != 4) {
        throw py::value_error("integrate_gyro_attitude: ts[n], rates[n,3], accel[n,3], q0[4] required");
    }
    py::array_t<double> quats({n, static_cast<py::ssize_t>(4)});
    const double *t = ts.data(), *r = rates.data(), *a = accel.data(), *q = q0.data();
    double* out = quats.mutable_data();
    {
        py::gil_scoped_release release;
        IntegrateGyroAttitude(t, r, a, static_cast<size_t>(n), q, out);
    }
    return quats;
}

static py::tuple ApplyReferenceCorrectionPy(InArray ts, InArray predicted, py::array_t<uint8_t, py::array::c_style | py::array::forcecast> permitted,
                                            py::array_t<int64_t, py::array::c_style | py::array::forcecast> oi, InArray observations,
                                            double calibration_end_ts, double min_speed_kmh, double mount_offset_deg) {
    const py::ssize_t n = ts.size();
    if (predicted.size() != n || permitted.size() != n || oi.size() != n ||
        observations.ndim() != 2 || observations.shape(1) != 4) {
        throw py::value_error("apply_reference_correction: inconsistent array sizes");
    }
    py::array_t<double> pred(n);
    py::array_t<uint8_t> perm(n);
    if (n) {
        std::memcpy(pred.mutable_data(), predicted.data(), static_cast<size_t>(n) * sizeof(double));
        std::memcpy(perm.mutable_data(), permitted.data(), static_cast<size_t>(n));
    }
    const double *t = ts.data(), *obs = observations.data();
    const int64_t* idx = oi.data();
    const size_t m = static_cast<size_t>(observations.shape(0));
    double* p = pred.mutable_data();
    uint8_t* ok = perm.mutable_data();
    {
        py::gil_scoped_release release;
        ApplyReferenceCorrection(t, p, ok, idx, static_cast<size_t>(n), obs, m,
                                 calibration_end_ts, min_speed_kmh, mount_offset_deg);
    }
    return py::make_tuple(pred, perm);
}

static py::dict ExtractOrientationDict(const std::string& mp4_path) {
    OrientationData data;
    std::string error;
    bool ok = false;
    {
        py::gil_scoped_release release;
        ok = ExtractOrientationData(mp4_path, data, error);
    }
    if (!ok) {
        data.supported = false;
        data.reason = error;
    }
    return OrientationToDict(data);
}

py::dict ExtractGpmfDict(const std::string& mp4_path, bool metadata_only = false) {
    GpmfResult res;
    {
        py::gil_scoped_release release;
        res = ExtractGpmfData(mp4_path, metadata_only);
    }
    py::dict out;
    out["success"] = res.success;
    out["error_message"] = res.error_message;
    if (!res.success) {
        return out;
    }

    out["camera_model"] = res.camera_model;
    out["duration_sec"] = res.duration_sec;
    out["payload_count"] = res.payload_count;
    out["start_dt_utc"] = res.start_dt_utc;
    out["start_dt_str"] = res.start_dt_str;
    out["anchor_method"] = res.anchor_method;
    out["session_offset_s"] = res.session_offset_s;
    out["stmp_realtime"] = res.stmp_realtime;

    // GPS & derived (P10.53C: unified fix/DOP-filtered streams)
    out["gps_filter_version"] = "p10_53c_v1";

    py::list speed_samples;
    for (const auto& s : res.speed_2d) {
        speed_samples.append(py::make_tuple(s.timestamp, s.value));
    }
    out["speed_samples"] = speed_samples;

    py::list speed_3d_samples;
    for (const auto& s : res.speed_3d) {
        speed_3d_samples.append(py::make_tuple(s.timestamp, s.value));
    }
    out["speed_3d_samples"] = speed_3d_samples;

    py::list alt_samples;
    for (const auto& s : res.altitude) {
        alt_samples.append(py::make_tuple(s.timestamp, s.value));
    }
    out["alt_samples"] = alt_samples;

    py::list gps_track;
    for (const auto& pt : res.valid_gps_2d) {
        gps_track.append(py::make_tuple(pt.timestamp, pt.lat, pt.lon));
    }
    out["gps_track"] = gps_track;

    py::list track_samples;
    for (const auto& s : res.cumulative_distance) {
        track_samples.append(py::make_tuple(s.timestamp, s.value));
    }
    out["track_samples"] = track_samples;

    py::list track_3d_samples;
    for (const auto& s : res.cumulative_distance_3d) {
        track_3d_samples.append(py::make_tuple(s.timestamp, s.value));
    }
    out["track_3d_samples"] = track_3d_samples;

    py::list heading_samples;
    for (const auto& s : res.heading) {
        heading_samples.append(py::make_tuple(s.timestamp, s.value));
    }
    out["heading_samples"] = heading_samples;

    py::list slope_samples;
    for (const auto& s : res.slope) {
        slope_samples.append(py::make_tuple(s.timestamp, s.value));
    }
    out["slope_samples"] = slope_samples;

    // Fix & DOP quality diagnostics (all decoded GPS samples)
    py::list gps_fix_samples;
    py::list gps_dop_samples;
    for (const auto& pt : res.gps) {
        if (pt.has_fix) {
            gps_fix_samples.append(py::make_tuple(pt.timestamp, pt.fix));
        }
        if (pt.has_dop && std::isfinite(pt.dop)) {
            gps_dop_samples.append(py::make_tuple(pt.timestamp, pt.dop));
        }
    }
    out["gps_fix_samples"] = gps_fix_samples;
    out["gps_dop_samples"] = gps_dop_samples;

    py::dict fix_counts;
    fix_counts[py::int_(0)] = res.gps_quality.fix_0_count;
    fix_counts[py::int_(2)] = res.gps_quality.fix_2_count;
    fix_counts[py::int_(3)] = res.gps_quality.fix_3_count;
    if (res.gps_quality.fix_unknown_count > 0) {
        fix_counts[py::int_(-1)] = res.gps_quality.fix_unknown_count;
    }
    py::dict gps_quality;
    gps_quality["raw_samples"] = res.gps_quality.raw_samples;
    gps_quality["valid_2d_samples"] = res.gps_quality.valid_2d_samples;
    gps_quality["valid_3d_samples"] = res.gps_quality.valid_3d_samples;
    gps_quality["rejected_no_fix"] = res.gps_quality.rejected_no_fix;
    gps_quality["rejected_dop"] = res.gps_quality.rejected_dop;
    gps_quality["rejected_coords"] = res.gps_quality.rejected_coords;
    gps_quality["has_fix_field"] = res.gps_quality.has_fix_field;
    gps_quality["has_dop_field"] = res.gps_quality.has_dop_field;
    gps_quality["max_dop_threshold"] = res.gps_quality.max_dop_threshold;
    gps_quality["first_valid_2d_ts"] = res.gps_quality.first_valid_2d_ts > 0.0
        ? py::object(py::float_(res.gps_quality.first_valid_2d_ts)) : py::none();
    gps_quality["first_valid_3d_ts"] = res.gps_quality.first_valid_3d_ts > 0.0
        ? py::object(py::float_(res.gps_quality.first_valid_3d_ts)) : py::none();
    gps_quality["gps_format"] = res.gps_quality.gps_format;
    gps_quality["fix_counts"] = fix_counts;
    out["gps_quality"] = gps_quality;

    out["gps_2d_segment_start_indices"] = res.gps_2d_segment_start_indices;
    out["gps_3d_segment_start_indices"] = res.gps_3d_segment_start_indices;
    out["speed_2d_segment_start_indices"] = res.speed_2d_segment_start_indices;
    out["speed_3d_segment_start_indices"] = res.speed_3d_segment_start_indices;
    out["alt_segment_start_indices"] = res.alt_segment_start_indices;
    out["gps_2d_trailing_no_fix_after"] = res.gps_2d_trailing_no_fix_after > 0.0
        ? py::object(py::float_(res.gps_2d_trailing_no_fix_after)) : py::none();
    out["gps_3d_trailing_no_fix_after"] = res.gps_3d_trailing_no_fix_after > 0.0
        ? py::object(py::float_(res.gps_3d_trailing_no_fix_after)) : py::none();

    // Motion vectors
    out["accelerometer_samples"] = TimedVectorsToArray(res.accl);
    out["gyroscope_samples"] = TimedVectorsToArray(res.gyro);

    // Camera settings
    py::list iso_samples;
    for (const auto& s : res.isoe) {
        iso_samples.append(py::make_tuple(s.timestamp, s.value));
    }
    out["iso_samples"] = iso_samples;

    py::list exposure_samples;
    for (const auto& s : res.shut) {
        exposure_samples.append(py::make_tuple(s.timestamp, s.value));
    }
    out["exposure_samples"] = exposure_samples;

    py::list temp_samples;
    for (const auto& s : res.tmpc) {
        temp_samples.append(py::make_tuple(s.timestamp, s.value));
    }
    out["temperature_samples"] = temp_samples;
    out["raw_accl_tmpc"] = res.raw_accl_tmpc;
    out["raw_gyro_tmpc"] = res.raw_gyro_tmpc;

    py::list present_list;
    for (const auto& ch : res.present_channels) {
        present_list.append(ch);
    }
    out["present_channels"] = present_list;
    if (!metadata_only) out["orientation"] = OrientationToDict(res.orientation);

    return out;
}

PYBIND11_MODULE(sc_h_gpmf_native, m) {
    m.doc() = "High-performance native C++ GPMF parser for TeleM";
    m.attr("GPS_FIX_FILTER_VERSION") = "p10_53c_v1";
    m.attr("EXPERIMENTAL_GPSFIX_FILTER") = false;
    m.attr("COMPASS_API_VERSION") = 1;  // P10.61E3: orientation blocks, attitude integration, reference correction

    py::class_<GpsPoint>(m, "GpsPoint")
        .def_readonly("timestamp", &GpsPoint::timestamp)
        .def_readonly("lat", &GpsPoint::lat)
        .def_readonly("lon", &GpsPoint::lon)
        .def_readonly("alt", &GpsPoint::alt)
        .def_readonly("speed2d", &GpsPoint::speed2d)
        .def_readonly("speed3d", &GpsPoint::speed3d)
        .def_readonly("dop", &GpsPoint::dop)
        .def_readonly("fix", &GpsPoint::fix)
        .def_readonly("has_fix", &GpsPoint::has_fix)
        .def_readonly("has_dop", &GpsPoint::has_dop);

    py::class_<GpsQualitySummary>(m, "GpsQualitySummary")
        .def_readonly("raw_samples", &GpsQualitySummary::raw_samples)
        .def_readonly("valid_2d_samples", &GpsQualitySummary::valid_2d_samples)
        .def_readonly("valid_3d_samples", &GpsQualitySummary::valid_3d_samples)
        .def_readonly("rejected_no_fix", &GpsQualitySummary::rejected_no_fix)
        .def_readonly("rejected_dop", &GpsQualitySummary::rejected_dop)
        .def_readonly("rejected_coords", &GpsQualitySummary::rejected_coords)
        .def_readonly("fix_0_count", &GpsQualitySummary::fix_0_count)
        .def_readonly("fix_2_count", &GpsQualitySummary::fix_2_count)
        .def_readonly("fix_3_count", &GpsQualitySummary::fix_3_count)
        .def_readonly("fix_unknown_count", &GpsQualitySummary::fix_unknown_count)
        .def_readonly("has_fix_field", &GpsQualitySummary::has_fix_field)
        .def_readonly("has_dop_field", &GpsQualitySummary::has_dop_field)
        .def_readonly("max_dop_threshold", &GpsQualitySummary::max_dop_threshold)
        .def_readonly("first_valid_2d_ts", &GpsQualitySummary::first_valid_2d_ts)
        .def_readonly("first_valid_3d_ts", &GpsQualitySummary::first_valid_3d_ts)
        .def_readonly("gps_format", &GpsQualitySummary::gps_format);

    py::class_<Vector3>(m, "Vector3")
        .def_readonly("x", &Vector3::x)
        .def_readonly("y", &Vector3::y)
        .def_readonly("z", &Vector3::z);

    py::class_<TimedVector3>(m, "TimedVector3")
        .def_readonly("timestamp", &TimedVector3::timestamp)
        .def_readonly("vec", &TimedVector3::vec);

    py::class_<TimedDouble>(m, "TimedDouble")
        .def_readonly("timestamp", &TimedDouble::timestamp)
        .def_readonly("value", &TimedDouble::value);

    py::class_<TimedInt>(m, "TimedInt")
        .def_readonly("timestamp", &TimedInt::timestamp)
        .def_readonly("value", &TimedInt::value);

    py::class_<GpmfResult>(m, "GpmfResult")
        .def_readonly("gps", &GpmfResult::gps)
        .def_readonly("valid_gps_2d", &GpmfResult::valid_gps_2d)
        .def_readonly("speed_2d", &GpmfResult::speed_2d)
        .def_readonly("speed_3d", &GpmfResult::speed_3d)
        .def_readonly("altitude", &GpmfResult::altitude)
        .def_readonly("cumulative_distance", &GpmfResult::cumulative_distance)
        .def_readonly("cumulative_distance_3d", &GpmfResult::cumulative_distance_3d)
        .def_readonly("heading", &GpmfResult::heading)
        .def_readonly("slope", &GpmfResult::slope)
        .def_readonly("gps_quality", &GpmfResult::gps_quality)
        .def_readonly("accl", &GpmfResult::accl)
        .def_readonly("gyro", &GpmfResult::gyro)
        .def_readonly("grav", &GpmfResult::grav)
        .def_readonly("cori", &GpmfResult::cori)
        .def_readonly("isoe", &GpmfResult::isoe)
        .def_readonly("shut", &GpmfResult::shut)
        .def_readonly("tmpc", &GpmfResult::tmpc)
        .def_readonly("raw_accl_tmpc", &GpmfResult::raw_accl_tmpc)
        .def_readonly("raw_gyro_tmpc", &GpmfResult::raw_gyro_tmpc)
        .def_readonly("start_dt_utc", &GpmfResult::start_dt_utc)
        .def_readonly("start_dt_str", &GpmfResult::start_dt_str)
        .def_readonly("camera_model", &GpmfResult::camera_model)
        .def_readonly("duration_sec", &GpmfResult::duration_sec)
        .def_readonly("payload_count", &GpmfResult::payload_count)
        .def_readonly("success", &GpmfResult::success)
        .def_readonly("error_message", &GpmfResult::error_message);

    m.def("extract_gpmf_data", &ExtractGpmfData, "Extract raw typed GPMF data structures from MP4", py::arg("mp4_path"), py::arg("metadata_only") = false);
    m.def("extract_orientation", &ExtractOrientationDict, "Raw CORI/GRAV blocks for the hybrid compass", py::arg("mp4_path"));
    m.def("integrate_gyro_attitude", &IntegrateGyroAttitudePy, "Quaternion integration of one contiguous IMU segment",
          py::arg("ts"), py::arg("rates"), py::arg("accel"), py::arg("q0"));
    m.def("apply_reference_correction", &ApplyReferenceCorrectionPy, "GPS/FIT course correction of a calibrated yaw axis",
          py::arg("ts"), py::arg("predicted"), py::arg("permitted"), py::arg("observation_index"), py::arg("observations"),
          py::arg("calibration_end_ts"), py::arg("min_speed_kmh"), py::arg("mount_offset_deg"));
    m.def("extract_gpmf_dict", &ExtractGpmfDict, "Extract canonical SportCamHUD telemetry dict from MP4", py::arg("mp4_path"), py::arg("metadata_only") = false);
}
