#pragma once
// Diagnostics only: SC_H_NVIDIA_DIAG_SKIP (or TELEM_NVIDIA_DIAG_SKIP)=<letters> omits single drawing steps so their marginal cost can be measured
// (ablation). Unset (production) = nothing is skipped. Output with a skip active is intentionally NOT the reference.
//   map:     T tiles, R route, M marker, L rounded layer mask (draw unmasked), A attribution, B border, P pitch (flat map)
//   compass: D rotated dial, S dial blur shadow, N needle + hub, H heading text
//   segment: G segments, X texts
#include "../sc_h_nvenc_env.h"
#include <string>

inline bool DiagSkip(char c) {
    static const std::string val = sc_h_nvenc_env("SC_H_NVIDIA_DIAG_SKIP", "TELEM_NVIDIA_DIAG_SKIP").value_or("");
    return !val.empty() && val.find(c) != std::string::npos;
}
