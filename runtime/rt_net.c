// rt_net.c: native TCP/Unix sockets with integer fds (no extra heap objects).
// Blocking fds yield through the vthread scheduler on EAGAIN; explicit
// non-blocking fds raise BlockingIOError.
#if !defined(_WIN32) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE 1   /* accept4 / SOCK_CLOEXEC (Linux) */
#endif
#include "rt_internal.h"

#if defined(_WIN32)

/* Win64 (Winsock2) implementation matching POSIX signatures and semantics.
   Blocking fds temporarily toggle FIONBIO inside vthreads and yield via
   pa_vt_wait_fd_nowait on WSAEWOULDBLOCK; explicit set_nonblocking(True) fds
   raise BlockingIOError. socketpair uses loopback TCP with TCP_NODELAY. */
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <ws2tcpip.h>

/* Route Winsock calls through ws2_lazy.h to avoid statically importing WS2_32.dll. */
#define WSAStartup pa_wsa_WSAStartup
#define WSAGetLastError pa_wsa_WSAGetLastError
#define socket pa_wsa_socket
#define closesocket pa_wsa_closesocket
#define bind pa_wsa_bind
#define listen pa_wsa_listen
#define accept pa_wsa_accept
#define connect pa_wsa_connect
#define send pa_wsa_send
#define recv pa_wsa_recv
#define sendto pa_wsa_sendto
#define recvfrom pa_wsa_recvfrom
#define setsockopt pa_wsa_setsockopt
#define getsockopt pa_wsa_getsockopt
#define ioctlsocket pa_wsa_ioctlsocket
#define shutdown pa_wsa_shutdown
#define getsockname pa_wsa_getsockname
#define getpeername pa_wsa_getpeername
#define gethostname pa_wsa_gethostname
#define getaddrinfo pa_wsa_getaddrinfo
#define freeaddrinfo pa_wsa_freeaddrinfo
#define inet_pton pa_wsa_inet_pton
#define inet_ntop pa_wsa_inet_ntop
#define htons pa_wsa_htons
#define ntohs pa_wsa_ntohs
#define htonl pa_wsa_htonl
#define WSAPoll pa_wsa_WSAPoll

static void net_raise(const char* what, int code);

static INIT_ONCE net_win_once = INIT_ONCE_STATIC_INIT;
static DWORD net_win_wsa_err = 0;

static BOOL CALLBACK net_win_init_cb(PINIT_ONCE once, PVOID param, PVOID* ctx) {
    (void)once;
    (void)param;
    (void)ctx;
    WSADATA wd;
    int rc = WSAStartup(MAKEWORD(2, 2), &wd);
    if (rc != 0) {
        net_win_wsa_err = (DWORD)rc;
        return FALSE;
    }
    return TRUE;
}

static void net_win_ready(void) {
    if (!InitOnceExecuteOnce(&net_win_once, net_win_init_cb, NULL, NULL)) {
        char buf[128];
        snprintf(buf, sizeof buf, "net: WSAStartup failed (%lu)",
                 (unsigned long)net_win_wsa_err);
        pa_raise_c("OSError", buf);
    }
}

static void net_win_err_text(int code, char* out, size_t cap) {
    wchar_t wbuf[512];
    DWORD n = FormatMessageW(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, NULL,
                             (DWORD)code, MAKELANGID(LANG_NEUTRAL, SUBLANG_DEFAULT), wbuf,
                             (DWORD)(sizeof wbuf / sizeof wbuf[0]), NULL);
    if (!n) {
        snprintf(out, cap, "winsock error %d", code);
        return;
    }
    while (n > 0 && (wbuf[n - 1] == L'\r' || wbuf[n - 1] == L'\n' || wbuf[n - 1] == L' ' ||
                     wbuf[n - 1] == L'.'))
        wbuf[--n] = L'\0';
    if (!wbuf[0] || WideCharToMultiByte(CP_UTF8, 0, wbuf, -1, out, (int)cap, NULL, NULL) == 0)
        snprintf(out, cap, "winsock error %d", code);
}

static void net_raise(const char* what, int code) {
    const char* type = "OSError";
    switch (code) {
        case WSAEWOULDBLOCK: type = "BlockingIOError"; break;
        case WSAETIMEDOUT: type = "TimeoutError"; break;
        case WSAECONNREFUSED:
        case WSAECONNRESET:
        case WSAECONNABORTED:
        case WSAESHUTDOWN: type = "ConnectionError"; break;
        default: break;
    }
    char eb[256], buf[512];
    net_win_err_text(code, eb, sizeof eb);
    snprintf(buf, sizeof buf, "%s: %s", what, eb);
    pa_raise_c(type, buf);
}

static void net_raise_gai(const char* what, int rc) {
    char buf[1024];
    char mbuf[512];
    const char* msg = "name resolution failed";
    WCHAR* wmsg = gai_strerrorW(rc);
    if (wmsg && *wmsg &&
        WideCharToMultiByte(CP_UTF8, 0, wmsg, -1, mbuf, (int)sizeof mbuf, NULL, NULL) != 0)
        msg = mbuf;
    snprintf(buf, sizeof buf, "%s: %s", what, msg);
    pa_raise_c("OSError", buf);
}

static SOCKET net_sock(int64_t fd) { return (SOCKET)(uintptr_t)fd; }

/* Tracks sockets explicitly marked non-blocking (Winsock cannot query FIONBIO and lacks MSG_DONTWAIT). */
static SRWLOCK net_win_nb_lock = SRWLOCK_INIT;
static SOCKET* net_win_nb_list = NULL;
static size_t net_win_nb_len = 0;
static size_t net_win_nb_cap = 0;

static int net_win_is_nb(SOCKET s) {
    AcquireSRWLockShared(&net_win_nb_lock);
    int found = 0;
    for (size_t i = 0; i < net_win_nb_len; ++i) {
        if (net_win_nb_list[i] == s) {
            found = 1;
            break;
        }
    }
    ReleaseSRWLockShared(&net_win_nb_lock);
    return found;
}

static void net_win_nb_set(SOCKET s, int on) {
    AcquireSRWLockExclusive(&net_win_nb_lock);
    size_t idx = net_win_nb_len;
    for (size_t i = 0; i < net_win_nb_len; ++i) {
        if (net_win_nb_list[i] == s) {
            idx = i;
            break;
        }
    }
    if (on) {
        if (idx == net_win_nb_len) {
            if (net_win_nb_len == net_win_nb_cap) {
                size_t nc = net_win_nb_cap ? net_win_nb_cap * 2 : 32;
                SOCKET* nl = (SOCKET*)realloc(net_win_nb_list, nc * sizeof(SOCKET));
                if (nl) {
                    net_win_nb_list = nl;
                    net_win_nb_cap = nc;
                }
            }
            if (net_win_nb_len < net_win_nb_cap) net_win_nb_list[net_win_nb_len++] = s;
        }
    } else if (idx < net_win_nb_len) {
        net_win_nb_list[idx] = net_win_nb_list[--net_win_nb_len];
    }
    ReleaseSRWLockExclusive(&net_win_nb_lock);
}

static int net_win_enter_nb(SOCKET s) {
    if (!pa_vt_active() || net_win_is_nb(s)) return 0;
    u_long one = 1u;
    if (ioctlsocket(s, FIONBIO, &one) != 0) return 0;
    return 1;
}

static void net_win_reassert_nb(SOCKET s, int entered) {
    if (!entered) return;
    u_long one = 1u;
    (void)ioctlsocket(s, FIONBIO, &one);
}

static void net_win_leave_nb(SOCKET s, int entered) {
    if (!entered) return;
    u_long zero = 0u;
    (void)ioctlsocket(s, FIONBIO, &zero);
}

/* Best-effort non-inheritable handle matching POSIX CLOEXEC. */
static SOCKET net_win_socket_new(int type, int proto) {
    SOCKET s = socket(AF_INET, type, proto);
    if (s == INVALID_SOCKET) net_raise("socket", WSAGetLastError());
    SetHandleInformation((HANDLE)(uintptr_t)s, HANDLE_FLAG_INHERIT, 0);
    return s;
}

static int net_resolve4(const char* host, int64_t port, int passive, struct sockaddr_in* out) {
    memset(out, 0, sizeof *out);
    out->sin_family = AF_INET;
    out->sin_port = htons((u_short)(port & 0xffff));
    if (port >= 0 && port <= 65535 && inet_pton(AF_INET, host, &out->sin_addr) == 1) return 0;
    memset(out, 0, sizeof *out);
    char service[24];
    snprintf(service, sizeof service, "%lld", (long long)port);
    struct addrinfo hints;
    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    hints.ai_protocol = IPPROTO_TCP;
    hints.ai_flags = AI_NUMERICSERV | (passive ? AI_PASSIVE : 0);
    struct addrinfo* res = NULL;
    int rc = getaddrinfo(host, service, &hints, &res);
    if (rc != 0) return rc;
    memcpy(out, res->ai_addr, sizeof(struct sockaddr_in));
    freeaddrinfo(res);
    return 0;
}

int64_t pa_net_socket(void) {
    net_win_ready();
    return (int64_t)(uintptr_t)net_win_socket_new(SOCK_STREAM, IPPROTO_TCP);
}

int64_t pa_net_socket_dgram(void) {
    net_win_ready();
    return (int64_t)(uintptr_t)net_win_socket_new(SOCK_DGRAM, IPPROTO_UDP);
}

/* Emulate AF_UNIX socketpair via loopback TCP with TCP_NODELAY. */
PyAdamasList* pa_net_socketpair(void) {
    net_win_ready();
    SOCKET ls = INVALID_SOCKET, a = INVALID_SOCKET, b = INVALID_SOCKET;
    int err = 0;
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof addr);
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = 0;
    ls = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (ls == INVALID_SOCKET) { err = WSAGetLastError(); goto fail; }
    if (bind(ls, (struct sockaddr*)&addr, (int)sizeof addr) != 0) {
        err = WSAGetLastError();
        goto fail;
    }
    {
        int alen = (int)sizeof addr;
        if (getsockname(ls, (struct sockaddr*)&addr, &alen) != 0) {
            err = WSAGetLastError();
            goto fail;
        }
    }
    if (listen(ls, 1) != 0) { err = WSAGetLastError(); goto fail; }
    a = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (a == INVALID_SOCKET) { err = WSAGetLastError(); goto fail; }
    if (connect(a, (struct sockaddr*)&addr, (int)sizeof addr) != 0) {
        err = WSAGetLastError();
        goto fail;
    }
    b = accept(ls, NULL, NULL);
    if (b == INVALID_SOCKET) { err = WSAGetLastError(); goto fail; }
    closesocket(ls);
    ls = INVALID_SOCKET;
    {
        int one = 1;
        (void)setsockopt(a, IPPROTO_TCP, TCP_NODELAY, (const char*)&one, (int)sizeof one);
        (void)setsockopt(b, IPPROTO_TCP, TCP_NODELAY, (const char*)&one, (int)sizeof one);
    }
    SetHandleInformation((HANDLE)(uintptr_t)a, HANDLE_FLAG_INHERIT, 0);
    SetHandleInformation((HANDLE)(uintptr_t)b, HANDLE_FLAG_INHERIT, 0);
    return pa_tuple_new_filled(2, 0, (int64_t)(uintptr_t)a, (int64_t)(uintptr_t)b, 0, 0);
fail:
    if (ls != INVALID_SOCKET) closesocket(ls);
    if (a != INVALID_SOCKET) closesocket(a);
    if (b != INVALID_SOCKET) closesocket(b);
    net_raise("socketpair", err);
    return NULL;
}

void pa_net_bind(int64_t fd, PyAdamasStr* host, int64_t port) {
    net_win_ready();
    struct sockaddr_in addr;
    int rc = net_resolve4(host->data, port, 1, &addr);
    if (rc != 0) net_raise_gai("bind", rc);
    int one = 1;
    (void)setsockopt(net_sock(fd), SOL_SOCKET, SO_REUSEADDR, (const char*)&one, (int)sizeof one);
    if (bind(net_sock(fd), (struct sockaddr*)&addr, (int)sizeof addr) != 0)
        net_raise("bind", WSAGetLastError());
}

void pa_net_listen(int64_t fd, int64_t backlog) {
    net_win_ready();
    if (backlog <= 0) backlog = 1;
    if (backlog > SOMAXCONN) backlog = SOMAXCONN;
    if (listen(net_sock(fd), (int)backlog) != 0) net_raise("listen", WSAGetLastError());
}

int64_t pa_net_accept(int64_t fd) {
    net_win_ready();
    SOCKET s = net_sock(fd);
    int entered = net_win_enter_nb(s);
    SOCKET c = INVALID_SOCKET;
    int err = 0;
    for (;;) {
        c = accept(s, NULL, NULL);
        if (c != INVALID_SOCKET) break;
        err = WSAGetLastError();
        if (err == WSAEINTR) continue;
        if (err == WSAEWOULDBLOCK && entered) {
            pa_vt_wait_fd_nowait(fd, 1);
            net_win_reassert_nb(s, entered);
            continue;
        }
        break;
    }
    net_win_leave_nb(s, entered);
    if (c == INVALID_SOCKET) net_raise("accept", err);
    SetHandleInformation((HANDLE)(uintptr_t)c, HANDLE_FLAG_INHERIT, 0);
    return (int64_t)(uintptr_t)c;
}

void pa_net_connect(int64_t fd, PyAdamasStr* host, int64_t port) {
    net_win_ready();
    struct sockaddr_in addr;
    int rc = net_resolve4(host->data, port, 0, &addr);
    if (rc != 0) net_raise_gai("connect", rc);
    SOCKET s = net_sock(fd);
    int entered = net_win_enter_nb(s);
    int cr;
    do {
        cr = connect(s, (struct sockaddr*)&addr, (int)sizeof addr);
    } while (cr != 0 && WSAGetLastError() == WSAEINTR);
    if (cr != 0) {
        int e = WSAGetLastError();
        if (entered && (e == WSAEWOULDBLOCK || e == WSAEINPROGRESS)) {
            pa_vt_wait_fd_nowait(fd, 2);
            int so_err = 0;
            int sl = (int)sizeof so_err;
            if (getsockopt(s, SOL_SOCKET, SO_ERROR, (char*)&so_err, &sl) != 0)
                so_err = WSAGetLastError();
            net_win_leave_nb(s, entered);
            if (so_err != 0) net_raise("connect", so_err);
            return;
        }
        net_win_leave_nb(s, entered);
        /* Winsock reports WSAEWOULDBLOCK for non-blocking connect; match POSIX EINPROGRESS (OSError). */
        if (e == WSAEWOULDBLOCK || e == WSAEINPROGRESS || e == WSAEALREADY) {
            char buf[128];
            snprintf(buf, sizeof buf, "connect: Operation now in progress");
            pa_raise_c("OSError", buf);
        }
        net_raise("connect", e);
    }
    net_win_leave_nb(s, entered);
}

int64_t pa_net_send(int64_t fd, PyAdamasStr* data) {
    net_win_ready();
    size_t total = data->len > 0 ? (size_t)data->len : 0;
    if (total == 0) return 0;
    int chunk = total > (size_t)INT_MAX ? INT_MAX : (int)total;
    SOCKET s = net_sock(fd);
    int entered = net_win_enter_nb(s);
    int n = 0, err = 0;
    for (;;) {
        n = send(s, data->data, chunk, 0);
        if (n >= 0) break;
        err = WSAGetLastError();
        if (err == WSAEINTR) continue;
        if (err == WSAEWOULDBLOCK && entered) {
            pa_vt_wait_fd_nowait(fd, 2);
            net_win_reassert_nb(s, entered);
            continue;
        }
        break;
    }
    net_win_leave_nb(s, entered);
    if (n < 0) net_raise("send", err);
    return (int64_t)n;
}

int64_t pa_net_send_all(int64_t fd, PyAdamasStr* data) {
    net_win_ready();
    SOCKET s = net_sock(fd);
    int entered = net_win_enter_nb(s);
    int64_t sent = 0;
    int err = 0;
    while (sent < data->len) {
        size_t remain = (size_t)(data->len - sent);
        int chunk = remain > (size_t)INT_MAX ? INT_MAX : (int)remain;
        int n = send(s, data->data + sent, chunk, 0);
        if (n > 0) {
            sent += (int64_t)n;
            continue;
        }
        if (n == 0) break;
        int e = WSAGetLastError();
        if (e == WSAEINTR) continue;
        if (e == WSAEWOULDBLOCK && entered) {
            pa_vt_wait_fd_nowait(fd, 2);
            net_win_reassert_nb(s, entered);
            continue;
        }
        err = e;
        break;
    }
    net_win_leave_nb(s, entered);
    if (err != 0) net_raise("send_all", err);
    return sent;
}

PyAdamasStr* pa_net_recv(int64_t fd, int64_t n) {
    net_win_ready();
    int64_t want = n > 0 ? n : 1;
    PyAdamasStr* s = str_alloc_raw(want);
    char* buf = (char*)s->data;
    int len = n <= 0 ? 0 : (n > INT_MAX ? INT_MAX : (int)n);
    SOCKET sk = net_sock(fd);
    int entered = net_win_enter_nb(sk);
    int got = 0, err = 0;
    for (;;) {
        got = recv(sk, buf, len, 0);
        if (got >= 0) break;
        err = WSAGetLastError();
        if (err == WSAEINTR) continue;
        if (err == WSAEWOULDBLOCK && entered) {
            pa_vt_wait_fd_nowait(fd, 1);
            net_win_reassert_nb(sk, entered);
            continue;
        }
        break;
    }
    net_win_leave_nb(sk, entered);
    if (got < 0) {
        pa_rc_dec(s);
        net_raise("recv", err);
    }
    buf[got] = '\0';
    s->len = (int64_t)got;
    s->pub = (int64_t)got;   /* bytes invariant: pub == byte length. */
    return s;
}

int64_t pa_net_sendto(int64_t fd, PyAdamasStr* data, PyAdamasStr* host, int64_t port) {
    net_win_ready();
    struct sockaddr_in addr;
    int rc = net_resolve4(host->data, port, 1, &addr);
    if (rc != 0) net_raise_gai("sendto", rc);
    size_t total = data->len > 0 ? (size_t)data->len : 0;
    int chunk = total > (size_t)INT_MAX ? INT_MAX : (int)total;
    SOCKET sk = net_sock(fd);
    int entered = net_win_enter_nb(sk);
    int n = 0, err = 0;
    for (;;) {
        n = sendto(sk, data->data, chunk, 0, (struct sockaddr*)&addr,
                   (int)sizeof addr);
        if (n >= 0) break;
        err = WSAGetLastError();
        if (err == WSAEINTR) continue;
        if (err == WSAEWOULDBLOCK && entered) {
            pa_vt_wait_fd_nowait(fd, 2);
            net_win_reassert_nb(sk, entered);
            continue;
        }
        break;
    }
    net_win_leave_nb(sk, entered);
    if (n < 0) net_raise("sendto", err);
    return (int64_t)n;
}

PyAdamasList* pa_net_recvfrom(int64_t fd, int64_t n) {
    net_win_ready();
    int64_t want = n > 0 ? n : 1;
    PyAdamasStr* s = str_alloc_raw(want);
    pa_gc_pin(s);
    char* buf = (char*)s->data;
    int len = want > INT_MAX ? INT_MAX : (int)want;
    struct sockaddr_in from;
    SOCKET sk = net_sock(fd);
    int entered = net_win_enter_nb(sk);
    int got = 0, err = 0;
    for (;;) {
        int fl = (int)sizeof from;
        memset(&from, 0, sizeof from);
        got = recvfrom(sk, buf, len, 0, (struct sockaddr*)&from, &fl);
        if (got >= 0) break;
        err = WSAGetLastError();
        if (err == WSAEINTR) continue;
        if (err == WSAEWOULDBLOCK && entered) {
            pa_vt_wait_fd_nowait(fd, 1);
            net_win_reassert_nb(sk, entered);
            continue;
        }
        break;
    }
    net_win_leave_nb(sk, entered);
    if (got < 0) {
        pa_gc_unpin(s);
        pa_rc_dec(s);
        net_raise("recvfrom", err);
    }
    buf[got] = '\0';
    s->len = (int64_t)got;
    s->pub = (int64_t)got;
    char hostbuf[64];
    if (!inet_ntop(AF_INET, &from.sin_addr, hostbuf, sizeof hostbuf)) hostbuf[0] = '\0';
    int port = (int)ntohs(from.sin_port);
    PyAdamasStr* h = str_new(hostbuf, (int64_t)strlen(hostbuf));
    pa_gc_pin(h);
    PyAdamasList* out = pa_tuple_new_filled(3, 2, (int64_t)(uintptr_t)s,
                                           (int64_t)(uintptr_t)h, (int64_t)port, 0);
    pa_gc_unpin(h);
    pa_gc_unpin(s);
    return out;
}

PyAdamasStr* pa_net_gethostname(void) {
    net_win_ready();
    char buf[256];
    buf[0] = '\0';
    if (gethostname(buf, (int)sizeof buf) != 0) net_raise("gethostname", WSAGetLastError());
    buf[sizeof buf - 1] = '\0';
    return str_new(buf, (int64_t)strlen(buf));
}

PyAdamasStr* pa_net_getpeername_host(int64_t fd) {
    net_win_ready();
    struct sockaddr_in addr;
    int len = (int)sizeof addr;
    if (getpeername(net_sock(fd), (struct sockaddr*)&addr, &len) != 0)
        net_raise("getpeername", WSAGetLastError());
    char buf[64];
    if (!inet_ntop(AF_INET, &addr.sin_addr, buf, sizeof buf)) buf[0] = '\0';
    return str_new(buf, (int64_t)strlen(buf));
}

PyAdamasStr* pa_net_getsockname_host(int64_t fd) {
    net_win_ready();
    struct sockaddr_in addr;
    int len = (int)sizeof addr;
    if (getsockname(net_sock(fd), (struct sockaddr*)&addr, &len) != 0)
        net_raise("getsockname", WSAGetLastError());
    char buf[64];
    if (!inet_ntop(AF_INET, &addr.sin_addr, buf, sizeof buf)) buf[0] = '\0';
    return str_new(buf, (int64_t)strlen(buf));
}

void pa_net_setsockopt_int(int64_t fd, int64_t level, int64_t name, int64_t value) {
    net_win_ready();
    int v = (int)value;
    if (setsockopt(net_sock(fd), (int)level, (int)name, (const char*)&v, (int)sizeof v) != 0)
        net_raise("setsockopt", WSAGetLastError());
}

int64_t pa_net_getsockopt_int(int64_t fd, int64_t level, int64_t name) {
    net_win_ready();
    int v = 0;
    int len = (int)sizeof v;
    if (getsockopt(net_sock(fd), (int)level, (int)name, (char*)&v, &len) != 0)
        net_raise("getsockopt", WSAGetLastError());
    return (int64_t)v;
}

PyAdamasStr* pa_net_resolve(PyAdamasStr* host) {
    net_win_ready();
    struct addrinfo hints;
    struct addrinfo* res = NULL;
    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    int rc = getaddrinfo(host->data, NULL, &hints, &res);
    if (rc != 0) net_raise_gai("resolve", rc);
    char buf[64];
    const struct sockaddr_in* sin = (const struct sockaddr_in*)res->ai_addr;
    if (!inet_ntop(AF_INET, &sin->sin_addr, buf, sizeof buf)) buf[0] = '\0';
    freeaddrinfo(res);
    return str_new(buf, (int64_t)strlen(buf));
}

void pa_net_close(int64_t fd) {
    net_win_ready();
    SOCKET s = net_sock(fd);
    net_win_nb_set(s, 0);
    if (closesocket(s) != 0) {
        int e = WSAGetLastError();
        /* Ignore WSAENOTSOCK, matching POSIX close ignoring EBADF. */
        if (e != WSAENOTSOCK) net_raise("close", e);
    }
}

void pa_net_shutdown(int64_t fd, int64_t how) {
    net_win_ready();
    int h;
    switch (how) {
        case 0: h = SD_RECEIVE; break;
        case 1: h = SD_SEND; break;
        case 2: h = SD_BOTH; break;
        default: pa_raise_c("ValueError", "shutdown: how must be 0/1/2");
    }
    if (shutdown(net_sock(fd), h) != 0) net_raise("shutdown", WSAGetLastError());
}

void pa_net_set_nonblocking(int64_t fd, int64_t on) {
    net_win_ready();
    SOCKET s = net_sock(fd);
    u_long mode = on ? 1u : 0u;
    if (ioctlsocket(s, FIONBIO, &mode) != 0)
        net_raise("set_nonblocking", WSAGetLastError());
    net_win_nb_set(s, on != 0);
}

int64_t pa_net_getsockname_port(int64_t fd) {
    net_win_ready();
    struct sockaddr_storage ss;
    int sl = (int)sizeof ss;
    if (getsockname(net_sock(fd), (struct sockaddr*)&ss, &sl) != 0)
        net_raise("getsockname", WSAGetLastError());
    if (ss.ss_family == AF_INET)
        return (int64_t)ntohs(((struct sockaddr_in*)&ss)->sin_port);
    if (ss.ss_family == AF_INET6)
        return (int64_t)ntohs(((struct sockaddr_in6*)&ss)->sin6_port);
    return -1;
}

static int64_t net_poll_wait(int64_t fd, int64_t timeout_ms, short events) {
    WSAPOLLFD pfd;
    pfd.fd = net_sock(fd);
    pfd.events = events;
    pfd.revents = 0;
    int tmo = timeout_ms < 0 ? -1 : (timeout_ms > INT_MAX ? INT_MAX : (int)timeout_ms);
    int rc = WSAPoll(&pfd, 1, tmo);
    if (rc == SOCKET_ERROR) {
        int e = WSAGetLastError();
        if (e == WSAEINTR) return 0;
        net_raise("wait", e);
    }
    if (rc == 0) return 0;
    if (pfd.revents & (events | POLLHUP | POLLERR | POLLNVAL)) return 1;
    return 0;
}

int64_t pa_net_wait_readable(int64_t fd, int64_t timeout_ms) {
    net_win_ready();
    if (pa_vt_active() && timeout_ms < 0) return pa_vt_wait_fd(fd, 1, -1) ? 1 : 0;
    return net_poll_wait(fd, timeout_ms, POLLIN);
}

int64_t pa_net_wait_writable(int64_t fd, int64_t timeout_ms) {
    net_win_ready();
    if (pa_vt_active() && timeout_ms < 0) return pa_vt_wait_fd(fd, 2, -1) ? 1 : 0;
    return net_poll_wait(fd, timeout_ms, POLLOUT);
}

/* Win64 stubs: send coalescing and spin prefill are POSIX-only. */
void pa_net_sbuf_on_vt_block(void) {}
void pa_net_sbuf_on_vt_exit(void) {}
void pa_net_sbuf_on_vt_exit_noraise(void) {}
void pa_net_sbuf_vt_dispose(void** slot) { (void)slot; }
int pa_net_spin_prefillable(int64_t fd, int64_t token) { (void)fd; (void)token; return 0; }
int pa_net_spin_prefill(int64_t fd, int64_t token) { (void)fd; (void)token; return 0; }

#else /* POSIX */

#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <pthread.h>
#include <stdatomic.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

#if defined(MSG_DONTWAIT)
#define NET_HAVE_DONTWAIT 1
#else
#define MSG_DONTWAIT 0
#define NET_HAVE_DONTWAIT 0
#endif

/* Fast I/O path (PYADAMAS_NET_FASTIO, default on, 0 disables): issue syscalls
   with MSG_DONTWAIT first so ready I/O takes 1 syscall without changing O_NONBLOCK.
   Only on EAGAIN do we check user non-blocking state and wait via pa_vt_wait_fd_nowait. */
static int net_fastio(void) {
    static int on = -1;
    if (on < 0) {
        const char* v = getenv("PYADAMAS_NET_FASTIO");
        on = NET_HAVE_DONTWAIT && !(v && v[0] == '0' && v[1] == 0);
    }
    return on;
}

static void net_raise(const char* what, int err) {
    const char* type = "OSError";
    switch (err) {
        case EAGAIN: type = "BlockingIOError"; break;
        case ETIMEDOUT: type = "TimeoutError"; break;
        case ECONNREFUSED:
        case ECONNRESET:
        case EPIPE: type = "ConnectionError"; break;
        default: break;
    }
    char buf[512];
    snprintf(buf, sizeof buf, "%s: %s", what, strerror(err));
    pa_raise_c(type, buf);
}

static void net_raise_gai(const char* what, int rc) {
    char buf[512];
    snprintf(buf, sizeof buf, "%s: %s", what, gai_strerror(rc));
    pa_raise_c("OSError", buf);
}

// IPv4 resolution (passive=1 for bind). Fast path handles dotted literals via inet_pton.
static int net_resolve4(const char* host, int64_t port, int passive,
                        struct sockaddr_in* out) {
    memset(out, 0, sizeof *out);
    out->sin_family = AF_INET;
    out->sin_port = htons((uint16_t)(port & 0xffff));
    if (port >= 0 && port <= 65535 && inet_pton(AF_INET, host, &out->sin_addr) == 1) return 0;
    memset(out, 0, sizeof *out);
    char service[24];
    snprintf(service, sizeof service, "%lld", (long long)port);
    struct addrinfo hints;
    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    hints.ai_protocol = IPPROTO_TCP;
    hints.ai_flags = AI_NUMERICSERV | (passive ? AI_PASSIVE : 0);
    struct addrinfo* res = NULL;
    int rc = getaddrinfo(host, service, &hints, &res);
    if (rc != 0) return rc;
    memcpy(out, res->ai_addr, sizeof(struct sockaddr_in));
    freeaddrinfo(res);
    return 0;
}

static void net_cloexec(int fd) {
    int flags = fcntl(fd, F_GETFD, 0);
    if (flags >= 0) fcntl(fd, F_SETFD, flags | FD_CLOEXEC);
}

static int net_fd_nonblocking(int fd) {
    int flags = fcntl(fd, F_GETFL, 0);
    return flags >= 0 && (flags & O_NONBLOCK) != 0;
}
/* Track O_NONBLOCK for net-owned fds so fast I/O avoids fcntl(F_GETFL). Foreign
   fds (unknown entries) fall back to fcntl. Relaxed atomics keep TSan happy under M>1. */
#define NET_NB_FDS 4096
#define NET_NB_UNKNOWN 0
#define NET_NB_BLOCKING 1
#define NET_NB_NONBLOCK 2
static _Atomic unsigned char net_nb_flat[NET_NB_FDS];

static void net_nb_set(int fd, int nonblocking) {
    if (fd >= 0 && fd < NET_NB_FDS)
        atomic_store_explicit(&net_nb_flat[fd],
                              nonblocking ? NET_NB_NONBLOCK : NET_NB_BLOCKING,
                              memory_order_relaxed);
}

static void net_nb_del(int fd) {
    if (fd >= 0 && fd < NET_NB_FDS)
        atomic_store_explicit(&net_nb_flat[fd], NET_NB_UNKNOWN, memory_order_relaxed);
}

static int net_fd_nonblocking_io(int fd) {
    if (fd >= 0 && fd < NET_NB_FDS) {
        unsigned char k = atomic_load_explicit(&net_nb_flat[fd], memory_order_relaxed);
        if (k == NET_NB_BLOCKING) return 0;
        if (k == NET_NB_NONBLOCK) return 1;
    }
    return net_fd_nonblocking(fd);
}

/* Track fd kind so receive buffering applies only to net-owned stream sockets (never dgram/foreign). */
#define NET_KIND_UNKNOWN 0
#define NET_KIND_STREAM 1
#define NET_KIND_DGRAM 2
static _Atomic unsigned char net_kind_flat[NET_NB_FDS];

static void net_kind_set(int fd, int kind) {
    if (fd >= 0 && fd < NET_NB_FDS)
        atomic_store_explicit(&net_kind_flat[fd], (unsigned char)kind, memory_order_relaxed);
}

static int net_kind_get(int fd) {
    if (fd >= 0 && fd < NET_NB_FDS)
        return (int)atomic_load_explicit(&net_kind_flat[fd], memory_order_relaxed);
    return NET_KIND_UNKNOWN;
}

/* Stream receive buffer (PYADAMAS_NET_RECVBUF, default on, 0 disables): amortizes
   recv syscalls across reads without changing short-read/EOF/non-blocking semantics.
   Per-fd lock serializes concurrent readers under M>1. */
#define NET_RBUF_CAP (64 * 1024)   /* Cap; doubles from NET_RBUF_MIN on full reads. */
#define NET_RBUF_MIN (8 * 1024)

typedef struct NetRbuf {
    pthread_mutex_t mu;
    _Atomic int spin;   /* M>1 fast-path spinlock (PYADAMAS_NET_RBSPIN=0 falls back to mu). */
    char* data;
    int cap;
    int len;
    int off;
    int eof;
    int grow;  /* Previous read filled buffer; grow before next refill. */
} NetRbuf;

static _Atomic(NetRbuf*) net_rbuf_tab[NET_NB_FDS];

/* Lock only under M>1; reads the global mirror written by rt_vthread.c on 0->1 transition. */
static int net_mt_mode(void) { return pa_mt_concurrent_flag; }
/* M>1 per-fd spinlock for short critical sections (no yield points inside):
   spins with pause 64 times before sched_yield. PYADAMAS_NET_RBSPIN=0 uses pthread_mutex. */
static int net_rbspin_on(void) {
    static int v = -1;
    if (v < 0) {
        const char* e = getenv("PYADAMAS_NET_RBSPIN");
        v = !(e && e[0] == '0' && e[1] == 0);
    }
    return v;
}
#if defined(__x86_64__) || defined(__i386__)
#define NET_RB_CPU_RELAX() __builtin_ia32_pause()
#else
#define NET_RB_CPU_RELAX() ((void)0)
#endif
static inline void net_rb_spin_lock(NetRbuf* rb) {
    if (__atomic_exchange_n(&rb->spin, 1, __ATOMIC_ACQUIRE) == 0) return;
    int n = 0;
    while (__atomic_exchange_n(&rb->spin, 1, __ATOMIC_ACQUIRE)) {
        if (++n < 64) NET_RB_CPU_RELAX();
        else sched_yield();
    }
}
static inline void net_rb_spin_unlock(NetRbuf* rb) {
    __atomic_store_n(&rb->spin, 0, __ATOMIC_RELEASE);
}
#define NET_RB_LOCK(rb) do { \
    if (net_mt_mode()) { \
        if (net_rbspin_on()) net_rb_spin_lock(rb); \
        else pthread_mutex_lock(&(rb)->mu); \
    } \
} while (0)
#define NET_RB_UNLOCK(rb) do { \
    if (net_mt_mode()) { \
        if (net_rbspin_on()) net_rb_spin_unlock(rb); \
        else pthread_mutex_unlock(&(rb)->mu); \
    } \
} while (0)

/* M>1 recv syscall folding (no effect under M=1):
   - PYADAMAS_NET_BLOCKRECV (default on): folds EAGAIN+poll+recv into a timed blocking
     recv (SO_RCVTIMEO) when buffer stays at 8KB and scheduler allows blocking.
   - PYADAMAS_NET_WAITFIRST (default on): waits before recv when hint says fd was empty,
     re-probing directly every NET_WF_PROBE_EVERY calls. */
#define NET_BR_TIMEOUT_US 250
#define NET_WF_PROBE_EVERY 8
static _Atomic unsigned char net_bt_flat[NET_NB_FDS];
static _Atomic unsigned char net_wf_hint[NET_NB_FDS];
static _Atomic unsigned char net_wf_probe[NET_NB_FDS];

/* M>1 spin prefill (PYADAMAS_NET_SPINREAD, default on, 0 disables): lets idle
   scheduler spin call MSG_DONTWAIT recv directly into the waiter's buffer when it
   owns net_pf_owner[fd] and buffer stays empty at NET_RBUF_MIN. */
static _Atomic int64_t net_pf_owner[NET_NB_FDS];
static int net_spinread_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* v = getenv("PYADAMAS_NET_SPINREAD");
        on = !(v && v[0] == '0' && v[1] == 0);
    }
    return on;
}
static inline void net_pf_enter(int fdi) {
    if (net_spinread_on() && net_mt_mode()) {
        int64_t tok = pa_vt_current_token();
        if (tok) atomic_store_explicit(&net_pf_owner[fdi], tok, memory_order_relaxed);
    }
}
static inline void net_pf_leave(int fdi) {
    atomic_store_explicit(&net_pf_owner[fdi], 0, memory_order_relaxed);
}
/* Syscall-free eligibility check so mixed wait sets fall back cleanly to poll(0). */
int pa_net_spin_prefillable(int64_t fd, int64_t token) {
    if (!net_spinread_on() || !net_mt_mode()) return 0;
    int fdi = (int)fd;
    if (fdi < 0 || fdi >= NET_NB_FDS) return 0;
    if (atomic_load_explicit(&net_pf_owner[fdi], memory_order_relaxed) != token) return 0;
    if (net_kind_get(fdi) != NET_KIND_STREAM) return 0;
    return atomic_load_explicit(&net_rbuf_tab[fdi], memory_order_acquire) != NULL;
}
int pa_net_spin_prefill(int64_t fd, int64_t token) {
    if (!net_spinread_on() || !net_mt_mode()) return 0;
    int fdi = (int)fd;
    if (fdi < 0 || fdi >= NET_NB_FDS) return 0;
    if (atomic_load_explicit(&net_pf_owner[fdi], memory_order_relaxed) != token) return 0;
    if (net_kind_get(fdi) != NET_KIND_STREAM) return 0;
    NetRbuf* rb = atomic_load_explicit(&net_rbuf_tab[fdi], memory_order_acquire);
    if (!rb) return 0;
    NET_RB_LOCK(rb);
    if (rb->len > rb->off || rb->eof || rb->cap > NET_RBUF_MIN) {
        NET_RB_UNLOCK(rb);
        return 0;
    }
    ssize_t got;
    do {
        got = recv(fdi, rb->data, (size_t)rb->cap, MSG_DONTWAIT);
    } while (got < 0 && errno == EINTR);
    if (got > 0) {
        rb->len = (int)got;
        rb->off = 0;
        rb->grow = (got == rb->cap);
        NET_RB_UNLOCK(rb);
        return 1;
    }
    if (got == 0) {   /* EOF matches POLLHUP wakeup; waiter returns empty bytes. */
        rb->eof = 1;
        NET_RB_UNLOCK(rb);
        return 1;
    }
    int e = errno;
    NET_RB_UNLOCK(rb);
    return (e == EAGAIN || e == EWOULDBLOCK) ? -1 : 0;
}

static int net_blockrecv_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* v = getenv("PYADAMAS_NET_BLOCKRECV");
        on = NET_HAVE_DONTWAIT && !(v && v[0] == '0' && v[1] == 0);
    }
    return on;
}

static int net_waitfirst_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* v = getenv("PYADAMAS_NET_WAITFIRST");
        on = NET_HAVE_DONTWAIT && !(v && v[0] == '0' && v[1] == 0);
    }
    return on;
}

static int net_bt_get(int fd) {
    if (fd < 0 || fd >= NET_NB_FDS) return 0;
    return atomic_load_explicit(&net_bt_flat[fd], memory_order_relaxed) != 0;
}

/* Clear folding/wait tracking before fd reuse on close. */
static void net_bt_del(int fd) {
    if (fd < 0 || fd >= NET_NB_FDS) return;
    atomic_store_explicit(&net_bt_flat[fd], 0, memory_order_relaxed);
    atomic_store_explicit(&net_wf_hint[fd], 0, memory_order_relaxed);
    atomic_store_explicit(&net_wf_probe[fd], 0, memory_order_relaxed);
    atomic_store_explicit(&net_pf_owner[fd], 0, memory_order_relaxed);
}

/* Set SO_RCVTIMEO on net-owned blocking stream fds for folded blocking recv (leaves O_NONBLOCK untouched). */
static void net_set_rcvtimeo(int fd) {
    if (!net_fastio() || !net_blockrecv_on()) return;
    if (fd < 0 || fd >= NET_NB_FDS) return;
    struct timeval tv;
    tv.tv_sec = 0;
    tv.tv_usec = NET_BR_TIMEOUT_US;
    if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, (socklen_t)sizeof tv) == 0)
        atomic_store_explicit(&net_bt_flat[fd], 1, memory_order_relaxed);
}

/* Raise M>1 receive buffer cap to 256KB when send coalescing is enabled. */
#define NET_RBUF_CAP_MT (256 * 1024)
static int net_sndbuf_env_on(void);
static int net_rbuf_cap(void) {
    return (net_sndbuf_env_on() && net_mt_mode()) ? NET_RBUF_CAP_MT : NET_RBUF_CAP;
}

static int net_recvbuf_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* v = getenv("PYADAMAS_NET_RECVBUF");
        on = !(v && v[0] == '0' && v[1] == 0);
    }
    return on;
}

static NetRbuf* net_rbuf_get(int fd) {
    NetRbuf* rb = atomic_load_explicit(&net_rbuf_tab[fd], memory_order_acquire);
    if (rb) return rb;
    NetRbuf* nr = (NetRbuf*)calloc(1, sizeof(NetRbuf));
    if (!nr) panic_c("out of memory");
    nr->data = (char*)malloc(NET_RBUF_MIN);
    if (!nr->data) { free(nr); panic_c("out of memory"); }
    nr->cap = NET_RBUF_MIN;
    pthread_mutex_init(&nr->mu, NULL);
    NetRbuf* expect = NULL;
    if (!atomic_compare_exchange_strong_explicit(&net_rbuf_tab[fd], &expect, nr,
                                                memory_order_acq_rel, memory_order_acquire)) {
        pthread_mutex_destroy(&nr->mu);
        free(nr->data);
        free(nr);
        return expect;
    }
    return nr;
}

static void net_rbuf_del(int fd) {
    if (fd < 0 || fd >= NET_NB_FDS) return;
    NetRbuf* rb = atomic_exchange_explicit(&net_rbuf_tab[fd], NULL, memory_order_acq_rel);
    if (!rb) return;
    atomic_store_explicit(&net_pf_owner[fd], 0, memory_order_relaxed);
    pthread_mutex_destroy(&rb->mu);
    free(rb->data);
    free(rb);
}

/* True if buffer has unread bytes or EOF (immediate POLLIN readiness). */
static int net_rbuf_readable(int64_t fd) {
    if (!net_recvbuf_on()) return 0;
    int fdi = (int)fd;
    if (fdi < 0 || fdi >= NET_NB_FDS || net_kind_get(fdi) != NET_KIND_STREAM) return 0;
    NetRbuf* rb = atomic_load_explicit(&net_rbuf_tab[fdi], memory_order_acquire);
    if (!rb) return 0;
    NET_RB_LOCK(rb);
    int avail = (rb->len > rb->off) || rb->eof;
    NET_RB_UNLOCK(rb);
    return avail;
}

static int64_t net_now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + (int64_t)(ts.tv_nsec / 1000000);
}

static int64_t net_poll_wait(int64_t fd, int64_t timeout_ms, short events) {
    struct pollfd pfd;
    pfd.fd = (int)fd;
    pfd.events = events;
    pfd.revents = 0;
    int rc = poll(&pfd, 1, timeout_ms < 0 ? -1 : (int)timeout_ms);
    if (rc < 0) {
        if (errno == EINTR) return 0;
        net_raise("wait", errno);
    }
    if (rc == 0) return 0;
    if (pfd.revents & (events | POLLHUP | POLLERR | POLLNVAL)) return 1;
    return 0;
}
/* Wait for fd readiness (skips poll(0) precheck inside vthreads after EAGAIN). */
static void net_block_until(int64_t fd, short events) {
    if (pa_vt_active()) (void)pa_vt_wait_fd_nowait(fd, (events & POLLIN) ? 1 : 2);
    else (void)net_poll_wait(fd, -1, events);
}

/* On EAGAIN: raise BlockingIOError if user set O_NONBLOCK, else wait and retry. */
static void net_eagain_wait(int64_t fd, short events, const char* what) {
    int e = errno;
    if (net_fd_nonblocking_io((int)fd)) net_raise(what, e);
    net_block_until(fd, events);
}

/* M=1 send coalescing (PYADAMAS_NET_SNDBUF, default on, 0 disables): batches
   consecutive send_all calls on net-owned blocking stream fds inside vthreads.
   Flushed when full, on direct send/close/shutdown/set_nonblocking, before recv/wait,
   best-effort on vthread block, and synchronously on vthread exit. */
#define NET_SBUF_CAP (64 * 1024)
#define NET_SBUF_MIN (8 * 1024)

typedef struct NetSbuf {
    char* data;
    int cap;
    int off;    /* Already-sent prefix to avoid memmove on partial sends. */
    int len;    /* Pending slice is [off, off+len). */
    int grow;
    int fd;
    int listed;
    struct NetSbuf* prev;
    struct NetSbuf* next;
} NetSbuf;

static NetSbuf* net_sbuf_tab[NET_NB_FDS];
static NetSbuf* net_sbuf_pending;  /* Intrusive list of fds with pending buffered bytes. */
static int net_sbuf_pending_n;
static int net_sbuf_flush_depth;   /* Reentrancy guard for blocking flushes. */
/* Burst flag: first send_all after any other op goes direct; only consecutive send_all buffers. */
static unsigned char net_sbuf_hot[NET_NB_FDS];

static void net_sv_touch(int64_t fd);
static void net_sbuf_touch(int64_t fd) {
    int fdi = (int)fd;
    if (fdi >= 0 && fdi < NET_NB_FDS) net_sbuf_hot[fdi] = 0;
    net_sv_touch(fd);
}

static void net_sbuf_mark_hot(int64_t fd) {
    int fdi = (int)fd;
    if (fdi >= 0 && fdi < NET_NB_FDS) net_sbuf_hot[fdi] = 1;
}

static int net_sndbuf_env_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* v = getenv("PYADAMAS_NET_SNDBUF");
        on = NET_HAVE_DONTWAIT && !(v && v[0] == '0' && v[1] == 0);
    }
    return on;
}

/* Check live M mode without caching because M>1 is established on first spawn. */
static int net_sndbuf_on(void) {
    return net_sndbuf_env_on() && !pa_mt_concurrent_flag;
}

static int net_sbuf_ok(int64_t fd) {
    int fdi = (int)fd;
    if (fdi < 0 || fdi >= NET_NB_FDS) return 0;
    if (!net_sndbuf_on() || !pa_vt_active()) return 0;
    if (net_kind_get(fdi) != NET_KIND_STREAM) return 0;
    return !net_fd_nonblocking_io(fdi);
}

static void net_sbuf_unpend(NetSbuf* sb) {
    if (!sb->listed) return;
    if (sb->prev) sb->prev->next = sb->next;
    else net_sbuf_pending = sb->next;
    if (sb->next) sb->next->prev = sb->prev;
    sb->prev = sb->next = NULL;
    sb->listed = 0;
    net_sbuf_pending_n--;
}

static void net_sbuf_pend(NetSbuf* sb) {
    if (sb->listed) return;
    sb->prev = NULL;
    sb->next = net_sbuf_pending;
    if (net_sbuf_pending) net_sbuf_pending->prev = sb;
    net_sbuf_pending = sb;
    sb->listed = 1;
    net_sbuf_pending_n++;
}

static NetSbuf* net_sbuf_get(int fd) {
    NetSbuf* sb = net_sbuf_tab[fd];
    if (sb) return sb;
    sb = (NetSbuf*)calloc(1, sizeof(NetSbuf));
    if (!sb) return NULL;
    sb->data = (char*)malloc(NET_SBUF_MIN);
    if (!sb->data) { free(sb); return NULL; }
    sb->cap = NET_SBUF_MIN;
    sb->fd = fd;
    net_sbuf_tab[fd] = sb;
    return sb;
}

static void net_sbuf_grow(NetSbuf* sb) {
    if (sb->cap >= NET_SBUF_CAP) return;
    int nc = sb->cap * 2;
    if (nc > NET_SBUF_CAP) nc = NET_SBUF_CAP;
    char* nd = (char*)malloc((size_t)nc);
    if (!nd) return;   /* Keep current capacity on OOM. */
    free(sb->data);
    sb->data = nd;
    sb->cap = nc;
}

/* Flush sb to kernel; complete=0 tries once non-blocking, noraise=1 drops hard errors. */
static void net_sbuf_flush_ex(NetSbuf* sb, int complete, int noraise) {
    int fd = sb->fd;
    while (sb->len > 0) {
        ssize_t n;
        do {
            n = send(fd, sb->data + sb->off, (size_t)sb->len, MSG_NOSIGNAL | MSG_DONTWAIT);
        } while (n < 0 && errno == EINTR);
        if (n > 0) {
            sb->off += (int)n;
            sb->len -= (int)n;
            if (sb->len == 0) sb->off = 0;
            continue;
        }
        if (n == 0) break;
        if (errno != EAGAIN && errno != EWOULDBLOCK) {
            sb->len = 0;
            sb->off = 0;
            net_sbuf_unpend(sb);
            if (!noraise) net_raise("send_all", errno);
            return;
        }
        if (!complete || net_sbuf_flush_depth) return;
        if (net_fd_nonblocking_io(fd)) {
            /* Defensive: treat unexpected non-blocking switch as EAGAIN. */
            sb->len = 0;
            sb->off = 0;
            net_sbuf_unpend(sb);
            if (!noraise) net_raise("send_all", errno);
            return;
        }
        net_sbuf_flush_depth++;
        net_eagain_wait(fd, POLLOUT, "send_all");
        net_sbuf_flush_depth--;
    }
    if (sb->len > 0) return;   /* Keep pending bytes if send unexpectedly returns 0. */
    sb->off = 0;
    net_sbuf_unpend(sb);
    if (sb->grow && sb->cap < NET_SBUF_CAP) {
        net_sbuf_grow(sb);
        sb->grow = 0;
    }
}

static void net_sbuf_flush_all(int complete, int noraise) {
    for (NetSbuf* sb = net_sbuf_pending; sb;) {
        NetSbuf* nx = sb->next;
        net_sbuf_flush_ex(sb, complete, noraise);
        sb = nx;
    }
}

static void net_sbuf_flush_fd(int fd, int complete, int noraise) {
    if (fd < 0 || fd >= NET_NB_FDS) return;
    NetSbuf* sb = net_sbuf_tab[fd];
    if (sb && sb->len > 0) net_sbuf_flush_ex(sb, complete, noraise);
}

/* Return 1 if buffered, 0 if caller should send directly (pending already flushed). */
static int net_sbuf_append(int fd, PyAdamasStr* data) {
    NetSbuf* sb = net_sbuf_get(fd);
    if (!sb) return 0;
    if ((int64_t)sb->off + sb->len + data->len > sb->cap) {
        if ((int64_t)sb->len + data->len <= sb->cap) {
            /* Compact sent prefix when the new payload fits after memmove. */
            memmove(sb->data, sb->data + sb->off, (size_t)sb->len);
            sb->off = 0;
        } else {
            net_sbuf_flush_ex(sb, 1, 0);
            if (sb->len > 0 || data->len > sb->cap) return 0;
        }
    }
    memcpy(sb->data + sb->off + sb->len, data->data, (size_t)data->len);
    sb->len += (int)data->len;
    net_sbuf_pend(sb);
    if (sb->off + sb->len >= sb->cap) {   /* Flush immediately once buffer reaches capacity. */
        net_sbuf_flush_ex(sb, 1, 0);
        sb->grow = 1;
    }
    return 1;
}

static void net_sbuf_del(int fd) {
    if (fd < 0 || fd >= NET_NB_FDS) return;
    NetSbuf* sb = net_sbuf_tab[fd];
    if (!sb) return;
    net_sbuf_tab[fd] = NULL;
    net_sbuf_flush_ex(sb, 1, 0);
    net_sbuf_unpend(sb);
    free(sb->data);
    free(sb);
}

/* M>1 per-vthread private send buffer (same PYADAMAS_NET_SNDBUF flag).
   Owned exclusively by the pinned vthread (lock-free, no cross-M sharing) and
   flushed on full, fd switch, direct I/O, wait, block, and exit. */
#define NET_SVBUF_MIN (8 * 1024)
#define NET_SVBUF_CAP (256 * 1024)

typedef struct NetSv {
    char* data;
    int cap;
    int off;
    int len;
    int grow;
    int fd;    /* Bound fd, or -1 if unbound. */
    int hot;
} NetSv;

static int net_sv_on(void) {
    return net_sndbuf_env_on() && net_mt_mode();
}

static void net_sv_grow(NetSv* sv) {
    if (sv->cap >= NET_SVBUF_CAP) return;
    int nc = sv->cap * 2;
    if (nc > NET_SVBUF_CAP) nc = NET_SVBUF_CAP;
    char* nd = (char*)malloc((size_t)nc);
    if (!nd) return;   /* Keep current capacity on OOM. */
    free(sv->data);
    sv->data = nd;
    sv->cap = nc;
}

static NetSv* net_sv_get(void) {
    void** slot = pa_vt_net_sbuf_slot();
    if (!slot) return NULL;
    NetSv* sv = (NetSv*)*slot;
    if (sv) return sv;
    sv = (NetSv*)calloc(1, sizeof(NetSv));
    if (!sv) return NULL;
    sv->data = (char*)malloc(NET_SVBUF_MIN);
    if (!sv->data) { free(sv); return NULL; }
    sv->cap = NET_SVBUF_MIN;
    sv->fd = -1;
    *slot = sv;
    return sv;
}

/* Flush per-VT buffer; complete=0 tries once non-blocking, noraise=1 suppresses hard errors. */
static void net_sv_flush(NetSv* sv, int complete, int noraise) {
    int fd = sv->fd;
    while (sv->len > 0) {
        ssize_t n;
        do {
            n = send(fd, sv->data + sv->off, (size_t)sv->len, MSG_NOSIGNAL | MSG_DONTWAIT);
        } while (n < 0 && errno == EINTR);
        if (n > 0) {
            sv->off += (int)n;
            sv->len -= (int)n;
            if (sv->len == 0) sv->off = 0;
            continue;
        }
        if (n == 0) break;
        if (errno != EAGAIN && errno != EWOULDBLOCK) {
            sv->len = 0;
            sv->off = 0;
            if (!noraise) net_raise("send_all", errno);
            return;
        }
        if (!complete || net_sbuf_flush_depth) return;
        if (net_fd_nonblocking_io(fd)) {
            /* Defensive: treat unexpected non-blocking switch as EAGAIN. */
            sv->len = 0;
            sv->off = 0;
            if (!noraise) net_raise("send_all", errno);
            return;
        }
        net_sbuf_flush_depth++;
        net_eagain_wait(fd, POLLOUT, "send_all");
        net_sbuf_flush_depth--;
    }
    if (sv->len == 0) {
        sv->off = 0;
        if (sv->grow && sv->cap < NET_SVBUF_CAP) {
            net_sv_grow(sv);
            sv->grow = 0;
        }
    }
}

static int net_sv_ok(int64_t fd) {
    int fdi = (int)fd;
    if (fdi < 0 || fdi >= NET_NB_FDS) return 0;
    if (net_kind_get(fdi) != NET_KIND_STREAM) return 0;
    return !net_fd_nonblocking_io(fdi);
}

/* Return 1 if buffered, 0 if caller should send directly (pending already flushed). */
static int net_sv_append(NetSv* sv, PyAdamasStr* data) {
    if ((int64_t)sv->off + sv->len + data->len > sv->cap) {
        if ((int64_t)sv->len + data->len <= sv->cap) {
            memmove(sv->data, sv->data + sv->off, (size_t)sv->len);
            sv->off = 0;
        } else {
            net_sv_flush(sv, 1, 0);
            if (sv->len > 0 || data->len > sv->cap) return 0;
        }
    }
    memcpy(sv->data + sv->off + sv->len, data->data, (size_t)data->len);
    sv->len += (int)data->len;
    if (sv->off + sv->len >= sv->cap) {
        net_sv_flush(sv, 1, 0);
        sv->grow = 1;
    }
    return 1;
}

/* M>1 send_all coalescing: buffers only during consecutive send_all bursts on the same fd. */
static int net_sv_send_all(int fdi, PyAdamasStr* data) {
    if (!net_sv_ok(fdi)) return 0;
    NetSv* sv = net_sv_get();
    if (!sv) return 0;
    if (sv->fd != fdi) {   /* Flush previous fd before rebinding to preserve ordering. */
        if (sv->len > 0) net_sv_flush(sv, 1, 0);
        sv->fd = fdi;
        sv->hot = 0;
    }
    if (sv->hot || sv->len > 0) {
        if (net_sv_append(sv, data)) {
            sv->hot = 1;
            return 1;
        }
    }
    return 0;
}

static void net_sv_mark_hot(int fdi) {
    NetSv* sv = net_sv_get();
    if (!sv) return;
    if (sv->fd != fdi) {
        if (sv->len > 0) net_sv_flush(sv, 1, 0);
        sv->fd = fdi;
    }
    sv->hot = 1;
}

static void net_sv_flush_fd(int fdi, int complete, int noraise) {
    if (!net_sv_on() || fdi < 0 || fdi >= NET_NB_FDS) return;
    void** slot = pa_vt_net_sbuf_slot();
    if (!slot || !*slot) return;
    NetSv* sv = (NetSv*)*slot;
    if (sv->len > 0 && sv->fd == fdi) net_sv_flush(sv, complete, noraise);
}

/* End burst state and attempt non-blocking flush before other ops on this fd. */
static void net_sv_touch(int64_t fd) {
    if (!net_sv_on()) return;
    int fdi = (int)fd;
    if (fdi < 0 || fdi >= NET_NB_FDS) return;
    void** slot = pa_vt_net_sbuf_slot();
    if (!slot || !*slot) return;
    NetSv* sv = (NetSv*)*slot;
    if (sv->fd != fdi) return;
    if (sv->len > 0) net_sv_flush(sv, 0, 1);
    sv->hot = 0;
}

/* Normal VT exit: flush synchronously before freeing. */
static void net_sv_release(int noraise) {
    void** slot = pa_vt_net_sbuf_slot();
    if (!slot || !*slot) return;
    NetSv* sv = (NetSv*)*slot;
    *slot = NULL;
    if (sv->len > 0) net_sv_flush(sv, 1, noraise);
    free(sv->data);
    free(sv);
}

/* Called from vt_abandon/vt_destroy: non-blocking flush and free for dead/abandoned VT. */
void pa_net_sbuf_vt_dispose(void** slot) {
    if (!slot || !*slot) return;
    NetSv* sv = (NetSv*)*slot;
    *slot = NULL;
    if (sv->len > 0) net_sv_flush(sv, 0, 1);
    free(sv->data);
    free(sv);
}


/* Best-effort non-blocking flush before blocking (the sleeping VT may be the consumer). */
void pa_net_sbuf_on_vt_block(void) {
    /* Under M>1 flush only this VT's private buffer. */
    if (net_sv_on()) {
        void** slot = pa_vt_net_sbuf_slot();
        if (slot && *slot && !net_sbuf_flush_depth) {
            NetSv* sv = (NetSv*)*slot;
            if (sv->len > 0) net_sv_flush(sv, 0, 1);
        }
    }
    if (net_sbuf_pending_n == 0 || net_sbuf_flush_depth) return;
    net_sbuf_flush_all(0, 1);
}

/* Flush synchronously on normal VT exit so peer never misses buffered data. */
void pa_net_sbuf_on_vt_exit(void) {
    if (net_sv_on()) net_sv_release(0);
    if (net_sbuf_pending_n == 0 || net_sbuf_flush_depth) return;
    net_sbuf_flush_all(1, 0);
}

/* Unwind exit: flush synchronously but suppress errors since no handler remains. */
void pa_net_sbuf_on_vt_exit_noraise(void) {
    if (net_sv_on()) net_sv_release(1);
    if (net_sbuf_pending_n == 0 || net_sbuf_flush_depth) return;
    net_sbuf_flush_all(1, 1);
}

// Event-driven wait via scheduler poll set; frame holds only scalars across suspension.
static void net_wait_ready(int64_t fd, short events) {
    int64_t ev = (events & POLLIN) ? 1 : 2;
    (void)pa_vt_wait_fd(fd, ev, -1);
}

/* Prefer atomic SOCK_CLOEXEC, falling back to fcntl when unavailable or FASTIO=0. */
#if defined(__linux__) && defined(SOCK_CLOEXEC)
#define NET_SOCK_CLOEXEC SOCK_CLOEXEC
#else
#define NET_SOCK_CLOEXEC 0
#endif

int64_t pa_net_socket(void) {
    int fd;
    if (net_fastio())
        fd = socket(AF_INET, SOCK_STREAM | NET_SOCK_CLOEXEC, 0);
    else
        fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0 && errno == EINVAL && NET_SOCK_CLOEXEC)
        fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) net_raise("socket", errno);
    if (!NET_SOCK_CLOEXEC || !net_fastio()) net_cloexec(fd);
    net_nb_set(fd, 0);
    net_kind_set(fd, NET_KIND_STREAM);
    net_set_rcvtimeo(fd);
    return (int64_t)fd;
}

PyAdamasList* pa_net_socketpair(void) {
    int sv[2] = {-1, -1};
    int type = SOCK_STREAM | (net_fastio() ? NET_SOCK_CLOEXEC : 0);
    if (socketpair(AF_UNIX, type, 0, sv) != 0) {
        if (type != SOCK_STREAM && errno == EINVAL) {
            if (socketpair(AF_UNIX, SOCK_STREAM, 0, sv) != 0) net_raise("socketpair", errno);
        } else {
            net_raise("socketpair", errno);
        }
    }
    if (!NET_SOCK_CLOEXEC || !net_fastio()) {
        net_cloexec(sv[0]);
        net_cloexec(sv[1]);
    }
    net_nb_set(sv[0], 0);
    net_nb_set(sv[1], 0);
    net_kind_set(sv[0], NET_KIND_STREAM);
    net_kind_set(sv[1], NET_KIND_STREAM);
    net_set_rcvtimeo(sv[0]);
    net_set_rcvtimeo(sv[1]);
    return pa_tuple_new_filled(2, 0, (int64_t)sv[0], (int64_t)sv[1], 0, 0);
}

void pa_net_bind(int64_t fd, PyAdamasStr* host, int64_t port) {
    struct sockaddr_in addr;
    int rc = net_resolve4(host->data, port, 1, &addr);
    if (rc != 0) net_raise_gai("bind", rc);
    int one = 1;
    (void)setsockopt((int)fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    if (bind((int)fd, (struct sockaddr*)&addr, (socklen_t)sizeof addr) != 0)
        net_raise("bind", errno);
}

void pa_net_listen(int64_t fd, int64_t backlog) {
    if (listen((int)fd, backlog <= 0 ? 1 : (int)backlog) != 0) net_raise("listen", errno);
}

int64_t pa_net_accept(int64_t fd) {
    if (!net_fastio()) {
        if (pa_vt_active() && !net_fd_nonblocking((int)fd)) net_wait_ready(fd, POLLIN);
        int c;
        do {
            c = accept((int)fd, NULL, NULL);
        } while (c < 0 && errno == EINTR);
        if (c < 0) net_raise("accept", errno);
        net_cloexec(c);
        return (int64_t)c;
    }
    /* accept lacks a per-call DONTWAIT flag; probe readiness first and prefer accept4(SOCK_CLOEXEC). */
    if (!net_poll_wait(fd, 0, POLLIN)) {
        int e = errno;
        if (net_fd_nonblocking_io((int)fd)) net_raise("accept", e);
        net_block_until(fd, POLLIN);
    }
    for (;;) {
        int c;
#if NET_SOCK_CLOEXEC
        c = accept4((int)fd, NULL, NULL, NET_SOCK_CLOEXEC);
#else
        c = accept((int)fd, NULL, NULL);
#endif
        if (c >= 0) {
            if (!NET_SOCK_CLOEXEC) net_cloexec(c);
            net_nb_set(c, 0);
            net_kind_set(c, NET_KIND_STREAM);
            net_set_rcvtimeo(c);
            return (int64_t)c;
        }
        if (errno == EINTR) continue;
        net_raise("accept", errno);
    }
}

void pa_net_connect(int64_t fd, PyAdamasStr* host, int64_t port) {
    net_sbuf_touch(fd);
    struct sockaddr_in addr;
    int rc = net_resolve4(host->data, port, 0, &addr);
    if (rc != 0) net_raise_gai("connect", rc);
    if (pa_vt_active() && !net_fd_nonblocking((int)fd)) {
        // Non-blocking connect inside vthread, yield for POLLOUT, then verify SO_ERROR.
        int flags = fcntl((int)fd, F_GETFL, 0);
        if (flags < 0) net_raise("connect", errno);
        if (fcntl((int)fd, F_SETFL, flags | O_NONBLOCK) < 0) net_raise("connect", errno);
        int cr = connect((int)fd, (struct sockaddr*)&addr, (socklen_t)sizeof addr);
        if (cr != 0 && errno == EINPROGRESS) {
            net_wait_ready(fd, POLLOUT);
            int err = 0;
            socklen_t el = (socklen_t)sizeof err;
            if (getsockopt((int)fd, SOL_SOCKET, SO_ERROR, &err, &el) != 0) err = errno;
            (void)fcntl((int)fd, F_SETFL, flags);
            if (err != 0) net_raise("connect", err);
            return;
        }
        int saved = errno;
        (void)fcntl((int)fd, F_SETFL, flags);
        if (cr != 0) net_raise("connect", saved);
        return;
    }
    do {
        rc = connect((int)fd, (struct sockaddr*)&addr, (socklen_t)sizeof addr);
    } while (rc != 0 && errno == EINTR);
    if (rc != 0) net_raise("connect", errno);
}

int64_t pa_net_send(int64_t fd, PyAdamasStr* data) {
    net_sbuf_touch(fd);
    if (!net_fastio()) {
        if (pa_vt_active() && !net_fd_nonblocking((int)fd)) net_wait_ready(fd, POLLOUT);
        ssize_t n;
        do {
            n = send((int)fd, data->data, (size_t)data->len, MSG_NOSIGNAL);
        } while (n < 0 && errno == EINTR);
        if (n < 0) net_raise("send", errno);
        return (int64_t)n;
    }
    if (net_sv_on()) net_sv_flush_fd((int)fd, 1, 0);
    net_sbuf_flush_fd((int)fd, 1, 0);   /* Flush buffered data first to preserve send order. */
    for (;;) {
        ssize_t n;
        do {
            n = send((int)fd, data->data, (size_t)data->len, MSG_NOSIGNAL | MSG_DONTWAIT);
        } while (n < 0 && errno == EINTR);
        if (n >= 0) return (int64_t)n;
        if (errno != EAGAIN && errno != EWOULDBLOCK) net_raise("send", errno);
        net_eagain_wait(fd, POLLOUT, "send");
    }
}

int64_t pa_net_send_all(int64_t fd, PyAdamasStr* data) {
    int64_t sent = 0;
    if (!net_fastio()) {
        while (sent < data->len) {
            if (pa_vt_active() && !net_fd_nonblocking((int)fd)) net_wait_ready(fd, POLLOUT);
            ssize_t n = send((int)fd, data->data + sent, (size_t)(data->len - sent), MSG_NOSIGNAL);
            if (n < 0) {
                if (errno == EINTR) continue;
                net_raise("send_all", errno);
            }
            if (n == 0) break;
            sent += (int64_t)n;
        }
        return sent;
    }
    /* Coalesce only consecutive send_all calls (first op after non-send_all always sends directly). */
    int fdi = (int)fd;
    if (fdi >= 0 && fdi < NET_NB_FDS && data->len > 0 && net_sndbuf_env_on()) {
        if (__builtin_expect(net_mt_mode(), 0)) {
            if (net_sv_send_all(fdi, data)) return data->len;
        } else {
            NetSbuf* sb = net_sbuf_tab[fdi];
            if ((net_sbuf_hot[fdi] || (sb && sb->len > 0)) && net_sbuf_ok(fd) &&
                net_sbuf_append(fdi, data)) {
                net_sbuf_hot[fdi] = 1;
                return data->len;
            }
        }
    }
    if (net_sv_on()) net_sv_flush_fd(fdi, 1, 0);   /* Flush buffered data first to preserve send order. */
    net_sbuf_flush_fd(fdi, 1, 0);
    while (sent < data->len) {
        ssize_t n;
        do {
            n = send((int)fd, data->data + sent, (size_t)(data->len - sent),
                     MSG_NOSIGNAL | MSG_DONTWAIT);
        } while (n < 0 && errno == EINTR);
        if (n > 0) {
            sent += (int64_t)n;
            continue;
        }
        if (n == 0) break;
        if (errno != EAGAIN && errno != EWOULDBLOCK) net_raise("send_all", errno);
        net_eagain_wait(fd, POLLOUT, "send_all");
    }
    if (sent > 0) {
        if (net_sv_on()) net_sv_mark_hot(fdi);
        else net_sbuf_mark_hot(fd);
    }
    return sent;
}

/* Direct zero-copy recv syscall path (also used when RECVBUF=0). */
static PyAdamasStr* net_recv_direct(int64_t fd, int64_t n) {
    if (!net_fastio()) {
        if (pa_vt_active() && !net_fd_nonblocking((int)fd)) net_wait_ready(fd, POLLIN);
        size_t want = n > 0 ? (size_t)n : 1;
        char* buf = (char*)malloc(want);
        if (!buf) panic_c("out of memory");
        ssize_t got;
        do {
            got = recv((int)fd, buf, (size_t)(n > 0 ? n : 0), 0);
        } while (got < 0 && errno == EINTR);
        if (got < 0) {
            free(buf);
            net_raise("recv", errno);
        }
        PyAdamasStr* s = str_new_bytes(buf, (int64_t)got);
        free(buf);
        return s;
    }
    /* Release the unsealed string before yielding; suspended C frames are not GC-scanned. */
    int64_t want = n > 0 ? n : 1;
    for (;;) {
        PyAdamasStr* s = str_alloc_raw(want);
        char* buf = (char*)s->data;
        ssize_t got;
        do {
            got = recv((int)fd, buf, (size_t)(n > 0 ? n : 0), MSG_DONTWAIT);
        } while (got < 0 && errno == EINTR);
        if (got >= 0) {
            buf[got] = '\0';
            s->len = (int64_t)got;
            s->pub = (int64_t)got;   /* bytes invariant: pub == byte length. */
            return s;
        }
        int e = errno;
        pa_rc_dec(s);
        if (e != EAGAIN && e != EWOULDBLOCK) net_raise("recv", e);
        if (net_fd_nonblocking_io((int)fd)) net_raise("recv", e);
        net_block_until(fd, POLLIN);
    }
}

static int net_br_eligible(int fdi, int64_t n, int rcap) {
    if (!net_blockrecv_on() || !net_bt_get(fdi)) return 0;
    if (n <= 0 || n > rcap) return 0;
    if (!atomic_load_explicit(&net_wf_hint[fdi], memory_order_relaxed)) return 0;
    if (net_fd_nonblocking_io(fdi)) return 0;
    return pa_vt_block_recv_ok();
}
/* M>1 recv fast path (PYADAMAS_NET_RECVFAST, default on, 0 disables): skips fold
   eligibility when unlocked rb->cap already exceeds NET_RBUF_MIN (rechecked under
   lock in net_blockrecv_fold) and folds wait-first empty check into the main lock. */
static int net_recvfast_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* v = getenv("PYADAMAS_NET_RECVFAST");
        on = !(v && v[0] == '0' && v[1] == 0);
    }
    return on;
}


/* Recheck empty/!EOF/mincap under lock and perform one SO_RCVTIMEO blocking recv. */
static PyAdamasStr* net_blockrecv_fold(NetRbuf* rb, int fdi, int64_t n) {
    int avail, eof, mincap;
    NET_RB_LOCK(rb);
    avail = rb->len > rb->off;
    eof = rb->eof;
    mincap = rb->cap <= NET_RBUF_MIN;
    NET_RB_UNLOCK(rb);
    if (avail || eof || !mincap) return NULL;
    for (;;) {
        PyAdamasStr* s = str_alloc_raw(n);
        ssize_t got;
        do {
            got = recv(fdi, (char*)s->data, (size_t)n, 0);
        } while (got < 0 && errno == EINTR);
        if (got >= 0) {
            ((char*)s->data)[got] = '\0';
            s->len = (int64_t)got;
            s->pub = (int64_t)got;
            return s;
        }
        int e = errno;
        pa_rc_dec(s);
        if (e == EAGAIN || e == EWOULDBLOCK) {
            pa_vt_block_recv_timeout();
            return NULL;
        }
        if (net_fd_nonblocking_io(fdi)) net_raise("recv", e);
        net_raise("recv", e);
    }
}

PyAdamasStr* pa_net_recv(int64_t fd, int64_t n) {
    net_sbuf_touch(fd);
    /* Best-effort flush in case pending sends trigger the peer's reply. */
    if (net_sbuf_pending_n) net_sbuf_flush_all(0, 1);
    if (!net_fastio()) return net_recv_direct(fd, n);
    if (!net_recvbuf_on() || n <= 0) return net_recv_direct(fd, n);
    int fdi = (int)fd;
    if (fdi < 0 || fdi >= NET_NB_FDS || net_kind_get(fdi) != NET_KIND_STREAM)
        return net_recv_direct(fd, n);
    NetRbuf* rb = net_rbuf_get(fdi);
    const int rcap = net_rbuf_cap();
    const int fold_on = net_mt_mode();
    const int recvfast = __builtin_expect(fold_on, 0) ? net_recvfast_on() : 0;
    if (__builtin_expect(fold_on, 0) && (!recvfast || rb->cap <= NET_RBUF_MIN) &&
        net_br_eligible(fdi, n, rcap)) {
        PyAdamasStr* s = net_blockrecv_fold(rb, fdi, n);
        if (s) return s;
    }
    int wf_waited = 0;
    int wf_first = 1;
    for (;;) {
        /* Check buffer emptiness before waiting so buffered bytes never stall on an empty kernel queue. */
        if (__builtin_expect(fold_on, 0) && !(recvfast && rb->cap > NET_RBUF_MIN) &&
            !wf_waited && net_waitfirst_on() &&
            atomic_load_explicit(&net_wf_hint[fdi], memory_order_relaxed)) {
            unsigned pr = atomic_load_explicit(&net_wf_probe[fdi], memory_order_relaxed);
            if (pr < NET_WF_PROBE_EVERY) {
                int empty;
                NET_RB_LOCK(rb);
                empty = rb->len <= rb->off && !rb->eof;
                NET_RB_UNLOCK(rb);
                if (empty) {
                    atomic_store_explicit(&net_wf_probe[fdi], (unsigned char)(pr + 1),
                                          memory_order_relaxed);
                    net_pf_enter(fdi);
                    net_block_until(fd, POLLIN);
                    net_pf_leave(fdi);
                    wf_waited = 1;
                }
            } else {
                atomic_store_explicit(&net_wf_probe[fdi], 0, memory_order_relaxed);
            }
        }
        NET_RB_LOCK(rb);
        int avail = rb->len - rb->off;
        if (avail > 0) {
            int64_t k = avail < n ? avail : n;
            PyAdamasStr* s = str_alloc_raw(k);
            memcpy((char*)s->data, rb->data + rb->off, (size_t)k);
            s->len = k;
            s->pub = k;
            rb->off += (int)k;
            if (rb->off >= rb->len) { rb->off = 0; rb->len = 0; }
            NET_RB_UNLOCK(rb);
            return s;
        }
        if (rb->eof) {
            PyAdamasStr* s = str_alloc_raw(0);
            s->pub = 0;
            NET_RB_UNLOCK(rb);
            return s;
        }
        if (n > rcap) {
            /* Request exceeds buffer cap and buffer is empty: read directly into target string. */
            NET_RB_UNLOCK(rb);
            return net_recv_direct(fd, n);
        }
        /* Under RECVFAST this is the sole wait-first check; cap>NET_RBUF_MIN checks only on first loop iteration. */
        if (__builtin_expect(fold_on, 0) && !wf_waited && net_waitfirst_on() &&
            ((recvfast && rb->cap > NET_RBUF_MIN) ? wf_first : rb->cap <= NET_RBUF_MIN) &&
            atomic_load_explicit(&net_wf_hint[fdi], memory_order_relaxed)) {
            unsigned pr = atomic_load_explicit(&net_wf_probe[fdi], memory_order_relaxed);
            if (pr < NET_WF_PROBE_EVERY) {
                atomic_store_explicit(&net_wf_probe[fdi], (unsigned char)(pr + 1),
                                      memory_order_relaxed);
                NET_RB_UNLOCK(rb);
                net_pf_enter(fdi);
                net_block_until(fd, POLLIN);
                net_pf_leave(fdi);
                wf_waited = 1;
                wf_first = 0;
                continue;
            }
            atomic_store_explicit(&net_wf_probe[fdi], 0, memory_order_relaxed);
        }
        wf_first = 0;
        /* Refill up to cap (doubling on full reads). Drop lock before suspending on EAGAIN. */
        if (rb->grow && rb->cap < rcap) {
            int nc = rb->cap * 2;
            if (nc > rcap) nc = rcap;
            char* nd = (char*)malloc((size_t)nc);
            if (nd) {
                free(rb->data);
                rb->data = nd;
                rb->cap = nc;
            }
            rb->grow = 0;
        }
        ssize_t got;
        do {
            got = recv(fdi, rb->data, (size_t)rb->cap, MSG_DONTWAIT);
        } while (got < 0 && errno == EINTR);
        if (got > 0) {
            rb->len = (int)got;
            rb->off = 0;
            rb->grow = (got == rb->cap);
            NET_RB_UNLOCK(rb);
            if (fold_on && !wf_waited) {
                /* Direct read succeeded: clear wait-first hint. */
                atomic_store_explicit(&net_wf_hint[fdi], 0, memory_order_relaxed);
                atomic_store_explicit(&net_wf_probe[fdi], 0, memory_order_relaxed);
            }
            continue;
        }
        if (got == 0) {
            rb->eof = 1;
            /* Clear wait-first hint on EOF so subsequent reads do not stall waiting for data. */
            if (fold_on) {
                atomic_store_explicit(&net_wf_hint[fdi], 0, memory_order_relaxed);
                atomic_store_explicit(&net_wf_probe[fdi], 0, memory_order_relaxed);
            }
            NET_RB_UNLOCK(rb);
            continue;
        }
        int e = errno;
        NET_RB_UNLOCK(rb);
        if (e != EAGAIN && e != EWOULDBLOCK) net_raise("recv", e);
        if (net_fd_nonblocking_io(fdi)) net_raise("recv", e);
        if (fold_on) {
            /* Record empty-entry hint after EAGAIN so the next call waits first. */
            atomic_store_explicit(&net_wf_hint[fdi], 1, memory_order_relaxed);
        }
        wf_waited = 1;   /* Already yielding below; skip wait-first at loop top. */
        net_block_until(fd, POLLIN);
    }
}

int64_t pa_net_socket_dgram(void) {
    int fd;
    if (net_fastio())
        fd = socket(AF_INET, SOCK_DGRAM | NET_SOCK_CLOEXEC, 0);
    else
        fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0 && errno == EINVAL && NET_SOCK_CLOEXEC)
        fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) net_raise("socket", errno);
    if (!NET_SOCK_CLOEXEC || !net_fastio()) net_cloexec(fd);
    net_nb_set(fd, 0);
    net_kind_set(fd, NET_KIND_DGRAM);
    return (int64_t)fd;
}

int64_t pa_net_sendto(int64_t fd, PyAdamasStr* data, PyAdamasStr* host, int64_t port) {
    net_sbuf_touch(fd);
    struct sockaddr_in addr;
    int rc = net_resolve4(host->data, port, 1, &addr);
    if (rc != 0) net_raise_gai("sendto", rc);
    ssize_t n;
    do {
        n = sendto((int)fd, data->data, (size_t)data->len, MSG_NOSIGNAL,
                   (struct sockaddr*)&addr, (socklen_t)sizeof addr);
    } while (n < 0 && errno == EINTR);
    if (n < 0) net_raise("sendto", errno);
    return (int64_t)n;
}

PyAdamasStr* pa_net_gethostname(void) {
    char buf[256];
    if (gethostname(buf, sizeof buf) != 0) net_raise("gethostname", errno);
    buf[sizeof buf - 1] = 0;
    return str_new(buf, (int64_t)strlen(buf));
}

PyAdamasStr* pa_net_getpeername_host(int64_t fd) {
    struct sockaddr_in addr;
    socklen_t len = (socklen_t)sizeof addr;
    if (getpeername((int)fd, (struct sockaddr*)&addr, &len) != 0)
        net_raise("getpeername", errno);
    char buf[64];
    if (!inet_ntop(AF_INET, &addr.sin_addr, buf, sizeof buf)) buf[0] = '\0';
    return str_new(buf, (int64_t)strlen(buf));
}

PyAdamasStr* pa_net_getsockname_host(int64_t fd) {
    struct sockaddr_in addr;
    socklen_t len = (socklen_t)sizeof addr;
    if (getsockname((int)fd, (struct sockaddr*)&addr, &len) != 0)
        net_raise("getsockname", errno);
    char buf[64];
    if (!inet_ntop(AF_INET, &addr.sin_addr, buf, sizeof buf)) buf[0] = '\0';
    return str_new(buf, (int64_t)strlen(buf));
}

void pa_net_setsockopt_int(int64_t fd, int64_t level, int64_t name, int64_t value) {
    int v = (int)value;
    if (setsockopt((int)fd, (int)level, (int)name, &v, (socklen_t)sizeof v) != 0)
        net_raise("setsockopt", errno);
}

int64_t pa_net_getsockopt_int(int64_t fd, int64_t level, int64_t name) {
    int v = 0;
    socklen_t len = (socklen_t)sizeof v;
    if (getsockopt((int)fd, (int)level, (int)name, &v, &len) != 0)
        net_raise("getsockopt", errno);
    return (int64_t)v;
}

/* Synchronous IPv4 getaddrinfo resolution. */
PyAdamasStr* pa_net_resolve(PyAdamasStr* host) {
    struct addrinfo hints;
    struct addrinfo* res = NULL;
    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    int rc = getaddrinfo(host->data, NULL, &hints, &res);
    if (rc != 0) net_raise_gai("resolve", rc);
    char buf[64];
    const struct sockaddr_in* sin = (const struct sockaddr_in*)res->ai_addr;
    if (!inet_ntop(AF_INET, &sin->sin_addr, buf, sizeof buf)) buf[0] = '\0';
    freeaddrinfo(res);
    return str_new(buf, (int64_t)strlen(buf));
}

PyAdamasList* pa_net_recvfrom(int64_t fd, int64_t n) {
    net_sbuf_touch(fd);
    if (net_sbuf_pending_n) net_sbuf_flush_all(0, 1);
    if (!net_fastio()) {
        if (pa_vt_active() && !net_fd_nonblocking((int)fd)) net_wait_ready(fd, POLLIN);
        size_t want = n > 0 ? (size_t)n : 1;
        char* buf = (char*)malloc(want + 1);
        if (!buf) panic_c("out of memory");
        struct sockaddr_in from;
        socklen_t fl = (socklen_t)sizeof from;
        ssize_t got;
        do {
            got = recvfrom((int)fd, buf, want, 0, (struct sockaddr*)&from, &fl);
        } while (got < 0 && errno == EINTR);
        if (got < 0) {
            free(buf);
            net_raise("recvfrom", errno);
        }
        char hostbuf[64];
        if (!inet_ntop(AF_INET, &from.sin_addr, hostbuf, sizeof hostbuf)) hostbuf[0] = '\0';
        int port = (int)ntohs(from.sin_port);
        PyAdamasStr* s = str_new_bytes(buf, (int64_t)got);
        free(buf);
        PyAdamasStr* h = str_new(hostbuf, (int64_t)strlen(hostbuf));
        PyAdamasList* out = pa_tuple_new_filled(3, 2, (int64_t)(uintptr_t)s,
                                               (int64_t)(uintptr_t)h, (int64_t)port, 0);
        return out;
    }
    int64_t want = n > 0 ? n : 1;
    PyAdamasStr* s = NULL;
    char* buf = NULL;
    struct sockaddr_in from;
    socklen_t fl;
    ssize_t got = -1;
    /* M>1 wait-first for datagrams, re-probed directly every NET_WF_PROBE_EVERY calls. */
    int fdi = (int)fd;
    const int fold_on = net_mt_mode() && fdi >= 0 && fdi < NET_NB_FDS;
    int wf_waited = 0;
    for (;;) {
        if (__builtin_expect(fold_on, 0) && !wf_waited && net_waitfirst_on() &&
            atomic_load_explicit(&net_wf_hint[fdi], memory_order_relaxed)) {
            unsigned pr = atomic_load_explicit(&net_wf_probe[fdi], memory_order_relaxed);
            if (pr < NET_WF_PROBE_EVERY) {
                atomic_store_explicit(&net_wf_probe[fdi], (unsigned char)(pr + 1),
                                      memory_order_relaxed);
                net_block_until(fd, POLLIN);
                wf_waited = 1;
            } else {
                atomic_store_explicit(&net_wf_probe[fdi], 0, memory_order_relaxed);
            }
        }
        /* Do not keep heap objects on this C frame across suspension. */
        if (!s) {
            s = str_alloc_raw(want);
            buf = (char*)s->data;
        }
        fl = (socklen_t)sizeof from;
        do {
            got = recvfrom((int)fd, buf, (size_t)want, MSG_DONTWAIT,
                           (struct sockaddr*)&from, &fl);
        } while (got < 0 && errno == EINTR);
        if (got >= 0) break;
        int e = errno;
        if (e != EAGAIN && e != EWOULDBLOCK) {
            pa_rc_dec(s);
            net_raise("recvfrom", e);
        }
        if (net_fd_nonblocking_io((int)fd)) {
            pa_rc_dec(s);
            net_raise("recvfrom", e);
        }
        pa_rc_dec(s);
        s = NULL;
        buf = NULL;
        if (fold_on) {
            atomic_store_explicit(&net_wf_hint[fdi], 1, memory_order_relaxed);
        }
        wf_waited = 1;   /* Already yielding below; skip wait-first at loop top. */
        net_block_until(fd, POLLIN);
    }
    buf[got] = '\0';
    s->len = (int64_t)got;
    s->pub = (int64_t)got;
    if (fold_on && !wf_waited) {
        /* Clear hint when direct recvfrom succeeds. */
        atomic_store_explicit(&net_wf_hint[fdi], 0, memory_order_relaxed);
        atomic_store_explicit(&net_wf_probe[fdi], 0, memory_order_relaxed);
    }
    char hostbuf[64];
    if (!inet_ntop(AF_INET, &from.sin_addr, hostbuf, sizeof hostbuf)) hostbuf[0] = '\0';
    int port = (int)ntohs(from.sin_port);
    PyAdamasStr* h = str_new(hostbuf, (int64_t)strlen(hostbuf));
    PyAdamasList* out = pa_tuple_new_filled(3, 2, (int64_t)(uintptr_t)s,
                                           (int64_t)(uintptr_t)h, (int64_t)port, 0);
    return out;
}

void pa_net_close(int64_t fd) {
    net_sbuf_touch(fd);
    if (net_sv_on()) net_sv_flush_fd((int)fd, 1, 0);   /* Flush buffered sends before closing. */
    net_kind_set((int)fd, NET_KIND_UNKNOWN);
    net_bt_del((int)fd);
    net_rbuf_del((int)fd);
    net_nb_del((int)fd);
    net_sbuf_del((int)fd);
    if (close((int)fd) != 0 && errno != EBADF) net_raise("close", errno);
}

void pa_net_shutdown(int64_t fd, int64_t how) {
    net_sbuf_touch(fd);
    int h;
    switch (how) {
        case 0: h = SHUT_RD; break;
        case 1: h = SHUT_WR; break;
        case 2: h = SHUT_RDWR; break;
        default: pa_raise_c("ValueError", "shutdown: how must be 0/1/2");
    }
    /* Keep buffered bytes on SHUT_RD: Linux shutdown(SHUT_RD) does not discard already queued data. */
    net_sbuf_flush_fd((int)fd, 1, 0);   /* Flush buffered sends before shutdown so FIN follows data. */
    if (net_sv_on()) net_sv_flush_fd((int)fd, 1, 0);
    if (shutdown((int)fd, h) != 0) net_raise("shutdown", errno);
}

void pa_net_set_nonblocking(int64_t fd, int64_t on) {
    net_sbuf_touch(fd);
    /* Flush buffered sends before switching mode so acknowledged data reaches the kernel. */
    if (net_sv_on()) net_sv_flush_fd((int)fd, 1, 0);
    net_sbuf_flush_fd((int)fd, 1, 0);
    int flags = fcntl((int)fd, F_GETFL, 0);
    if (flags < 0) net_raise("set_nonblocking", errno);
    if (on) flags |= O_NONBLOCK;
    else flags &= ~O_NONBLOCK;
    if (fcntl((int)fd, F_SETFL, flags) < 0) net_raise("set_nonblocking", errno);
    net_nb_set((int)fd, on != 0);
}

int64_t pa_net_getsockname_port(int64_t fd) {
    struct sockaddr_storage ss;
    socklen_t sl = (socklen_t)sizeof ss;
    if (getsockname((int)fd, (struct sockaddr*)&ss, &sl) != 0) net_raise("getsockname", errno);
    if (ss.ss_family == AF_INET)
        return (int64_t)ntohs(((struct sockaddr_in*)&ss)->sin_port);
    if (ss.ss_family == AF_INET6)
        return (int64_t)ntohs(((struct sockaddr_in6*)&ss)->sin6_port);
    return -1;
}

static int64_t net_wait_events(int64_t fd, int64_t timeout_ms, short events) {
    net_sbuf_touch(fd);
    if (net_sbuf_pending_n) net_sbuf_flush_all(0, 1);
    /* Immediate POLLIN readiness if buffer holds unread bytes or EOF. */
    if ((events & POLLIN) && net_rbuf_readable(fd)) return 1;
    if (!pa_vt_active()) return net_poll_wait(fd, timeout_ms, events);
    if (timeout_ms < 0) {
        int64_t ev = (events & POLLIN) ? 1 : 2;
        return pa_vt_wait_fd(fd, ev, -1) != 0 ? 1 : 0;
    }
    int64_t deadline = net_now_ms() + timeout_ms;
    for (;;) {
        if (net_poll_wait(fd, 0, events)) return 1;
        if (net_now_ms() >= deadline) return 0;
        pa_vt_sleep(1);
    }
}

int64_t pa_net_wait_readable(int64_t fd, int64_t timeout_ms) {
    return net_wait_events(fd, timeout_ms, POLLIN);
}

int64_t pa_net_wait_writable(int64_t fd, int64_t timeout_ms) {
    return net_wait_events(fd, timeout_ms, POLLOUT);
}

#endif /* _WIN32 */
