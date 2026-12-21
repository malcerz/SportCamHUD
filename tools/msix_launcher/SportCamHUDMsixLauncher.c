/*
 * SportCamHUD MSIX Desktop Bridge native Win32 bootstrap launcher (P10.60E).
 * Launches the bundled embedded Python runtime directly from the read-only MSIX
 * package root without .NET Framework, SFX extraction, console window, or
 * self-updater. Embeds PerMonitorV2 DPI awareness manifest and VERSIONINFO via rc.exe
 * and link.exe /MANIFEST:EMBED.
 */

#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN

#include <windows.h>
#include <shellapi.h>
#include <wchar.h>
#include <stdlib.h>

typedef struct {
    wchar_t *data;
    size_t len;
    size_t cap;
} WBuf;

static int wbuf_reserve(WBuf *b, size_t extra) {
    if (b->len + extra + 1 <= b->cap) {
        return 1;
    }
    size_t ncap = b->cap ? b->cap * 2 : 512;
    while (ncap < b->len + extra + 1) {
        ncap *= 2;
    }
    wchar_t *p = (wchar_t *)realloc(b->data, ncap * sizeof(wchar_t));
    if (!p) {
        return 0;
    }
    b->data = p;
    b->cap = ncap;
    return 1;
}

static int wbuf_append_ch(WBuf *b, wchar_t c) {
    if (!wbuf_reserve(b, 1)) {
        return 0;
    }
    b->data[b->len++] = c;
    b->data[b->len] = L'\0';
    return 1;
}

static int wbuf_append_str(WBuf *b, const wchar_t *s) {
    size_t n = wcslen(s);
    if (!wbuf_reserve(b, n)) {
        return 0;
    }
    wmemcpy(b->data + b->len, s, n);
    b->len += n;
    b->data[b->len] = L'\0';
    return 1;
}

static int wbuf_append_quoted(WBuf *b, const wchar_t *arg) {
    if (!arg || !arg[0]) {
        return wbuf_append_str(b, L"\"\"");
    }
    int need_quotes = 0;
    for (const wchar_t *p = arg; *p; ++p) {
        if (*p == L' ' || *p == L'\t' || *p == L'\n' || *p == L'\v' || *p == L'"') {
            need_quotes = 1;
            break;
        }
    }
    if (!need_quotes) {
        return wbuf_append_str(b, arg);
    }
    if (!wbuf_append_ch(b, L'"')) {
        return 0;
    }
    size_t backslashes = 0;
    for (const wchar_t *p = arg; *p; ++p) {
        if (*p == L'\\') {
            backslashes++;
        } else if (*p == L'"') {
            for (size_t i = 0; i < backslashes * 2 + 1; ++i) {
                if (!wbuf_append_ch(b, L'\\')) return 0;
            }
            if (!wbuf_append_ch(b, L'"')) return 0;
            backslashes = 0;
        } else {
            for (size_t i = 0; i < backslashes; ++i) {
                if (!wbuf_append_ch(b, L'\\')) return 0;
            }
            backslashes = 0;
            if (!wbuf_append_ch(b, *p)) return 0;
        }
    }
    for (size_t i = 0; i < backslashes * 2; ++i) {
        if (!wbuf_append_ch(b, L'\\')) return 0;
    }
    return wbuf_append_ch(b, L'"');
}

static wchar_t *get_app_root(void) {
    DWORD cap = 1024;
    for (;;) {
        wchar_t *buf = (wchar_t *)malloc(cap * sizeof(wchar_t));
        if (!buf) return NULL;
        DWORD n = GetModuleFileNameW(NULL, buf, cap);
        if (n == 0) {
            free(buf);
            return NULL;
        }
        if (n < cap - 1) {
            while (n > 0 && buf[n - 1] != L'\\' && buf[n - 1] != L'/') {
                n--;
            }
            while (n > 0 && (buf[n - 1] == L'\\' || buf[n - 1] == L'/')) {
                n--;
            }
            buf[n] = L'\0';
            return buf;
        }
        free(buf);
        cap *= 2;
        if (cap > 32768) return NULL;
    }
}

static int file_exists(const wchar_t *path) {
    DWORD attr = GetFileAttributesW(path);
    return (attr != INVALID_FILE_ATTRIBUTES) && ((attr & FILE_ATTRIBUTE_DIRECTORY) == 0);
}

static wchar_t *join_path(const wchar_t *base, const wchar_t *rel) {
    size_t nb = wcslen(base);
    size_t nr = wcslen(rel);
    wchar_t *out = (wchar_t *)malloc((nb + 1 + nr + 1) * sizeof(wchar_t));
    if (!out) return NULL;
    wmemcpy(out, base, nb);
    out[nb] = L'\\';
    wmemcpy(out + nb + 1, rel, nr + 1);
    return out;
}

int WINAPI wWinMain(HINSTANCE hInstance, HINSTANCE hPrevInstance, LPWSTR lpCmdLine, int nCmdShow) {
    (void)hInstance;
    (void)hPrevInstance;
    (void)lpCmdLine;
    (void)nCmdShow;

    wchar_t *app_root = get_app_root();
    if (!app_root) {
        MessageBoxW(NULL, L"Failed to determine SportCamHUD package directory.", L"SportCamHUD", MB_OK | MB_ICONERROR);
        return 2;
    }

    wchar_t *python_exe = join_path(app_root, L"python\\python.exe");
    wchar_t *entry_script = join_path(app_root, L"SportCamHUD.py");
    if (!python_exe || !entry_script || !file_exists(python_exe) || !file_exists(entry_script)) {
        WBuf msg = {0};
        wbuf_append_str(&msg, L"SportCamHUD package runtime is incomplete.\nMissing python\\python.exe or SportCamHUD.py in:\n");
        wbuf_append_str(&msg, app_root);
        MessageBoxW(NULL, msg.data ? msg.data : L"Runtime incomplete.", L"SportCamHUD", MB_OK | MB_ICONERROR);
        free(msg.data);
        free(python_exe);
        free(entry_script);
        free(app_root);
        return 2;
    }

    int argc = 0;
    LPWSTR *argv = CommandLineToArgvW(GetCommandLineW(), &argc);

    WBuf cmd = {0};
    int ok = wbuf_append_quoted(&cmd, python_exe)
          && wbuf_append_str(&cmd, L" -s -E -B ")
          && wbuf_append_quoted(&cmd, entry_script);
    if (ok && argv) {
        for (int i = 1; i < argc; ++i) {
            ok = wbuf_append_ch(&cmd, L' ') && wbuf_append_quoted(&cmd, argv[i]);
            if (!ok) break;
        }
    }
    if (argv) {
        LocalFree(argv);
    }

    if (!ok || !cmd.data) {
        MessageBoxW(NULL, L"Failed to build SportCamHUD launch command line.", L"SportCamHUD", MB_OK | MB_ICONERROR);
        free(cmd.data);
        free(python_exe);
        free(entry_script);
        free(app_root);
        return 1;
    }

    SetEnvironmentVariableW(L"PYTHONDONTWRITEBYTECODE", L"1");
    SetEnvironmentVariableW(L"SPORTCAMHUD_SFX_SILENT", L"1");

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;

    BOOL started = CreateProcessW(
        python_exe,
        cmd.data,
        NULL,
        NULL,
        FALSE,
        CREATE_NO_WINDOW,
        NULL,
        app_root,
        &si,
        &pi
    );

    if (!started) {
        DWORD err = GetLastError();
        wchar_t err_buf[256];
        swprintf_s(err_buf, 256, L"Failed to launch SportCamHUD runtime (Win32 error %lu).", err);
        MessageBoxW(NULL, err_buf, L"SportCamHUD", MB_OK | MB_ICONERROR);
        free(cmd.data);
        free(python_exe);
        free(entry_script);
        free(app_root);
        return 1;
    }

    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD exit_code = 0;
    GetExitCodeProcess(pi.hProcess, &exit_code);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);

    free(cmd.data);
    free(python_exe);
    free(entry_script);
    free(app_root);
    return (int)exit_code;
}
