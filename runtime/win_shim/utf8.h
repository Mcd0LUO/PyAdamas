// Win64 的宽字符文件接口：运行期路径始终是 UTF-8，不能交给当前 ANSI 代码页。
#pragma once
#include <windows.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>

/* 调用者 free。每个 UTF-8 字节至多产生一个 UTF-16 码元。 */
static inline wchar_t* pa_win_path(const char* path) {
    size_t cap = strlen(path) + 1;
    if (cap > INT_MAX) { errno = ENAMETOOLONG; return NULL; }
    wchar_t* w = (wchar_t*)malloc(cap * sizeof(wchar_t));
    if (!w) { errno = ENOMEM; return NULL; }
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, w, (int)cap)) {
        free(w);
        errno = EILSEQ;
        return NULL;
    }
    return w;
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
