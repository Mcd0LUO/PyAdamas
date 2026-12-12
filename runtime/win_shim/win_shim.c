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

/* ── dirent：FindFirstFileA + . / .. 补项 ────────────────────────── */
struct DIR {
    HANDLE h;
    WIN32_FIND_DATAA fd;
    int stage; /* 0=. 1=.. 2=实时 3=结束 */
    char pattern[MAX_PATH];
    struct dirent ent;
};

DIR* opendir(const char* path) {
    DIR* d = (DIR*)calloc(1, sizeof(DIR));
    if (!d) return NULL;
    snprintf(d->pattern, sizeof d->pattern, "%s\\*", path);
    d->h = FindFirstFileA(d->pattern, &d->fd);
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
        snprintf(d->ent.d_name, sizeof d->ent.d_name, "%s", d->fd.cFileName);
        if (!FindNextFileA(d->h, &d->fd)) d->stage = 3;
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
    DWORD n = (DWORD)sizeof u->nodename;
    if (!GetComputerNameA(u->nodename, &n)) strcpy(u->nodename, "localhost");
    OSVERSIONINFOA vi;
    memset(&vi, 0, sizeof vi);
    vi.dwOSVersionInfoSize = sizeof vi;
    GetVersionExA(&vi);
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

/* ── environ：走 CRT 的 __p__environ ─────────────────────────────── */
char** pa_win_environ(void) {
    __declspec(dllimport) extern char*** __p__environ(void);
    return *__p__environ();
}

/* ── urandom：advapi32!SystemFunction036（RtlGenRandom）──────────── */
int pa_win_urandom(void* buf, size_t n) {
    extern BOOLEAN SystemFunction036(void*, ULONG);
    return SystemFunction036(buf, (ULONG)n) ? 0 : -1;
}

/* -- strptime: rt_time.c uses it, MinGW has none. Supports %Y %m %d %H %M %S
   %f %z and literals; unknown directive returns NULL (caller reports ValueError). -- */
char* strptime(const char* s, const char* fmt, struct tm* tm) {
    if (!s || !fmt || !tm) return NULL;
    memset(tm, 0, sizeof *tm);
    tm->tm_isdst = -1;
    while (*fmt) {
        if (*fmt == '%') {
            ++fmt;
            if (*fmt == 'Y') { tm->tm_year = atoi(s) - 1900; while (*s >= '0' && *s <= '9') ++s; }
            else if (*fmt == 'm') { tm->tm_mon = atoi(s) - 1; while (*s >= '0' && *s <= '9') ++s; }
            else if (*fmt == 'd') { tm->tm_mday = atoi(s); while (*s >= '0' && *s <= '9') ++s; }
            else if (*fmt == 'H') { tm->tm_hour = atoi(s); while (*s >= '0' && *s <= '9') ++s; }
            else if (*fmt == 'M') { tm->tm_min = atoi(s); while (*s >= '0' && *s <= '9') ++s; }
            else if (*fmt == 'S') { tm->tm_sec = atoi(s); while (*s >= '0' && *s <= '9') ++s; }
            else if (*fmt == 'f' || *fmt == 'z') {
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
