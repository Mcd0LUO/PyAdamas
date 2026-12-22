/* rt_cffi.c —— 免写直调与动态库句柄的 dlopen/dlsym 后端
 *
 * 两条入口共享同一套符号解析：
 *   - from c import X      → pa_c_sym_default（RTLD_DEFAULT，进程全局符号表）
 *   - dylib.load(p).sym(...) → pa_dylib_load + pa_c_sym_handle（指定句柄）
 *
 * 契约（ctypes 式）：没有声明文件，调用方对 ABI 负责。这里只负责把符号
 * 地址找出来；找不到时抛 OSError，消息带符号名/库路径，绝不静默返回 0
 * 让调用点跳进空指针。
 */
#include "rt_internal.h"

#ifndef _WIN32
#include <dlfcn.h>

int64_t pa_dylib_load(PyAdamasStr* path) {
    void* h = dlopen(path->data, RTLD_NOW | RTLD_LOCAL);
    if (!h) {
        const char* e = dlerror();
        char buf[1024];
        snprintf(buf, sizeof buf, "dylib.load: cannot open '%s': %s",
                 path->data, e ? e : "unknown error");
        pa_raise_c("OSError", buf);
    }
    return (int64_t)(uintptr_t)h;
}

int64_t pa_dylib_close(int64_t handle) {
    return (int64_t)dlclose((void*)(uintptr_t)handle);
}

int64_t pa_c_sym_default(const char* name) {
    dlerror();  /* 清掉旧错误，dlsym 的 NULL 要用 dlerror 区分 */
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

#else /* _WIN32：LoadLibraryW / GetProcAddress / FreeLibrary */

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
    wchar_t* wpath = pa_win_path(path->data);
    if (!wpath) {
        char buf[1200];
        snprintf(buf, sizeof buf, "dylib.load: cannot open '%s': invalid UTF-8 path",
                 path->data);
        pa_raise_c("OSError", buf);
    }
    HMODULE h = LoadLibraryW(wpath);
    DWORD err = h ? 0 : GetLastError();
    free(wpath);
    if (!h) {
        char eb[512], buf[1200];
        cffi_win_err_text(err, eb, sizeof eb);
        snprintf(buf, sizeof buf, "dylib.load: cannot open '%s': %s", path->data, eb);
        pa_raise_c("OSError", buf);
    }
    return (int64_t)(uintptr_t)h;
}

int64_t pa_dylib_close(int64_t handle) {
    /* 与 POSIX dlclose 同口径：成功返回 0，失败返回非 0（不抛异常）。 */
    if (!FreeLibrary((HMODULE)(uintptr_t)handle)) return 1;
    return 0;
}

/* RTLD_DEFAULT 在 Windows 没有直接对应物：GetModuleHandle(NULL) 只覆盖主
   模块的导出表，而 MinGW 程序用到的 C 运行时/系统符号在已加载的 DLL
   （msvcrt/ucrtbase/kernel32/...）导出表里。这里先查主模块，再用
   Toolhelp32 遍历本进程已加载模块逐个 GetProcAddress，近似 POSIX 的
   全局符号表搜索。 */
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
    /* MinGW 的 POSIX 兼容名与 CRT 导出名不同（如 getpid 在可执行文件里是
       指向 msvcrt!_getpid 的导入桩）。只对语义完全等价的已知别名做一次
       回退；仍找不到就按原错误抛 OSError，绝不返回空指针。 */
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
