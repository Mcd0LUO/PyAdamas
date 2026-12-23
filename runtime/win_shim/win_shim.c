// runtime/win_shim/win_shim.c —— Win64 上 POSIX API 的最小实现（0.744）
//
// rt_os.c 只用少量 POSIX 调用（目录遍历、lstat、uname、getuid 系、urandom、
// environ）；MinGW 没提供的部分在这里补齐，避免为 Windows 重写整套 os 模块。
#include "ws2_lazy.h"
#include <windows.h>
#include <tlhelp32.h>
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

/* Win64 的父进程 pid：枚举进程快照找当前进程的 th32ParentProcessID。 */
unsigned getppid(void) {
    DWORD self = GetCurrentProcessId();
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) return 0;
    PROCESSENTRY32W pe;
    memset(&pe, 0, sizeof pe);
    pe.dwSize = sizeof pe;
    unsigned ppid = 0;
    if (Process32FirstW(snap, &pe)) {
        do {
            if (pe.th32ProcessID == self) {
                ppid = (unsigned)pe.th32ParentProcessID;
                break;
            }
        } while (Process32NextW(snap, &pe));
    }
    CloseHandle(snap);
    return ppid;
}

/* ── environ：使用 MinGW/CRT 标准 _environ（MSVCRT 与 UCRT 通用）─────── */
char** pa_win_environ(void) {
    return _environ;
}

/* ── urandom：懒加载 advapi32!SystemFunction036（RtlGenRandom）────────
   不在 PE 导入表里静态引用 ADVAPI32：空程序启动可少加载 ADVAPI32 及其
   RPCRT4/sechost 依赖链（约 6.4M cycles）。首次 os.urandom 才加载。 */
typedef BOOLEAN (WINAPI *PaRtlGenRandomFn)(PVOID, ULONG);
static INIT_ONCE urandom_once = INIT_ONCE_STATIC_INIT;
static PaRtlGenRandomFn urandom_fn = NULL;

static BOOL CALLBACK win_urandom_init_cb(PINIT_ONCE once, PVOID param, PVOID* ctx) {
    (void)once;
    (void)param;
    (void)ctx;
    HMODULE h = LoadLibraryW(L"advapi32.dll");
    if (!h) return FALSE;
    FARPROC p = GetProcAddress(h, "SystemFunction036");
    if (!p) return FALSE;
    memcpy(&urandom_fn, &p, sizeof p);
    return TRUE;
}

int pa_win_urandom(void* buf, size_t n) {
    if (!urandom_fn &&
        !InitOnceExecuteOnce(&urandom_once, win_urandom_init_cb, NULL, NULL))
        return -1;
    return urandom_fn(buf, (ULONG)n) ? 0 : -1;
}

/* ── 懒加载 ws2_32.dll ───────────────────────────────────────────── */
PaWs2Api pa_ws2;
static INIT_ONCE ws2_once = INIT_ONCE_STATIC_INIT;

#define PA_WS2_LOAD(field, sym)                                                    \
    do {                                                                           \
        FARPROC p_ = GetProcAddress(h, sym);                                       \
        if (!p_) {                                                                 \
            FreeLibrary(h);                                                        \
            return FALSE;                                                          \
        }                                                                          \
        memcpy(&pa_ws2.field, &p_, sizeof p_);                                     \
    } while (0)

static BOOL CALLBACK win_ws2_init_cb(PINIT_ONCE once, PVOID param, PVOID* ctx) {
    (void)once;
    (void)param;
    (void)ctx;
    HMODULE h = LoadLibraryW(L"ws2_32.dll");
    if (!h) return FALSE;
    PA_WS2_LOAD(WSAStartup_fn, "WSAStartup");
    PA_WS2_LOAD(WSAGetLastError_fn, "WSAGetLastError");
    PA_WS2_LOAD(socket_fn, "socket");
    PA_WS2_LOAD(closesocket_fn, "closesocket");
    PA_WS2_LOAD(bind_fn, "bind");
    PA_WS2_LOAD(listen_fn, "listen");
    PA_WS2_LOAD(accept_fn, "accept");
    PA_WS2_LOAD(connect_fn, "connect");
    PA_WS2_LOAD(send_fn, "send");
    PA_WS2_LOAD(recv_fn, "recv");
    PA_WS2_LOAD(sendto_fn, "sendto");
    PA_WS2_LOAD(recvfrom_fn, "recvfrom");
    PA_WS2_LOAD(setsockopt_fn, "setsockopt");
    PA_WS2_LOAD(getsockopt_fn, "getsockopt");
    PA_WS2_LOAD(ioctlsocket_fn, "ioctlsocket");
    PA_WS2_LOAD(shutdown_fn, "shutdown");
    PA_WS2_LOAD(getsockname_fn, "getsockname");
    PA_WS2_LOAD(getpeername_fn, "getpeername");
    PA_WS2_LOAD(gethostname_fn, "gethostname");
    PA_WS2_LOAD(getaddrinfo_fn, "getaddrinfo");
    PA_WS2_LOAD(freeaddrinfo_fn, "freeaddrinfo");
    PA_WS2_LOAD(inet_pton_fn, "inet_pton");
    PA_WS2_LOAD(inet_ntop_fn, "inet_ntop");
    PA_WS2_LOAD(htons_fn, "htons");
    PA_WS2_LOAD(ntohs_fn, "ntohs");
    PA_WS2_LOAD(htonl_fn, "htonl");
    PA_WS2_LOAD(WSAPoll_fn, "WSAPoll");
    pa_ws2.hmod = h;
    pa_ws2.loaded = 1;
    return TRUE;
}

#undef PA_WS2_LOAD

int pa_ws2_load_slow(void) {
    if (pa_ws2.loaded) return 1;
    if (pa_ws2.failed) return 0;
    if (!InitOnceExecuteOnce(&ws2_once, win_ws2_init_cb, NULL, NULL) || !pa_ws2.loaded) {
        pa_ws2.failed = 1;
        return 0;
    }
    return 1;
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
