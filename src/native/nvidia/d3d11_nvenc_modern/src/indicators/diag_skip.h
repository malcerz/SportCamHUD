#pragma once
// Diagnostics only: TELEM_NVIDIA_DIAG_SKIP=<letters> omits single drawing steps so their marginal cost can be measured
// (ablation). Unset (production) = nothing is skipped. Output with a skip active is intentionally NOT the reference.
//   map:     T tiles, R route, M marker, L rounded layer mask (draw unmasked), A attribution, B border, P pitch (flat map)
//   compass: D rotated dial, S dial blur shadow, N needle + hub, H heading text
//   segment: G segments, X texts
#include <windows.h>
#include <cstring>

inline bool DiagSkip(char c) {
    static char buf[64] = {};
    static const bool init = (GetEnvironmentVariableA("TELEM_NVIDIA_DIAG_SKIP", buf, sizeof(buf)), true);
    (void)init;
    return buf[0] && std::strchr(buf, c) != nullptr;
}
