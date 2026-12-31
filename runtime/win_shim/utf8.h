// Win64 wide-char path helpers: runtime paths are always UTF-8, never the ANSI code page.
#pragma once
#include <windows.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>

/* Caller frees; each UTF-8 byte produces at most one UTF-16 code unit. */
static inline wchar_t* pa_win_path_n(const char* path, size_t len) {
    if (len > (size_t)INT_MAX - 1) { errno = ENAMETOOLONG; return NULL; }
    if (len > 0 && memchr(path, '\0', len)) { errno = EINVAL; return NULL; }
    wchar_t* w = (wchar_t*)malloc((len + 1) * sizeof(wchar_t));
    if (!w) { errno = ENOMEM; return NULL; }
    if (len == 0) {
        w[0] = L'\0';
        return w;
    }
    int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, (int)len, w, (int)(len + 1));
    if (n <= 0) {
        free(w);
        errno = EILSEQ;
        return NULL;
    }
    w[n] = L'\0';
    return w;
}

static inline wchar_t* pa_win_path(const char* path) {
    return pa_win_path_n(path, strlen(path));
}

/* Convert wide UTF-16 string to heap-allocated UTF-8 (caller frees). */
static inline char* pa_win_utf8_from_wide(const wchar_t* w) {
    if (!w) { errno = EINVAL; return NULL; }
    int need = WideCharToMultiByte(CP_UTF8, 0, w, -1, NULL, 0, NULL, NULL);
    if (need <= 0) { errno = EILSEQ; return NULL; }
    char* out = (char*)malloc((size_t)need);
    if (!out) { errno = ENOMEM; return NULL; }
    if (!WideCharToMultiByte(CP_UTF8, 0, w, -1, out, need, NULL, NULL)) {
        free(out);
        errno = EILSEQ;
        return NULL;
    }
    return out;
}
