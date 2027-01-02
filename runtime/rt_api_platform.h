/* Platform headers, thread storage and nonlocal jump ABI. */
#pragma once

#include <math.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/* TLS qualifier for per-M globals on POSIX and Win64; #ifndef keeps compatibility with non-TLS linkers. */
#ifndef PA_MT_TLS
#define PA_MT_TLS __thread
#endif
#define PA_TEMP_TLS PA_MT_TLS

/* Allocation, reference release and GC sweep must agree on slab ownership. */
#if defined(PYADAMAS_ALLOC_DEBUG) || defined(__SANITIZE_ADDRESS__)
#define PA_INST_POOL_OFF 1
#elif defined(__clang__)
#define PA_INST_POOL_OFF __has_feature(address_sanitizer)
#else
#define PA_INST_POOL_OFF 0
#endif

/* Platform compatibility shims (Windows vs POSIX). */
#if defined(_WIN32)
#include <winsock2.h>
#include <windows.h>
#include <direct.h>
#include <io.h>
#include <process.h>
#include "win_shim/ws2_lazy.h"

/* MinGW _setjmp takes 2 arguments; runtime C code uses PA_C_SETJMP/PA_C_LONGJMP. */

/* nfds_t is missing in some MinGW headers. */
#ifndef nfds_t
#define nfds_t unsigned long
#endif

/* Map POSIX *_r helpers to Windows *_s with POSIX argument order. */
static inline struct tm* pa_localtime_r(const time_t* t, struct tm* out) {
    return localtime_s(out, t) == 0 ? out : NULL;
}
static inline struct tm* pa_gmtime_r(const time_t* t, struct tm* out) {
    return gmtime_s(out, t) == 0 ? out : NULL;
}
#define localtime_r(t, out) pa_localtime_r((t), (out))
#define gmtime_r(t, out) pa_gmtime_r((t), (out))

/* Synthetic clock ids mapped to GetSystemTimeAsFileTime and QueryPerformanceCounter. */
#ifndef CLOCK_REALTIME
#define CLOCK_REALTIME 0
#endif
#ifndef CLOCK_MONOTONIC
#define CLOCK_MONOTONIC 1
#endif

static inline int pa_clock_gettime(int clk, struct timespec* ts) {
    if (!ts) return -1;
    if (clk == CLOCK_MONOTONIC) {
        static LARGE_INTEGER freq;
        LARGE_INTEGER now;
        if (freq.QuadPart == 0) QueryPerformanceFrequency(&freq);
        QueryPerformanceCounter(&now);
        ts->tv_sec = (time_t)(now.QuadPart / freq.QuadPart);
        ts->tv_nsec = (long)((now.QuadPart % freq.QuadPart) * 1000000000LL / freq.QuadPart);
        return 0;
    }
    {
        FILETIME ft;
        ULARGE_INTEGER u;
        GetSystemTimeAsFileTime(&ft);
        u.LowPart = ft.dwLowDateTime;
        u.HighPart = ft.dwHighDateTime;
        /* Seconds between 1601-01-01 and 1970-01-01 in 100ns units. */
        u.QuadPart -= 116444736000000000ULL;
        ts->tv_sec = (time_t)(u.QuadPart / 10000000ULL);
        ts->tv_nsec = (long)((u.QuadPart % 10000000ULL) * 100ULL);
        return 0;
    }
}
#define clock_gettime(clk, ts) pa_clock_gettime((clk), (ts))

static inline int pa_nanosleep(const struct timespec* req, struct timespec* rem) {
    (void)rem;
    if (!req) return -1;
    DWORD ms = (DWORD)(req->tv_sec * 1000 + req->tv_nsec / 1000000);
    if (ms == 0 && req->tv_nsec > 0) ms = 1;
    Sleep(ms);
    return 0;
}
#define nanosleep(req, rem) pa_nanosleep((req), (rem))

/* Bridge POSIX poll() to WSAPoll():
   - invalid handles -> POLLNVAL
   - valid non-socket handles -> treated as immediately ready
   - sockets -> passed to WSAPoll (timeout 0 if another handle is already ready) */
static inline int pa_poll(struct pollfd* fds, unsigned long n, int timeout) {
    if (n == 0) {
        if (timeout > 0) Sleep((DWORD)timeout);
        return 0;
    }
    if (!fds) return 0;
    struct pollfd* socks = (struct pollfd*)malloc(sizeof(struct pollfd) * n);
    unsigned long* smap = (unsigned long*)malloc(sizeof(unsigned long) * n);
    if (!socks || !smap) {
        free(socks);
        free(smap);
        return -1;
    }
    unsigned long ns = 0;
    int ready = 0;
    for (unsigned long i = 0; i < n; ++i) {
        fds[i].revents = 0;
        /* Test socket first; skip if ws2_32 is not yet lazily loaded. */
        int type = 0;
        int tlen = (int)sizeof type;
        if (pa_ws2.loaded &&
            pa_wsa_getsockopt((SOCKET)(uintptr_t)fds[i].fd, SOL_SOCKET, SO_TYPE, (char*)&type,
                              &tlen) == 0) {
            socks[ns].fd = fds[i].fd;
            socks[ns].events = fds[i].events;
            socks[ns].revents = 0;
            smap[ns] = i;
            ++ns;
            continue;
        }
        /* Verify non-socket CRT fd or raw HANDLE validity via GetHandleInformation. */
        intptr_t h = _get_osfhandle(fds[i].fd);
        if (h == -1) h = (intptr_t)fds[i].fd;
        DWORD hflags = 0;
        if (h == -1 || h == 0 || !GetHandleInformation((HANDLE)h, &hflags)) {
            fds[i].revents = POLLNVAL;
            ++ready;
            continue;
        }
        short ev = (short)(fds[i].events & (POLLIN | POLLOUT));
        fds[i].revents = ev;
        if (ev) ++ready;
    }
    if (ns) {
        int tmo = ready > 0 ? 0 : timeout;
        int rc = pa_wsa_WSAPoll((WSAPOLLFD*)socks, (ULONG)ns, (INT)tmo);
        if (rc > 0) {
            for (unsigned long k = 0; k < ns; ++k) {
                if (!socks[k].revents) continue;
                fds[smap[k]].revents |= socks[k].revents;
                ++ready;
            }
        } else if (rc == SOCKET_ERROR) {
            for (unsigned long k = 0; k < ns; ++k) {
                fds[smap[k]].revents |= POLLNVAL;
                ++ready;
            }
        }
    }
    free(socks);
    free(smap);
    return ready;
}
#define poll(fds, n, timeout) pa_poll((fds), (n), (timeout))

#define mkdir(path, mode) _mkdir(path)

#define timegm(tm) _mkgmtime(tm)

static inline char* pa_realpath(const char* p, char* unused) {
    (void)unused;
    char* buf = (char*)malloc(_MAX_PATH);
    if (!buf) return NULL;
    if (_fullpath(buf, p, _MAX_PATH) == NULL) { free(buf); return NULL; }
    return buf;
}
#define realpath(p, r) pa_realpath((p), (r))

static inline long pa_cpu_count(void) {
    SYSTEM_INFO si;
    GetSystemInfo(&si);
    return (long)(si.dwNumberOfProcessors ? si.dwNumberOfProcessors : 1);
}
#define pa_SC_NPROCESSORS_ONLN 1
#define sysconf(x) pa_cpu_count()
#define _SC_NPROCESSORS_ONLN pa_SC_NPROCESSORS_ONLN

#else
#include <poll.h>
#include <unistd.h>
#include <sys/wait.h>
#endif
/* msvcrt longjmp uses SEH without .pdata for generated code; Win64 uses rt_exc.c setjmp/longjmp. */
#if defined(_WIN32)
#define PA_C_SETJMP(env) pa_win_setjmp((void*)(env))
#define PA_C_LONGJMP(env, val) pa_win_longjmp((void*)(env), (val))
#else
#define PA_C_SETJMP(env) _setjmp(env)
#define PA_C_LONGJMP(env, val) _longjmp((env), (val))
#endif

/* ELF uses .type/.size; COFF rejects both directives. */
#if defined(_WIN32)
#define PA_TYPE_FUNC(n)
#define PA_SIZE_FUNC(n)
#else
#define PA_TYPE_FUNC(n) ".type " #n ",@function\n"
#define PA_SIZE_FUNC(n) ".size " #n ", .-" #n "\n"
#endif
/* TLS scratch slots (0..1) for stat buffers so path/os helpers avoid malloc/free. */
void* pa_host_stat_buf(int64_t slot);
/* TLS 32B scratch for leaf dict hash/strmap probe helpers. */
void* pa_host_dict_buf(void);
/* Match the setjmp/longjmp ABI used by generated code. */
#if defined(_WIN32)
extern int pa_win_setjmp(void* env);
_Noreturn extern void pa_win_longjmp(void* env, int val);
#define PA_SETJMP(env) pa_win_setjmp((void*)(env))
/* Host platform for shared self-hosted kernels: path rules differ on Win64. */
int pa_host_is_windows(void);
/* Win64 POSIX shims live in runtime/win_shim/win_shim.c. */
unsigned getuid(void);
unsigned geteuid(void);
unsigned getppid(void);
char** pa_win_environ(void);
int pa_win_urandom(void* buf, size_t n);
#define PA_LONGJMP(env, val) pa_win_longjmp((void*)(env), (val))
#else
#define PA_SETJMP(env) _setjmp(env)
#define PA_LONGJMP(env, val) _longjmp((env), (val))
#endif
