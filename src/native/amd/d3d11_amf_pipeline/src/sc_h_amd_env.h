#pragma once

#include <windows.h>
#include <optional>
#include <string>

inline std::optional<std::string> sc_h_read_win32_env(const char* name) {
    // Read the process environment, which Python can update after DLL load.
    // The CRT getenv table can differ, particularly for empty values.
    SetLastError(ERROR_SUCCESS);
    DWORD required = GetEnvironmentVariableA(name, nullptr, 0);
    if (!required) {
        if (GetLastError() == ERROR_SUCCESS) return std::string{};
        return std::nullopt;
    }
    std::string value(required, '\0');
    DWORD copied = GetEnvironmentVariableA(name, value.data(), required);
    while (copied >= required) {
        required = copied;
        value.resize(required);
        copied = GetEnvironmentVariableA(name, value.data(), required);
    }
    if (!copied && GetLastError() == ERROR_ENVVAR_NOT_FOUND) return std::nullopt;
    value.resize(copied);
    return value;
}

inline std::optional<std::string> sc_h_amd_env(const char* name, const char* legacy_name) {
    auto value = sc_h_read_win32_env(name);
    return value ? value : sc_h_read_win32_env(legacy_name);
}
