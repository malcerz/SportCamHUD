#pragma once
// Diagnostics only: SC_H_NVIDIA_MAP_TIMING (or TELEM_NVIDIA_MAP_TIMING)=1 accumulates QPC CPU time of the map drawing sections and prints the
// per-frame means when the map device resources are discarded (end of export / renderer close).
// SC_H_NVIDIA_MAP_TIMING=2 additionally isolates the map's D2D playback: ID2D1DeviceContext::Flush() before the map
// (drains preceding widgets, not counted) and after it (= map command playback: tessellation, effect graph, driver
// submission). Mode 2 changes batching and therefore the HUD total, never the pixels. Unset (production): one cached
// branch per call, no QPC reads.
#include "../sc_h_nvenc_env.h"
#include <cstdio>
#include <cstdint>

enum MapTimingSection {
    MT_CREATE_LIST, MT_REC_BG, MT_REC_TILES, MT_REC_CULL_UPDATE, MT_REC_ROUTE, MT_REC_MARKER, MT_LIST_CLOSE,
    MT_ROUNDED_GEOM, MT_PUSH_LAYER, MT_DRAW_FX, MT_ATTRIBUTION, MT_POP_LAYER, MT_BORDER, MT_RENDER_TOTAL,
    MT_FLUSH_PRE, MT_FLUSH_MAP, MT_COUNT
};

struct MapTiming {
    int mode = 0;
    double acc[MT_COUNT] = {};
    uint64_t frames = 0, cull_rebuilds = 0, tiles_drawn = 0, route_segments = 0;
    double freq = 1.0;
    MapTiming() {
        if (auto val = sc_h_nvenc_env("SC_H_NVIDIA_MAP_TIMING", "TELEM_NVIDIA_MAP_TIMING"); val && !val->empty())
            mode = (*val)[0] - '0';
        LARGE_INTEGER f; QueryPerformanceFrequency(&f); freq = (double)f.QuadPart;
    }
    double Now() const { LARGE_INTEGER t; QueryPerformanceCounter(&t); return (double)t.QuadPart / freq; }
    void Report() {
        if (!mode || !frames) return;
        static const char* names[MT_COUNT] = {
            "create_cmdlist", "rec_bg", "rec_tiles", "rec_cull_update", "rec_route_draw", "rec_marker", "cmdlist_close",
            "rounded_geom", "push_layer", "draw_fx", "attribution", "pop_layer", "border", "render_total",
            "flush_pre", "flush_map" };
        printf("[NV MAP TIMING] mode=%d frames=%llu cull_rebuilds=%llu tiles/frame=%.2f route_segments/frame=%.1f\n", mode,
               (unsigned long long)frames, (unsigned long long)cull_rebuilds, (double)tiles_drawn / frames,
               (double)route_segments / frames);
        for (int i = 0; i < MT_COUNT; ++i) printf("[NV MAP TIMING] %-16s %9.4f ms/frame\n", names[i], acc[i] * 1000.0 / frames);
        fflush(stdout);
        *this = MapTiming();
    }
};

inline MapTiming& MapT() { static MapTiming t; return t; }

// Scoped section timer; does nothing unless the diagnostics are enabled.
struct MapTimer {
    MapTimingSection s; double t0;
    explicit MapTimer(MapTimingSection sec) : s(sec), t0(MapT().mode ? MapT().Now() : 0.0) {}
    ~MapTimer() { if (MapT().mode) MapT().acc[s] += MapT().Now() - t0; }
};

// Consecutive sections: Next() closes the running section and opens the next one; the destructor closes the last.
struct MapSections {
    MapTimingSection s; double t0; bool on;
    explicit MapSections(MapTimingSection first) : s(first), t0(0.0), on(MapT().mode != 0) { if (on) t0 = MapT().Now(); }
    void Next(MapTimingSection n) { if (on) { const double t = MapT().Now(); MapT().acc[s] += t - t0; t0 = t; } s = n; }
    ~MapSections() { if (on) MapT().acc[s] += MapT().Now() - t0; }
};
