// runtime/win_shim/win_shim.c —— Win64 上 POSIX API 的最小实现（0.744）
//
// rt_os.c 只用少量 POSIX 调用（目录遍历、lstat、uname、getuid 系、urandom、
// environ）；MinGW 没提供的部分在这里补齐，避免为 Windows 重写整套 os 模块。
#include <windows.h>
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/stat.h>
#include <sys/utsname.h>

#include "utf8.h"

/* ── dirent：FindFirstFileW + . / .. 补项 ────────────────────────── */
struct DIR {
    HANDLE h;
    WIN32_FIND_DATAW fd;
    int stage; /* 0=. 1=.. 2=实时 3=结束 */
    struct dirent ent;
};

DIR* opendir(const char* path) {
    DIR* d = (DIR*)calloc(1, sizeof(DIR));
    if (!d) return NULL;
    size_t plen = strlen(path);
    size_t cap = plen + 4;
    char* pattern = (char*)malloc(cap);
    if (!pattern) { free(d); errno = ENOMEM; return NULL; }
    while (plen > 0 && (path[plen - 1] == '/' || path[plen - 1] == '\\')) {
        if (plen == 1 || (plen == 3 && path[1] == ':')) break;
        --plen;
    }
    if (plen == 2 && path[1] == ':') {
        snprintf(pattern, cap, "%c:\\*", path[0]);
    } else if (plen > 0 && (path[plen - 1] == '/' || path[plen - 1] == '\\')) {
        snprintf(pattern, cap, "%.*s*", (int)plen, path);
    } else {
        snprintf(pattern, cap, "%.*s\\*", (int)plen, path);
    }
    wchar_t* wide = pa_win_path(pattern);
    free(pattern);
    if (!wide) { free(d); return NULL; }
    d->h = FindFirstFileW(wide, &d->fd);
    free(wide);
    if (d->h == INVALID_HANDLE_VALUE) { free(d); errno = ENOENT; return NULL; }
    d->stage = 0;
    return d;
}

struct dirent* readdir(DIR* d) {
    if (!d) return NULL;
    if (d->stage == 0) { d->stage = 1; strcpy(d->ent.d_name, "."); return &d->ent; }
    if (d->stage == 1) { d->stage = 2; strcpy(d->ent.d_name, ".."); return &d->ent; }
    if (d->stage == 3) return NULL;
    if (d->stage == 2 && d->fd.cFileName[0] != '\0') {
        if (!WideCharToMultiByte(CP_UTF8, 0, d->fd.cFileName, -1, d->ent.d_name,
                                 sizeof d->ent.d_name, NULL, NULL)) {
            errno = EILSEQ;
            return NULL;
        }
        if (!FindNextFileW(d->h, &d->fd)) d->stage = 3;
        return &d->ent;
    }
    d->stage = 3;
    return NULL;
}

int closedir(DIR* d) {
    if (!d) return -1;
    if (d->h != INVALID_HANDLE_VALUE) FindClose(d->h);
    free(d);
    return 0;
}

/* ── lstat：Windows 无符号链接概念，等同 stat ────────────────────── */
int lstat(const char* path, struct stat* st) { return stat(path, st); }

#ifndef S_ISLNK
#define S_ISLNK(m) 0
#endif

/* ── uname：填一套 Windows 值 ───────────────────────────────────── */
int uname(struct utsname* u) {
    if (!u) return -1;
    memset(u, 0, sizeof *u);
    strcpy(u->sysname, "Windows");
    WCHAR wname[256];
    DWORD wn = (DWORD)(sizeof wname / sizeof wname[0]);
    if (GetComputerNameW(wname, &wn)) {
        if (WideCharToMultiByte(CP_UTF8, 0, wname, -1, u->nodename, (int)sizeof u->nodename,
                                NULL, NULL) == 0)
            strcpy(u->nodename, "localhost");
    } else {
        strcpy(u->nodename, "localhost");
    }
    OSVERSIONINFOW vi;
    memset(&vi, 0, sizeof vi);
    vi.dwOSVersionInfoSize = sizeof vi;
    GetVersionExW(&vi);
    snprintf(u->release, sizeof u->release, "%lu.%lu.%lu", (unsigned long)vi.dwMajorVersion,
             (unsigned long)vi.dwMinorVersion, (unsigned long)vi.dwBuildNumber);
    strcpy(u->version, "Windows");
    strcpy(u->machine, "AMD64");
    return 0;
}

/* ── uid 系：Windows 没有 POSIX uid，统一 0 ─────────────────────── */
unsigned getuid(void) { return 0; }
unsigned geteuid(void) { return 0; }
unsigned getppid(void) { return 0; }

/* ── environ：使用 MinGW/CRT 标准 _environ（MSVCRT 与 UCRT 通用）─────── */
char** pa_win_environ(void) {
    return _environ;
}

/* ── urandom：advapi32!SystemFunction036（RtlGenRandom）──────────── */
int pa_win_urandom(void* buf, size_t n) {
    extern BOOLEAN SystemFunction036(void*, ULONG);
    return SystemFunction036(buf, (ULONG)n) ? 0 : -1;
}

/* -- strptime: rt_time.c uses it, MinGW has none. Supports %Y %m %d %H %M %S
   %f %z and literals; unknown directive returns NULL (caller reports ValueError).

   0.953（P2）：按 CPython/glibc 的字段正则收紧 —— %Y 最多吃 4 位、其余字段最多 2 位
   且带范围校验；两位越界时退回一位（与 glibc 的 3[01]|[12]\d|0[1-9]|[1-9] 同口径）。
   以前用 atoi 吃尽连续数字，%Y%m%d 会把整串 20240229 当成年份，13 月/0 日也照收。 -- */

/* %Y：吃 1~4 位（glibc 口径）。 */
static const char* win_strptime_year(const char* s, int* out) {
    const char* p = s;
    int v = 0, n = 0;
    while (n < 4 && *p >= '0' && *p <= '9') {
        v = v * 10 + (*p - '0');
        ++p;
        ++n;
    }
    if (n == 0) return NULL;
    *out = v;
    return p;
}

/* 两位字段：先试满 maxw 位，越界再退回一位（模拟 glibc 正则的分支顺序）。 */
static const char* win_strptime_int(const char* s, int maxw, int lo, int hi, int* out) {
    const char* p = s;
    int v = 0, n = 0;
    while (n < maxw && *p >= '0' && *p <= '9') {
        v = v * 10 + (*p - '0');
        ++p;
        ++n;
    }
    if (n == maxw && v >= lo && v <= hi) {
        *out = v;
        return p;
    }
    if (*s >= '0' && *s <= '9' && *s - '0' >= lo && *s - '0' <= hi) {
        *out = *s - '0';
        return s + 1;
    }
    return NULL;
}

char* strptime(const char* s, const char* fmt, struct tm* tm) {
    if (!s || !fmt || !tm) return NULL;
    memset(tm, 0, sizeof *tm);
    tm->tm_isdst = -1;
    while (*fmt) {
        if (*fmt == '%') {
            ++fmt;
            int v = 0;
            if (*fmt == 'Y') {
                const char* p = win_strptime_year(s, &v);
                if (!p) return NULL;
                tm->tm_year = v - 1900;
                s = p;
            } else if (*fmt == 'm') {
                const char* p = win_strptime_int(s, 2, 1, 12, &v);
                if (!p) return NULL;
                tm->tm_mon = v - 1;
                s = p;
            } else if (*fmt == 'd') {
                const char* p = win_strptime_int(s, 2, 1, 31, &v);
                if (!p) return NULL;
                tm->tm_mday = v;
                s = p;
            } else if (*fmt == 'H') {
                const char* p = win_strptime_int(s, 2, 0, 23, &v);
                if (!p) return NULL;
                tm->tm_hour = v;
                s = p;
            } else if (*fmt == 'M') {
                const char* p = win_strptime_int(s, 2, 0, 59, &v);
                if (!p) return NULL;
                tm->tm_min = v;
                s = p;
            } else if (*fmt == 'S') {
                const char* p = win_strptime_int(s, 2, 0, 61, &v);
                if (!p) return NULL;
                tm->tm_sec = v;
                s = p;
            } else if (*fmt == 'f' || *fmt == 'z') {
                while (*s >= '0' && *s <= '9') ++s;
                if (*fmt == 'z' && (*s == '+' || *s == '-')) ++s;
            } else if (*fmt == '%') { if (*s++ != '%') return NULL; }
            else { return NULL; }
            ++fmt;
        } else if (*fmt == ' ') {
            while (*s == ' ' || *s == '\t') ++s;
            while (*fmt == ' ') ++fmt;
        } else {
            if (*s != *fmt) return NULL;
            ++s;
            ++fmt;
        }
    }
    return (char*)s;
}
