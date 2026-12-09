#ifndef SC_H_INTEL_ENV_H
#define SC_H_INTEL_ENV_H

#include <windows.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>

/* Read a Win32 process environment variable directly into `buf`.
 * Returns 1 when present (including explicit empty string ""), 0 when unset.
 */
static inline int sc_h_intel_read_win32_env(const char* name, char* buf, size_t buf_size) {
    if (!name || !buf || buf_size == 0) {
        return 0;
    }
    SetLastError(ERROR_SUCCESS);
    DWORD copied = GetEnvironmentVariableA(name, buf, (DWORD)buf_size);
    if (copied == 0) {
        if (GetLastError() == ERROR_SUCCESS) {
            buf[0] = '\0';
            return 1;
        }
        return 0;
    }
    if (copied >= (DWORD)buf_size) {
        buf[buf_size - 1] = '\0';
    }
    return 1;
}

/* Resolve an env var with priority: SC_H_* > TELEM_* > NULL (default).
 * Explicit empty string ("") in SC_H_* overrides TELEM_* and returns "".
 */
static inline const char* sc_h_intel_env(const char* sc_name, const char* legacy_name, char* buf, size_t buf_size) {
    if (sc_h_intel_read_win32_env(sc_name, buf, buf_size)) {
        return buf;
    }
    if (sc_h_intel_read_win32_env(legacy_name, buf, buf_size)) {
        return buf;
    }
    return NULL;
}

static inline bool sc_h_intel_env_bool(const char* sc_name, const char* legacy_name, bool default_val) {
    char buf[64];
    const char* raw = sc_h_intel_env(sc_name, legacy_name, buf, sizeof(buf));
    if (!raw || raw[0] == '\0') {
        return default_val;
    }
    if (strcmp(raw, "0") == 0 || _stricmp(raw, "false") == 0 ||
        _stricmp(raw, "no") == 0 || _stricmp(raw, "off") == 0) {
        return false;
    }
    if (strcmp(raw, "1") == 0 || _stricmp(raw, "true") == 0 ||
        _stricmp(raw, "yes") == 0 || _stricmp(raw, "on") == 0) {
        return true;
    }
    return default_val;
}

#endif /* SC_H_INTEL_ENV_H */
