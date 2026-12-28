#ifndef PYADAMAS_RT_OS_PRIVATE_H
#define PYADAMAS_RT_OS_PRIVATE_H

#include "rt_internal.h"

#include <stdio.h>
#include <string.h>
#include <errno.h>
#if defined(_WIN32)
#include <ctype.h>
#include "win_shim/utf8.h"
#endif

static inline void os_raise(const char* what, int err) {
    const char* type = "OSError";
    switch (err) {
        case ENOENT: type = "FileNotFoundError"; break;
        case EEXIST: type = "FileExistsError"; break;
        case EACCES:
        case EPERM: type = "PermissionError"; break;
        case ENOTDIR: type = "NotADirectoryError"; break;
        case EISDIR: type = "IsADirectoryError"; break;
        default: break;
    }
    char buf[512];
    snprintf(buf, sizeof buf, "%s: %s", what, strerror(err));
    pa_raise_c(type, buf);
}

#if defined(_WIN32)
static inline int os_is_sep(char c) { return c == '/' || c == '\\'; }

static inline int64_t os_win_drive(const char* p, int64_t n) {
    if (n >= 2 && isalpha((unsigned char)p[0]) && p[1] == ':') return 2;
    return 0;
}
#else
static inline int os_is_sep(char c) { return c == '/'; }
#endif

#endif
