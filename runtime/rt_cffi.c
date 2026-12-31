/* Dynamic library/symbol lookup for `from c import` and `dylib.load`. ABI is caller-checked;
 * missing symbols raise OSError with the symbol/path rather than returning NULL. */
#include "rt_internal.h"

#ifndef _WIN32
#include <dlfcn.h>
#include <string.h>

int64_t pa_dylib_load(PyAdamasStr* path) {
    if (path->len > 0 && memchr(path->data, '\0', (size_t)path->len))
        pa_raise_c("ValueError", "embedded null byte");
    void* h = dlopen(path->data, RTLD_NOW | RTLD_LOCAL);
    if (!h) {
        const char* e = dlerror();
        char buf[1024];
        int plen = path->len > 900 ? 900 : (int)path->len;
        snprintf(buf, sizeof buf, "dylib.load: cannot open '%.*s': %s",
                 plen, path->data, e ? e : "unknown error");
        pa_raise_c("OSError", buf);
    }
    return (int64_t)(uintptr_t)h;
}

int64_t pa_dylib_close(int64_t handle) {
    return (int64_t)dlclose((void*)(uintptr_t)handle);
}

int64_t pa_c_sym_default(const char* name) {
    dlerror();  /* Clear stale error so NULL from dlsym is unambiguous. */
    void* p = dlsym(RTLD_DEFAULT, name);
    if (dlerror()) {
        char buf[512];
        snprintf(buf, sizeof buf, "undefined C symbol '%s' (dlsym RTLD_DEFAULT)", name);
        pa_raise_c("OSError", buf);
    }
    return (int64_t)(uintptr_t)p;
}

int64_t pa_c_sym_handle(int64_t handle, const char* name) {
    dlerror();
    void* p = dlsym((void*)(uintptr_t)handle, name);
    if (dlerror()) {
        char buf[512];
        snprintf(buf, sizeof buf, "undefined C symbol '%s' in dylib handle", name);
        pa_raise_c("OSError", buf);
    }
    return (int64_t)(uintptr_t)p;
}

#else

#include <tlhelp32.h>
#include "win_shim/utf8.h"

static void cffi_win_err_text(DWORD err, char* out, size_t cap) {
    wchar_t wbuf[512];
    DWORD n = FormatMessageW(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, NULL,
                             err, MAKELANGID(LANG_NEUTRAL, SUBLANG_DEFAULT), wbuf,
                             (DWORD)(sizeof wbuf / sizeof wbuf[0]), NULL);
    if (!n) {
        snprintf(out, cap, "Windows error %lu", (unsigned long)err);
        return;
    }
    while (n > 0 && (wbuf[n - 1] == L'\r' || wbuf[n - 1] == L'\n' || wbuf[n - 1] == L' ' ||
                     wbuf[n - 1] == L'.'))
        wbuf[--n] = L'\0';
    if (!wbuf[0] || WideCharToMultiByte(CP_UTF8, 0, wbuf, -1, out, (int)cap, NULL, NULL) == 0) {
        snprintf(out, cap, "Windows error %lu", (unsigned long)err);
        return;
    }
    if (!out[0]) snprintf(out, cap, "Windows error %lu", (unsigned long)err);
}

int64_t pa_dylib_load(PyAdamasStr* path) {
    if (path->len > 0 && memchr(path->data, '\0', (size_t)path->len))
        pa_raise_c("ValueError", "embedded null byte");
    int plen = path->len > 900 ? 900 : (int)path->len;
    wchar_t* wpath = pa_win_path_n(path->data, (size_t)path->len);
    if (!wpath) {
        char buf[1200];
        snprintf(buf, sizeof buf, "dylib.load: cannot open '%.*s': invalid UTF-8 path",
                 plen, path->data);
        pa_raise_c("OSError", buf);
    }
    HMODULE h = LoadLibraryW(wpath);
    DWORD err = h ? 0 : GetLastError();
    free(wpath);
    if (!h) {
        char eb[512], buf[1200];
        cffi_win_err_text(err, eb, sizeof eb);
        snprintf(buf, sizeof buf, "dylib.load: cannot open '%.*s': %s", plen, path->data, eb);
        pa_raise_c("OSError", buf);
    }
    return (int64_t)(uintptr_t)h;
}

int64_t pa_dylib_close(int64_t handle) {
    /* Matches POSIX dlclose: returns 0 on success, nonzero on failure. */
    if (!FreeLibrary((HMODULE)(uintptr_t)handle)) return 1;
    return 0;
}

/* Approximate RTLD_DEFAULT on Windows by probing the main module first,
   then every loaded module via Toolhelp32 (CRT/Win32 exports live in DLLs). */
static void* cffi_win_lookup_default(const char* name) {
    HMODULE main_mod = GetModuleHandleW(NULL);
    if (main_mod) {
        FARPROC p = GetProcAddress(main_mod, name);
        if (p) return (void*)(uintptr_t)p;
    }
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32,
                                           GetCurrentProcessId());
    if (snap != INVALID_HANDLE_VALUE) {
        MODULEENTRY32W me;
        me.dwSize = (DWORD)sizeof me;
        if (Module32FirstW(snap, &me)) {
            do {
                HMODULE m = GetModuleHandleW(me.szModule);
                if (!m) m = me.hModule;
                if (m) {
                    FARPROC p = GetProcAddress(m, name);
                    if (p) {
                        CloseHandle(snap);
                        return (void*)(uintptr_t)p;
                    }
                }
            } while (Module32NextW(snap, &me));
        }
        CloseHandle(snap);
    }
    return NULL;
}

int64_t pa_c_sym_default(const char* name) {
    void* p = cffi_win_lookup_default(name);
    /* MinGW POSIX compatibility names differ from CRT exports (e.g. getpid -> _getpid).
           Try known exact-equivalent aliases once before raising OSError. */
    if (!p) {
        if (strcmp(name, "getpid") == 0) p = cffi_win_lookup_default("_getpid");
        if (strcmp(name, "llabs") == 0) p = cffi_win_lookup_default("_abs64");
    }
    if (!p) {
        char buf[512];
        snprintf(buf, sizeof buf, "undefined C symbol '%s' (dlsym RTLD_DEFAULT)", name);
        pa_raise_c("OSError", buf);
    }
    return (int64_t)(uintptr_t)p;
}

int64_t pa_c_sym_handle(int64_t handle, const char* name) {
    void* p = (void*)(uintptr_t)GetProcAddress((HMODULE)(uintptr_t)handle, name);
    if (!p) {
        char buf[512];
        snprintf(buf, sizeof buf, "undefined C symbol '%s' in dylib handle", name);
        pa_raise_c("OSError", buf);
    }
    return (int64_t)(uintptr_t)p;
}
#endif
