#ifndef SC_H_GENERIC_ENV_H
#define SC_H_GENERIC_ENV_H

#include <windows.h>
#include <cstdlib>
#include <cstring>

// Pure C/Win32 RAII wrapper (avoids MSVCP140.dll dependency in production DLL):
// SC_H_* > TELEM_* > default. Distinguishes explicit "" (ERROR_SUCCESS) from unset
// (ERROR_ENVVAR_NOT_FOUND) without fixed-length truncation.
struct ScHGenericEnvVar {
    char* buf = nullptr;
    bool set = false;

    ScHGenericEnvVar() = default;
    ~ScHGenericEnvVar() { std::free(buf); }
    ScHGenericEnvVar(const ScHGenericEnvVar&) = delete;
    ScHGenericEnvVar& operator=(const ScHGenericEnvVar&) = delete;
    ScHGenericEnvVar(ScHGenericEnvVar&& other) noexcept : buf(other.buf), set(other.set) {
        other.buf = nullptr;
        other.set = false;
    }
    ScHGenericEnvVar& operator=(ScHGenericEnvVar&& other) noexcept {
        if (this != &other) {
            std::free(buf);
            buf = other.buf;
            set = other.set;
            other.buf = nullptr;
            other.set = false;
        }
        return *this;
    }

    explicit operator bool() const { return set; }
    bool empty() const { return !buf || !*buf; }
    const char* c_str() const { return buf ? buf : ""; }
    const ScHGenericEnvVar* operator->() const { return this; }
    const ScHGenericEnvVar& operator*() const { return *this; }
    bool operator==(const char* rhs) const { return rhs && std::strcmp(c_str(), rhs) == 0; }
};

inline ScHGenericEnvVar sc_h_generic_read_win32_env(const char* name) {
    ScHGenericEnvVar res;
    if (!name || !*name) return res;
    SetLastError(ERROR_SUCCESS);
    DWORD needed = GetEnvironmentVariableA(name, nullptr, 0);
    if (needed == 0) {
        if (GetLastError() == ERROR_SUCCESS) {
            res.set = true;
            res.buf = static_cast<char*>(std::calloc(1, 1));
        }
        return res;
    }
    res.buf = static_cast<char*>(std::calloc(static_cast<size_t>(needed) + 1, 1));
    if (!res.buf) return res;
    SetLastError(ERROR_SUCCESS);
    DWORD copied = GetEnvironmentVariableA(name, res.buf, needed + 1);
    if (!copied && GetLastError() == ERROR_ENVVAR_NOT_FOUND) {
        std::free(res.buf);
        res.buf = nullptr;
        return res;
    }
    res.buf[copied] = '\0';
    res.set = true;
    return res;
}

inline ScHGenericEnvVar sc_h_generic_env(const char* sc_name, const char* legacy_name) {
    ScHGenericEnvVar value = sc_h_generic_read_win32_env(sc_name);
    if (value) return value;
    return sc_h_generic_read_win32_env(legacy_name);
}

inline bool sc_h_generic_env_is(const char* sc_name, const char* legacy_name, const char* expected) {
    if (!expected) return false;
    ScHGenericEnvVar value = sc_h_generic_env(sc_name, legacy_name);
    return value && _stricmp(value.c_str(), expected) == 0;
}

inline bool sc_h_generic_env_bool(const char* sc_name, const char* legacy_name, bool default_val) {
    ScHGenericEnvVar value = sc_h_generic_env(sc_name, legacy_name);
    if (!value || value.empty()) return default_val;
    const char* s = value.c_str();
    if (_stricmp(s, "0") == 0 || _stricmp(s, "false") == 0 ||
        _stricmp(s, "no") == 0 || _stricmp(s, "off") == 0) {
        return false;
    }
    if (_stricmp(s, "1") == 0 || _stricmp(s, "true") == 0 ||
        _stricmp(s, "yes") == 0 || _stricmp(s, "on") == 0) {
        return true;
    }
    return default_val;
}

#endif
