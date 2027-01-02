// Win64 POSIX entry points for the self-hosted runtime kernels.
//
// The C runtime units reach POSIX behavior through the static inline pa_*
// helpers and macros in rt_api_platform.h; the shared self-hosted kernels
// (runtime/selfhost/*.py) are compiled once and emit direct calls to the POSIX
// names instead. This file exposes those names as real symbols with the Linux
// data layouts the kernels are written against (struct tm 56B, struct statvfs
// 112B, struct pollfd 8B with Linux POLL* bits), backed by the same Win32
// implementations so both layers behave identically.
#include "rt_api_platform.h"
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <wchar.h>
#include <stdarg.h>

#undef poll
#undef localtime_r
#undef gmtime_r
#undef clock_gettime
#undef nanosleep
#undef realpath
#undef sysconf
#undef mkdir
#undef timegm

#include "utf8.h"

// iconv is header-only (static inline) in utf8_codec.h; rename it on include
// so the external POSIX symbols can delegate to the same implementation.
#define iconv_open pa_codec_iconv_open
#define iconv_close pa_codec_iconv_close
#define iconv pa_codec_iconv
#include "utf8_codec.h"
#undef iconv_open
#undef iconv_close
#undef iconv

// Clocks without libwinpthread: realtime (0) from FILETIME, monotonic (1) from QPC,
// process/thread CPU time (2/3) from GetProcessTimes/GetThreadTimes.
// Self-hosted kernels use Linux x86_64 struct timespec (16B: int64_t sec,
// int64_t nsec); writing int64_t tv_nsec also clears the upper 32-bit pad of
// Win64's 32-bit long tv_nsec for C callers.
typedef struct PaLinuxTimespec {
    int64_t tv_sec;
    int64_t tv_nsec;
} PaLinuxTimespec;

int pa_shim_clock_gettime(clockid_t clock_id, struct timespec* tp) __asm__("clock_gettime");
int pa_shim_clock_gettime(clockid_t clock_id, struct timespec* tp) {
    if (!tp) { errno = EINVAL; return -1; }
    PaLinuxTimespec* out = (PaLinuxTimespec*)tp;
    if (clock_id == 1) {  // CLOCK_MONOTONIC
        static LARGE_INTEGER freq;
        LARGE_INTEGER now;
        if (freq.QuadPart == 0) QueryPerformanceFrequency(&freq);
        QueryPerformanceCounter(&now);
        out->tv_sec = (int64_t)(now.QuadPart / freq.QuadPart);
        out->tv_nsec = (int64_t)((now.QuadPart % freq.QuadPart) * 1000000000LL / freq.QuadPart);
        return 0;
    }
    if (clock_id == 2 || clock_id == 3) {
        FILETIME c, e, k, u;
        BOOL ok = clock_id == 2 ? GetProcessTimes(GetCurrentProcess(), &c, &e, &k, &u)
                                : GetThreadTimes(GetCurrentThread(), &c, &e, &k, &u);
        if (ok) {
            ULARGE_INTEGER kk, uu;
            kk.LowPart = k.dwLowDateTime; kk.HighPart = k.dwHighDateTime;
            uu.LowPart = u.dwLowDateTime; uu.HighPart = u.dwHighDateTime;
            uint64_t total = kk.QuadPart + uu.QuadPart;  /* 100ns units */
            out->tv_sec = (int64_t)(total / 10000000ULL);
            out->tv_nsec = (int64_t)((total % 10000000ULL) * 100ULL);
            return 0;
        }
    }
    {
        FILETIME ft;
        ULARGE_INTEGER u;
        GetSystemTimeAsFileTime(&ft);
        u.LowPart = ft.dwLowDateTime;
        u.HighPart = ft.dwHighDateTime;
        u.QuadPart -= 116444736000000000ULL;
        out->tv_sec = (int64_t)(u.QuadPart / 10000000ULL);
        out->tv_nsec = (int64_t)((u.QuadPart % 10000000ULL) * 100ULL);
        return 0;
    }
}

int pa_shim_nanosleep(const struct timespec* req, struct timespec* rem) __asm__("nanosleep");
int pa_shim_nanosleep(const struct timespec* req, struct timespec* rem) {
    (void)rem;
    if (!req) { errno = EINVAL; return -1; }
    int64_t ms = (int64_t)req->tv_sec * 1000 + (int64_t)(req->tv_nsec / 1000000);
    if (ms == 0 && req->tv_nsec > 0) ms = 1;
    while (ms > 0) {
        DWORD chunk = ms > 2147483647LL ? 2147483647UL : (DWORD)ms;
        Sleep(chunk);
        ms -= (int64_t)chunk;
    }
    return 0;
}

// Recursive mutex without libwinpthread: zero-initialized state is valid, so
// both bss statics and pthread_mutex_init() buffers work in the 40-byte slot.
typedef struct PaShimMutex {
    volatile LONG count;
    DWORD owner;
    LONG rec;
} PaShimMutex;

int pthread_mutexattr_init(void* attr) { if (attr) *(int*)attr = 0; return 0; }
int pthread_mutexattr_settype(void* attr, int type) { (void)type; if (attr) *(int*)attr = type; return 0; }
int pthread_mutexattr_destroy(void* attr) { (void)attr; return 0; }
int pthread_mutex_init(void* m, const void* attr) { (void)attr; (void)m; return 0; }
int pthread_mutex_lock(void* m) {
    PaShimMutex* mu = (PaShimMutex*)m;
    DWORD self = GetCurrentThreadId();
    if (mu->owner == self) { mu->rec++; return 0; }
    while (InterlockedCompareExchange(&mu->count, 1, 0) != 0) SwitchToThread();
    mu->owner = self;
    mu->rec = 1;
    return 0;
}
int pthread_mutex_unlock(void* m) {
    PaShimMutex* mu = (PaShimMutex*)m;
    if (mu->rec > 1) { mu->rec--; return 0; }
    mu->rec = 0;
    mu->owner = 0;
    InterlockedExchange(&mu->count, 0);
    return 0;
}


int* __errno_location(void) { return _errno(); }

// stdio/environ data symbols the shared kernels load directly (Linux ABI:
// `movq stdout(%rip), %rax`). MinGW exposes stdout/stderr/stdin as macros
// over __acrt_iob_func() and has no `environ` variable, so publish real data
// symbols initialized from the CRT and resynced after setenv/unsetenv.
static FILE* pa_crt_stream(int which) {
    return which == 0 ? stdin : which == 1 ? stdout : stderr;
}
#undef stdin
#undef stdout
#undef stderr
#undef environ
FILE* stdin;
FILE* stdout;
FILE* stderr;
char** environ;

static SRWLOCK pa_win_env_lock = SRWLOCK_INIT;
static volatile int pa_win_env_ready = 0;

static void pa_win_sync_utf8_environ(void) {
    AcquireSRWLockExclusive(&pa_win_env_lock);
    LPWCH block = GetEnvironmentStringsW();
    if (!block) {
        environ = _environ;
        pa_win_env_ready = 1;
        ReleaseSRWLockExclusive(&pa_win_env_lock);
        return;
    }
    size_t count = 0;
    for (const wchar_t* p = block; *p; p += wcslen(p) + 1) {
        if (*p != L'=') ++count;
    }
    char** env = (char**)malloc((count + 1) * sizeof(char*));
    if (!env) {
        FreeEnvironmentStringsW(block);
        ReleaseSRWLockExclusive(&pa_win_env_lock);
        return;
    }
    size_t i = 0;
    for (const wchar_t* p = block; *p; p += wcslen(p) + 1) {
        if (*p == L'=') continue;
        char* u = pa_win_utf8_from_wide(p);
        if (u) env[i++] = u;
    }
    env[i] = NULL;
    FreeEnvironmentStringsW(block);
    environ = env;
    pa_win_env_ready = 1;
    ReleaseSRWLockExclusive(&pa_win_env_lock);
}

static void pa_win_ensure_utf8_environ(void) {
    if (!pa_win_env_ready) {
        pa_win_sync_utf8_environ();
    }
}

extern void* pa_os_environ_raw(void);
void* pa_os_environ(void) {
    pa_win_ensure_utf8_environ();
    return pa_os_environ_raw();
}

__attribute__((constructor)) static void pa_posix_compat_init(void) {
    stdin = pa_crt_stream(0);
    stdout = pa_crt_stream(1);
    stderr = pa_crt_stream(2);
}

char* pa_win_getenv(const char* name) __asm__("getenv");
char* pa_win_getenv(const char* name) {
    if (!name || !*name) return NULL;
    wchar_t* wn = pa_win_path(name);
    if (!wn) return NULL;
    const wchar_t* wv = _wgetenv(wn);
    free(wn);
    if (!wv) return NULL;
    char* u = pa_win_utf8_from_wide(wv);
    if (!u) return NULL;
    // Small per-thread ring avoids leaks and keeps adjacent getenv calls valid.
    static _Thread_local char* tls_env[4];
    static _Thread_local unsigned tls_idx;
    unsigned slot = tls_idx++ & 3u;
    free(tls_env[slot]);
    tls_env[slot] = u;
    return u;
}

static char** pa_win_parse_cmdline_utf8(int64_t* out_argc) {
    const wchar_t* cmd = GetCommandLineW();
    if (!cmd || !*cmd) return NULL;
    size_t cap = 16, n = 0;
    char** argv = (char**)malloc(cap * sizeof(char*));
    wchar_t* buf = (wchar_t*)malloc((wcslen(cmd) + 1) * sizeof(wchar_t));
    if (!argv || !buf) { free(argv); free(buf); return NULL; }
    const wchar_t* p = cmd;
    while (*p == L' ' || *p == L'\t') ++p;
    // Arg 0 follows Microsoft CRT rules: quotes toggle without backslash escaping.
    size_t bl = 0;
    if (*p == L'"') {
        ++p;
        while (*p && *p != L'"') buf[bl++] = *p++;
        if (*p == L'"') ++p;
    } else {
        while (*p && *p != L' ' && *p != L'\t') buf[bl++] = *p++;
    }
    buf[bl] = L'\0';
    char* a0 = pa_win_utf8_from_wide(buf);
    if (!a0) { free(argv); free(buf); return NULL; }
    argv[n++] = a0;
    for (;;) {
        while (*p == L' ' || *p == L'\t') ++p;
        if (!*p) break;
        bl = 0;
        int in_q = 0;
        for (;;) {
            size_t bs = 0;
            while (*p == L'\\') { ++bs; ++p; }
            if (*p == L'"') {
                for (size_t k = 0; k < bs / 2; ++k) buf[bl++] = L'\\';
                if (bs & 1u) {
                    buf[bl++] = L'"';
                } else {
                    if (in_q && p[1] == L'"') {
                        buf[bl++] = L'"';
                        ++p;
                    } else {
                        in_q = !in_q;
                    }
                }
                ++p;
                continue;
            }
            for (size_t k = 0; k < bs; ++k) buf[bl++] = L'\\';
            if (!*p || (!in_q && (*p == L' ' || *p == L'\t'))) break;
            buf[bl++] = *p++;
        }
        buf[bl] = L'\0';
        char* u = pa_win_utf8_from_wide(buf);
        if (!u) {
            for (size_t k = 0; k < n; ++k) free(argv[k]);
            free(argv);
            free(buf);
            return NULL;
        }
        if (n + 2 > cap) {
            cap *= 2;
            char** na = (char**)realloc(argv, cap * sizeof(char*));
            if (!na) {
                free(u);
                for (size_t k = 0; k < n; ++k) free(argv[k]);
                free(argv);
                free(buf);
                return NULL;
            }
            argv = na;
        }
        argv[n++] = u;
    }
    free(buf);
    argv[n] = NULL;
    *out_argc = (int64_t)n;
    return argv;
}

extern void pa_sys_set_args_raw(int64_t argc, char** argv);
void pa_sys_set_args(int64_t argc, char** argv) {
    int64_t uargc = 0;
    char** uargv = pa_win_parse_cmdline_utf8(&uargc);
    if (uargv && uargc > 0) {
        pa_sys_set_args_raw(uargc, uargv);
        return;
    }
    pa_sys_set_args_raw(argc, argv);
}

void* memmem(const void* hay, size_t hlen, const void* needle, size_t nlen) {
    if (nlen == 0) return (void*)hay;
    if (nlen > hlen) return NULL;
    const unsigned char* h = (const unsigned char*)hay;
    const unsigned char* n = (const unsigned char*)needle;
    for (size_t i = 0; i + nlen <= hlen; ++i)
        if (h[i] == n[0] && memcmp(h + i, n, nlen) == 0) return (void*)(h + i);
    return NULL;
}

struct tm* localtime_r(const time_t* t, struct tm* out) {
    if (!t || !out) { errno = EINVAL; return NULL; }
    errno_t rc = localtime_s(out, t);
    if (rc != 0) { errno = rc; return NULL; }
    return out;
}

struct tm* gmtime_r(const time_t* t, struct tm* out) {
    if (!t || !out) { errno = EINVAL; return NULL; }
    errno_t rc = gmtime_s(out, t);
    if (rc != 0) { errno = rc; return NULL; }
    return out;
}

int setenv(const char* name, const char* value, int overwrite) {
    if (!name || !*name || strchr(name, '=')) { errno = EINVAL; return -1; }
    wchar_t* wn = pa_win_path(name);
    if (!wn) return -1;
    if (!overwrite && _wgetenv(wn)) { free(wn); return 0; }
    wchar_t* wv = pa_win_path(value ? value : "");
    if (!wv) { free(wn); return -1; }
    int rc = _wputenv_s(wn, wv);
    free(wv);
    free(wn);
    if (rc != 0) { errno = EINVAL; return -1; }
    if (pa_win_env_ready) pa_win_sync_utf8_environ();
    return 0;
}

int unsetenv(const char* name) {
    if (!name || !*name || strchr(name, '=')) { errno = EINVAL; return -1; }
    wchar_t* wn = pa_win_path(name);
    if (!wn) return -1;
    _wputenv_s(wn, L"");
    free(wn);
    if (pa_win_env_ready) pa_win_sync_utf8_environ();
    return 0;
}

char* realpath(const char* path, char* resolved) {
    if (!path) { errno = EINVAL; return NULL; }
    char* buf = pa_realpath(path, resolved);
    if (!buf) return NULL;
    if (resolved) {
        strcpy(resolved, buf);
        free(buf);
        return resolved;
    }
    return buf;
}

// Linux sysconf names used by the shared kernels.
long sysconf(int name) {
    if (name == 84) return pa_cpu_count();  // _SC_NPROCESSORS_ONLN
    if (name == 30) return 4096;            // _SC_PAGESIZE
    errno = EINVAL;
    return -1;
}

// Linux x86_64 struct statvfs (112B): f_bsize@0, f_frsize@8, f_blocks@16,
// f_bfree@24, f_bavail@32. Fragment size 1 makes blocks byte-exact, matching
// CPython's shutil.disk_usage on Windows.
int statvfs(const char* path, void* buf) {
    if (!path || !buf) { errno = EINVAL; return -1; }
    wchar_t* wp = pa_win_path(path);
    if (!wp) return -1;
    ULARGE_INTEGER avail, total, freeb;
    if (!GetDiskFreeSpaceExW(wp, &avail, &total, &freeb)) {
        DWORD e = GetLastError();
        free(wp);
        if (e == ERROR_FILE_NOT_FOUND || e == ERROR_PATH_NOT_FOUND) errno = ENOENT;
        else if (e == ERROR_ACCESS_DENIED) errno = EACCES;
        else errno = EINVAL;
        return -1;
    }
    free(wp);
    memset(buf, 0, 112);
    uint64_t* f = (uint64_t*)buf;
    f[0] = 1;
    f[1] = 1;
    f[2] = (uint64_t)total.QuadPart;
    f[3] = (uint64_t)freeb.QuadPart;
    f[4] = (uint64_t)avail.QuadPart;
    return 0;
}

// Linux pollfd layout (int fd; short events; short revents = 8B) with Linux
// POLL* bits, translated to WSAPoll's WSAPOLLFD array and Winsock event bits.
typedef struct PaLinuxPollfd {
    int fd;
    short events;
    short revents;
} PaLinuxPollfd;

static short pa_win_events(short ev) {
    short out = 0;
    if (ev & 0x001) out |= POLLRDNORM;
    if (ev & 0x004) out |= POLLWRNORM;
    return out;
}

static short pa_linux_revents(short rev) {
    short out = 0;
    if (rev & (POLLRDNORM | POLLRDBAND)) out |= 0x001;
    if (rev & POLLWRNORM) out |= 0x004;
    if (rev & POLLERR) out |= 0x008;
    if (rev & POLLHUP) out |= 0x010;
    if (rev & POLLNVAL) out |= 0x020;
    return out;
}

int poll(PaLinuxPollfd* fds, unsigned long n, int timeout) {
    if (n == 0) {
        if (timeout > 0) Sleep((DWORD)timeout);
        return 0;
    }
    if (!fds) return 0;
    WSAPOLLFD* socks = (WSAPOLLFD*)malloc(sizeof(WSAPOLLFD) * n);
    unsigned long* smap = (unsigned long*)malloc(sizeof(unsigned long) * n);
    if (!socks || !smap) {
        free(socks);
        free(smap);
        errno = ENOMEM;
        return -1;
    }
    unsigned long ns = 0;
    int ready = 0;
    for (unsigned long i = 0; i < n; ++i) {
        fds[i].revents = 0;
        int type = 0;
        int tlen = (int)sizeof type;
        if (pa_ws2.loaded &&
            pa_wsa_getsockopt((SOCKET)(intptr_t)fds[i].fd, SOL_SOCKET, SO_TYPE, (char*)&type,
                              &tlen) == 0) {
            socks[ns].fd = (SOCKET)(intptr_t)fds[i].fd;
            socks[ns].events = pa_win_events(fds[i].events);
            socks[ns].revents = 0;
            smap[ns] = i;
            ++ns;
            continue;
        }
        // Same non-socket rule as pa_poll: valid handles report ready, invalid
        // handles report POLLNVAL.
        intptr_t h = _get_osfhandle(fds[i].fd);
        if (h == -1) h = (intptr_t)fds[i].fd;
        DWORD hflags = 0;
        if (h == -1 || h == 0 || !GetHandleInformation((HANDLE)h, &hflags)) {
            fds[i].revents = 0x020;
            ++ready;
            continue;
        }
        short ev = (short)(fds[i].events & (0x001 | 0x004));
        fds[i].revents = ev;
        if (ev) ++ready;
    }
    if (ns) {
        int tmo = ready > 0 ? 0 : timeout;
        int rc = pa_wsa_WSAPoll(socks, (ULONG)ns, (INT)tmo);
        if (rc > 0) {
            for (unsigned long k = 0; k < ns; ++k) {
                if (!socks[k].revents) continue;
                fds[smap[k]].revents |= pa_linux_revents(socks[k].revents);
                ++ready;
            }
        } else if (rc == SOCKET_ERROR) {
            for (unsigned long k = 0; k < ns; ++k) {
                fds[smap[k]].revents |= 0x020;
                ++ready;
            }
        }
    }
    free(socks);
    free(smap);
    return ready;
}

// Path-taking POSIX calls: the runtime passes UTF-8 paths, while MinGW's
// narrow CRT entry points use the ANSI code page. Route every path through
// the wide API (win_shim/utf8.h) so non-ASCII names work on Win64.
// Linux x86_64 struct stat layout (144B) that the shared kernels read:
// dev@0, ino@8, nlink@16, mode@24(u32), uid@28, gid@32, rdev@40, size@48,
// blksize@56, blocks@64, atim@72(sec,nsec), mtim@88, ctim@104.
typedef struct PaLinuxStat {
    uint64_t st_dev;
    uint64_t st_ino;
    uint64_t st_nlink;
    uint32_t st_mode;
    uint32_t st_uid;
    uint32_t st_gid;
    uint32_t st_pad0;
    uint64_t st_rdev;
    int64_t st_size;
    int64_t st_blksize;
    int64_t st_blocks;
    int64_t st_atime_sec;
    int64_t st_atime_nsec;
    int64_t st_mtime_sec;
    int64_t st_mtime_nsec;
    int64_t st_ctime_sec;
    int64_t st_ctime_nsec;
    int64_t st_reserved[3];
} PaLinuxStat;

static void pa_linux_stat_fill(void* buf, const struct _stat64* w) {
    PaLinuxStat* o = (PaLinuxStat*)buf;
    memset(o, 0, sizeof *o);
    o->st_dev = (uint64_t)w->st_dev;
    o->st_ino = (uint64_t)w->st_ino;
    o->st_nlink = (uint64_t)(w->st_nlink > 0 ? w->st_nlink : 1);
    o->st_mode = (uint32_t)w->st_mode;
    o->st_size = (int64_t)w->st_size;
    o->st_atime_sec = (int64_t)w->st_atime;
    o->st_mtime_sec = (int64_t)w->st_mtime;
    o->st_ctime_sec = (int64_t)w->st_ctime;
}

static void pa_win_ft_to_timespec(const FILETIME* ft, int64_t* sec, int64_t* nsec) {
    ULARGE_INTEGER u;
    u.LowPart = ft->dwLowDateTime;
    u.HighPart = ft->dwHighDateTime;
    if (u.QuadPart < 116444736000000000ULL) {
        *sec = 0;
        *nsec = 0;
        return;
    }
    uint64_t v = u.QuadPart - 116444736000000000ULL;
    *sec = (int64_t)(v / 10000000ULL);
    *nsec = (int64_t)((v % 10000000ULL) * 100ULL);
}

// Fill file identity and UTC FILETIME timestamps (avoiding CRT _wstat64 TZ bugs).
static void pa_win_fill_handle_info(HANDLE h, PaLinuxStat* o) {
    BY_HANDLE_FILE_INFORMATION info;
    if (!GetFileInformationByHandle(h, &info)) return;
    uint64_t vino = ((uint64_t)info.nFileIndexHigh << 32) | (uint64_t)info.nFileIndexLow;
    if (vino != 0) {
        o->st_dev = (uint64_t)info.dwVolumeSerialNumber;
        o->st_ino = vino;
    }
    pa_win_ft_to_timespec(&info.ftLastAccessTime, &o->st_atime_sec, &o->st_atime_nsec);
    pa_win_ft_to_timespec(&info.ftLastWriteTime, &o->st_mtime_sec, &o->st_mtime_nsec);
    pa_win_ft_to_timespec(&info.ftCreationTime, &o->st_ctime_sec, &o->st_ctime_nsec);
}

static void pa_win_fill_file_info(const wchar_t* wp, PaLinuxStat* o) {
    HANDLE h = CreateFileW(wp, FILE_READ_ATTRIBUTES,
                           FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    if (h == INVALID_HANDLE_VALUE) return;
    pa_win_fill_handle_info(h, o);
    CloseHandle(h);
}


// MinGW declares stat/lstat/fstat/lseek with CRT signatures and asm labels
// (stat64i32, ...). Define the POSIX-named symbols through asm labels so the
// kernel objects resolve `stat` to this Linux-layout implementation.
int pa_linux_stat(const char* path, void* buf) __asm__("stat");
int pa_linux_stat(const char* path, void* buf) {
    if (!path || !buf) { errno = EINVAL; return -1; }
    wchar_t* wp = pa_win_path(path);
    if (!wp) return -1;
    struct _stat64 w;
    int rc = _wstat64(wp, &w);
    if (rc != 0) { free(wp); return -1; }
    pa_linux_stat_fill(buf, &w);
    pa_win_fill_file_info(wp, (PaLinuxStat*)buf);
    free(wp);
    return 0;
}

static int64_t pa_win_ft_to_sec(const FILETIME* ft) {
    int64_t sec = 0, nsec = 0;
    pa_win_ft_to_timespec(ft, &sec, &nsec);
    return sec;
}

int pa_linux_lstat(const char* path, void* buf) __asm__("lstat");
int pa_linux_lstat(const char* path, void* buf) {
    if (!path || !buf) { errno = EINVAL; return -1; }
    wchar_t* wp = pa_win_path(path);
    if (!wp) return -1;
    size_t wl = wcslen(wp);
    while (wl > 1 && (wp[wl - 1] == L'/' || wp[wl - 1] == L'\\')) {
        if (wl == 3 && wp[1] == L':') break;
        wp[--wl] = L'\0';
    }
    DWORD attrs = GetFileAttributesW(wp);
    if (attrs == INVALID_FILE_ATTRIBUTES) {
        DWORD e = GetLastError();
        free(wp);
        if (e == ERROR_FILE_NOT_FOUND || e == ERROR_PATH_NOT_FOUND || e == ERROR_INVALID_NAME) errno = ENOENT;
        else if (e == ERROR_ACCESS_DENIED) errno = EACCES;
        else errno = EINVAL;
        return -1;
    }
    if ((attrs & FILE_ATTRIBUTE_REPARSE_POINT) != 0) {
        WIN32_FIND_DATAW fd;
        HANDLE fh = FindFirstFileW(wp, &fd);
        if (fh != INVALID_HANDLE_VALUE) {
            FindClose(fh);
            if (fd.dwReserved0 == 0xA000000CUL) { /* IO_REPARSE_TAG_SYMLINK */
                PaLinuxStat* o = (PaLinuxStat*)buf;
                memset(o, 0, sizeof *o);
                o->st_nlink = 1;
                o->st_mode = 0120777U; /* S_IFLNK | 0777 */
                o->st_atime_sec = pa_win_ft_to_sec(&fd.ftLastAccessTime);
                o->st_mtime_sec = pa_win_ft_to_sec(&fd.ftLastWriteTime);
                o->st_ctime_sec = pa_win_ft_to_sec(&fd.ftCreationTime);
                HANDLE h = CreateFileW(wp, FILE_READ_ATTRIBUTES,
                                       FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                                       NULL, OPEN_EXISTING,
                                       FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
                if (h != INVALID_HANDLE_VALUE) {
                    BY_HANDLE_FILE_INFORMATION info;
                    if (GetFileInformationByHandle(h, &info)) {
                        o->st_dev = (uint64_t)info.dwVolumeSerialNumber;
                        o->st_ino = ((uint64_t)info.nFileIndexHigh << 32) | (uint64_t)info.nFileIndexLow;
                    }
                    CloseHandle(h);
                }
                free(wp);
                return 0;
            }
        }
    }
    free(wp);
    return pa_linux_stat(path, buf);
}

int pa_linux_fstat(int fd, void* buf) __asm__("fstat");
int pa_linux_fstat(int fd, void* buf) {
    if (!buf) { errno = EINVAL; return -1; }
    struct _stat64 w;
    if (_fstat64(fd, &w) != 0) return -1;
    pa_linux_stat_fill(buf, &w);
    intptr_t h = _get_osfhandle(fd);
    if (h != -1) pa_win_fill_handle_info((HANDLE)h, (PaLinuxStat*)buf);
    return 0;
}

// Linux O_* flags -> CRT _O_* flags; always binary (the file layer does its
// own newline translation) and UTF-8 path via _wopen.
static int pa_crt_open_flags(int lf) {
    int f = (lf & 3) | _O_BINARY;
    if (lf & 0x40) f |= _O_CREAT;
    if (lf & 0x80) f |= _O_EXCL;
    if (lf & 0x200) f |= _O_TRUNC;
    if (lf & 0x400) f |= _O_APPEND;
    return f;
}

static int pa_win_parent_is_file(const wchar_t* wp) {
    size_t len = wcslen(wp);
    wchar_t* copy = (wchar_t*)malloc((len + 1) * sizeof(wchar_t));
    if (!copy) return 0;
    memcpy(copy, wp, (len + 1) * sizeof(wchar_t));
    size_t min_len = 0;
    if (len >= 6 && copy[0] == L'\\' && copy[1] == L'\\' && copy[2] == L'?' && copy[3] == L'\\' &&
        copy[5] == L':')
        min_len = 7;
    else if (len >= 2 && copy[1] == L':')
        min_len = 3;
    int found = 0;
    while (len > min_len) {
        while (len > min_len && (copy[len - 1] == L'/' || copy[len - 1] == L'\\')) len--;
        while (len > min_len && copy[len - 1] != L'/' && copy[len - 1] != L'\\') len--;
        if (len <= min_len) break;
        size_t cut = len;
        while (cut > min_len && (copy[cut - 1] == L'/' || copy[cut - 1] == L'\\')) cut--;
        if (cut == 0) break;
        copy[cut] = L'\0';
        DWORD attrs = GetFileAttributesW(copy);
        if (attrs != INVALID_FILE_ATTRIBUTES) {
            if (!(attrs & FILE_ATTRIBUTE_DIRECTORY)) found = 1;
            break;
        }
        len = cut;
    }
    free(copy);
    return found;
}

static void pa_win_fix_open_errno(const wchar_t* wp) {
    if (errno == EACCES) {
        DWORD attrs = GetFileAttributesW(wp);
        if (attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY))
            errno = EISDIR;
    } else if (errno == ENOENT) {
        if (pa_win_parent_is_file(wp))
            errno = ENOTDIR;
    }
}

int open(const char* path, int flags, ...) {
    if (!path) { errno = EINVAL; return -1; }
    int mode = 0;
    if (flags & 0x40) {
        va_list ap;
        va_start(ap, flags);
        mode = va_arg(ap, int);
        va_end(ap);
    }
    wchar_t* wp = pa_win_path(path);
    if (!wp) return -1;
    int fd = _wopen(wp, pa_crt_open_flags(flags), mode);
    if (fd < 0) pa_win_fix_open_errno(wp);
    free(wp);
    return fd;
}

// Force binary mode in a stdio mode string ("r" -> "rb") and widen it.
static int pa_wide_mode(const char* mode, wchar_t* out, size_t cap) {
    size_t n = strlen(mode);
    if (n + 2 > cap) { errno = EINVAL; return 0; }
    size_t j = 0;
    int has_bin = 0;
    for (size_t i = 0; i < n; ++i) {
        char c = mode[i];
        if (c == 't') continue;
        if (c == 'b') has_bin = 1;
        out[j++] = (wchar_t)(unsigned char)c;
    }
    if (!has_bin) out[j++] = L'b';
    out[j] = 0;
    return 1;
}

FILE* fopen(const char* path, const char* mode) {
    if (!path || !mode) { errno = EINVAL; return NULL; }
    wchar_t wm[16];
    if (!pa_wide_mode(mode, wm, 16)) return NULL;
    wchar_t* wp = pa_win_path(path);
    if (!wp) return NULL;
    FILE* fp = _wfopen(wp, wm);
    if (!fp) pa_win_fix_open_errno(wp);
    free(wp);
    return fp;
}

FILE* fdopen(int fd, const char* mode) {
    if (!mode) { errno = EINVAL; return NULL; }
    char mb[16];
    size_t n = strlen(mode);
    if (n + 2 > sizeof mb) { errno = EINVAL; return NULL; }
    size_t j = 0;
    int has_bin = 0;
    for (size_t i = 0; i < n; ++i) {
        char c = mode[i];
        if (c == 't') continue;
        if (c == 'b') has_bin = 1;
        mb[j++] = c;
    }
    if (!has_bin) mb[j++] = 'b';
    mb[j] = 0;
    return _fdopen(fd, mb);
}

// 64-bit stdio positioning (MinGW off_t is 32-bit by default).
int pa_shim_fseeko(FILE* f, int64_t off, int whence) __asm__("fseeko");
int pa_shim_fseeko(FILE* f, int64_t off, int whence) { return _fseeki64(f, off, whence); }
int64_t pa_shim_ftello(FILE* f) __asm__("ftello");
int64_t pa_shim_ftello(FILE* f) { return _ftelli64(f); }
int64_t pa_linux_lseek(int fd, int64_t offset, int whence) __asm__("lseek");
int64_t pa_linux_lseek(int fd, int64_t offset, int whence) { return _lseeki64(fd, offset, whence); }

int ftruncate(int fd, int64_t length) {
    errno_t rc = _chsize_s(fd, length);
    if (rc != 0) { errno = (int)rc; return -1; }
    return 0;
}

int access(const char* path, int mode) {
    if (!path) { errno = EINVAL; return -1; }
    // X_OK has no Windows equivalent (existence is enough); _waccess accepts
    // only F_OK/R_OK/W_OK combinations.
    mode &= ~1;
    wchar_t* wp = pa_win_path(path);
    if (!wp) return -1;
    int rc = _waccess(wp, mode);
    free(wp);
    return rc;
}

int chmod(const char* path, int mode) {
    if (!path) { errno = EINVAL; return -1; }
    wchar_t* wp = pa_win_path(path);
    if (!wp) return -1;
    int rc = _wchmod(wp, mode);
    free(wp);
    return rc;
}

int chdir(const char* path) {
    if (!path) { errno = EINVAL; return -1; }
    wchar_t* wp = pa_win_path(path);
    if (!wp) return -1;
    int rc = _wchdir(wp);
    free(wp);
    return rc;
}

// MinGW declares mkdir(const char*) with one argument; the POSIX shape takes
// a mode too, so publish the symbol through an asm label.
int pa_linux_mkdir(const char* path, int mode) __asm__("mkdir");
int pa_linux_mkdir(const char* path, int mode) {
    (void)mode;
    if (!path) { errno = EINVAL; return -1; }
    wchar_t* wp = pa_win_path(path);
    if (!wp) return -1;
    int rc = _wmkdir(wp);
    free(wp);
    return rc;
}

int rmdir(const char* path) {
    if (!path) { errno = EINVAL; return -1; }
    wchar_t* wp = pa_win_path(path);
    if (!wp) return -1;
    int rc = _wrmdir(wp);
    free(wp);
    return rc;
}

int unlink(const char* path) {
    if (!path) { errno = EINVAL; return -1; }
    wchar_t* wp = pa_win_path(path);
    if (!wp) return -1;
    int rc = _wunlink(wp);
    if (rc != 0 && errno == EACCES) {
        // Directory symlinks cannot be removed with _wunlink on Windows.
        DWORD attrs = GetFileAttributesW(wp);
        if (attrs != INVALID_FILE_ATTRIBUTES &&
            (attrs & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) ==
                (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) {
            if (RemoveDirectoryW(wp)) rc = 0;
        }
    }
    free(wp);
    return rc;
}

int rename(const char* oldpath, const char* newpath) {
    // POSIX rename replaces an existing destination; _wrename fails with
    // EEXIST there, so use MoveFileExW with MOVEFILE_REPLACE_EXISTING.
    if (!oldpath || !newpath) { errno = EINVAL; return -1; }
    wchar_t* wo = pa_win_path(oldpath);
    if (!wo) return -1;
    wchar_t* wn = pa_win_path(newpath);
    if (!wn) { free(wo); return -1; }
    if (MoveFileExW(wo, wn, MOVEFILE_REPLACE_EXISTING)) {
        free(wo);
        free(wn);
        return 0;
    }
    DWORD e = GetLastError();
    free(wo);
    free(wn);
    if (e == ERROR_FILE_NOT_FOUND || e == ERROR_PATH_NOT_FOUND) errno = ENOENT;
    else if (e == ERROR_ACCESS_DENIED || e == ERROR_SHARING_VIOLATION) errno = EACCES;
    else if (e == ERROR_ALREADY_EXISTS || e == ERROR_FILE_EXISTS) errno = EEXIST;
    else errno = EINVAL;
    return -1;
}

char* getcwd(char* buf, int size) {
    wchar_t* wd = _wgetcwd(NULL, 0);
    if (!wd) return NULL;
    char* u = pa_win_utf8_from_wide(wd);
    free(wd);
    if (!u) return NULL;
    size_t n = strlen(u);
    if (!buf) {
        buf = (char*)malloc(n + 1);
        if (!buf) { free(u); errno = ENOMEM; return NULL; }
        memcpy(buf, u, n + 1);
    } else {
        if (size <= 0 || n + 1 > (size_t)size) { free(u); errno = ERANGE; return NULL; }
        memcpy(buf, u, n + 1);
    }
    free(u);
    return buf;
}

// POSIX iconv_t is pointer-sized: return intptr_t so a failed iconv_open gives
// a 64-bit -1 that the kernels' `!= -1` checks see (an int -1 would zero-extend).
intptr_t iconv_open(const char* to, const char* from) { return (intptr_t)pa_codec_iconv_open(to, from); }

size_t iconv(intptr_t cd, char** in, size_t* left, char** out, size_t* space) {
    size_t rc = pa_codec_iconv((int)cd, in, left, out, space);
    // Kernels check Linux EILSEQ (84); Windows CRT defines EILSEQ as 42.
    if (rc == (size_t)-1 && errno == EILSEQ) errno = 84;
    return rc;
}

int iconv_close(intptr_t cd) {
    pa_codec_iconv_close((int)cd);
    return 0;
}
