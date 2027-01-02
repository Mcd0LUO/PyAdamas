// Winsock backend for the native socket API.
#if defined(_WIN32)
#include "rt_internal.h"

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

/* Tracks socket non-blocking mode (Winsock cannot query FIONBIO and lacks MSG_DONTWAIT).
 * mode: 0=empty, 1=NB_AUTO (owned by runtime while pa_vt_active()), 2=NB_USER (explicit). */
typedef struct {
    SOCKET sock;
    uint8_t mode;
} NetWinNbEntry;

static SRWLOCK net_win_nb_lock = SRWLOCK_INIT;
static NetWinNbEntry* net_win_nb_tab = NULL;
static size_t net_win_nb_len = 0;
static size_t net_win_nb_cap = 0;
static int net_win_fastio_cached = -1;

static int net_win_fastio(void) {
    if (net_win_fastio_cached < 0) {
        const char* v = getenv("PYADAMAS_NET_WIN_FASTIO");
        net_win_fastio_cached = (v && v[0] == '0' && v[1] == '\0') ? 0 : 1;
    }
    return net_win_fastio_cached;
}

static size_t net_win_nb_hash(SOCKET s, size_t mask) {
    size_t h = (size_t)(uintptr_t)s;
    h ^= h >> 16;
    h *= 0x9e3779b97f4a7c15ULL;
    return (h >> 12) & mask;
}

static uint8_t net_win_nb_get_locked(SOCKET s) {
    if (net_win_nb_cap == 0) return 0;
    size_t mask = net_win_nb_cap - 1;
    size_t i = net_win_nb_hash(s, mask);
    while (net_win_nb_tab[i].mode != 0) {
        if (net_win_nb_tab[i].sock == s) return net_win_nb_tab[i].mode;
        i = (i + 1) & mask;
    }
    return 0;
}

static uint8_t net_win_nb_get(SOCKET s) {
    AcquireSRWLockShared(&net_win_nb_lock);
    uint8_t mode = net_win_nb_get_locked(s);
    ReleaseSRWLockShared(&net_win_nb_lock);
    return mode;
}

static void net_win_nb_grow_locked(void) {
    size_t ncap = net_win_nb_cap ? net_win_nb_cap * 2 : 64;
    NetWinNbEntry* ntab = (NetWinNbEntry*)calloc(ncap, sizeof(NetWinNbEntry));
    if (!ntab) return;
    size_t nmask = ncap - 1;
    for (size_t i = 0; i < net_win_nb_cap; ++i) {
        if (net_win_nb_tab[i].mode == 0) continue;
        size_t j = net_win_nb_hash(net_win_nb_tab[i].sock, nmask);
        while (ntab[j].mode != 0) j = (j + 1) & nmask;
        ntab[j] = net_win_nb_tab[i];
    }
    free(net_win_nb_tab);
    net_win_nb_tab = ntab;
    net_win_nb_cap = ncap;
}

static void net_win_nb_put_locked(SOCKET s, uint8_t mode) {
    if ((net_win_nb_len + 1) * 2 > net_win_nb_cap) {
        net_win_nb_grow_locked();
        if ((net_win_nb_len + 1) * 2 > net_win_nb_cap) return;
    }
    size_t mask = net_win_nb_cap - 1;
    size_t i = net_win_nb_hash(s, mask);
    while (net_win_nb_tab[i].mode != 0) {
        if (net_win_nb_tab[i].sock == s) {
            net_win_nb_tab[i].mode = mode;
            return;
        }
        i = (i + 1) & mask;
    }
    net_win_nb_tab[i].sock = s;
    net_win_nb_tab[i].mode = mode;
    net_win_nb_len++;
}

static void net_win_nb_del_locked(SOCKET s) {
    if (net_win_nb_cap == 0) return;
    size_t mask = net_win_nb_cap - 1;
    size_t i = net_win_nb_hash(s, mask);
    while (net_win_nb_tab[i].mode != 0) {
        if (net_win_nb_tab[i].sock == s) {
            size_t j = i;
            for (;;) {
                j = (j + 1) & mask;
                if (net_win_nb_tab[j].mode == 0) {
                    net_win_nb_tab[i].mode = 0;
                    break;
                }
                size_t k = net_win_nb_hash(net_win_nb_tab[j].sock, mask);
                if ((i <= j) ? (k <= i || k > j) : (k <= i && k > j)) {
                    net_win_nb_tab[i] = net_win_nb_tab[j];
                    i = j;
                }
            }
            net_win_nb_len--;
            return;
        }
        i = (i + 1) & mask;
    }
}

static void net_win_nb_set(SOCKET s, int on) {
    AcquireSRWLockExclusive(&net_win_nb_lock);
    if (on) {
        net_win_nb_put_locked(s, 2);
    } else {
        net_win_nb_del_locked(s);
    }
    ReleaseSRWLockExclusive(&net_win_nb_lock);
}

static int net_win_enter_nb(SOCKET s) {
    if (!net_win_fastio()) {
        if (!pa_vt_active() || net_win_nb_get(s) == 2) return 0;
        u_long one = 1u;
        if (ioctlsocket(s, FIONBIO, &one) != 0) return 0;
        return 1;
    }
    uint8_t mode = net_win_nb_get(s);
    if (!pa_vt_active()) {
        if (mode == 1) {
            u_long zero = 0u;
            AcquireSRWLockExclusive(&net_win_nb_lock);
            if (net_win_nb_get_locked(s) == 1) {
                net_win_nb_del_locked(s);
                (void)ioctlsocket(s, FIONBIO, &zero);
            }
            ReleaseSRWLockExclusive(&net_win_nb_lock);
        }
        return 0;
    }
    if (mode == 1) return 1;
    if (mode == 2) return 0;
    u_long one = 1u;
    if (ioctlsocket(s, FIONBIO, &one) != 0) return 0;
    int owned = 1;
    AcquireSRWLockExclusive(&net_win_nb_lock);
    uint8_t cur = net_win_nb_get_locked(s);
    if (cur == 2) {
        owned = 0;
    } else {
        net_win_nb_put_locked(s, 1);
    }
    ReleaseSRWLockExclusive(&net_win_nb_lock);
    return owned;
}

static void net_win_reassert_nb(SOCKET s, int entered) {
    if (!entered || net_win_fastio()) return;
    u_long one = 1u;
    (void)ioctlsocket(s, FIONBIO, &one);
}

static void net_win_leave_nb(SOCKET s, int entered) {
    if (!entered || net_win_fastio()) return;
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
    {
        struct sockaddr_in local_a;
        int llen = (int)sizeof local_a;
        memset(&local_a, 0, sizeof local_a);
        if (getsockname(a, (struct sockaddr*)&local_a, &llen) != 0) {
            err = WSAGetLastError();
            goto fail;
        }
        for (;;) {
            struct sockaddr_in peer;
            int plen = (int)sizeof peer;
            memset(&peer, 0, sizeof peer);
            b = accept(ls, (struct sockaddr*)&peer, &plen);
            if (b == INVALID_SOCKET) { err = WSAGetLastError(); goto fail; }
            if (peer.sin_family == AF_INET &&
                peer.sin_addr.s_addr == local_a.sin_addr.s_addr &&
                peer.sin_port == local_a.sin_port) break;
            closesocket(b);
            b = INVALID_SOCKET;
        }
    }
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

static int64_t net_vt_poll_slice(int64_t fd, int64_t timeout_ms, short events) {
    if (timeout_ms > 2147483647) timeout_ms = 2147483647;
    ULONGLONG deadline = GetTickCount64() + (ULONGLONG)timeout_ms;
    for (;;) {
        if (net_poll_wait(fd, 0, events)) return 1;
        if (timeout_ms == 0 || GetTickCount64() >= deadline) return 0;
        pa_vt_sleep(1);
    }
}

int64_t pa_net_wait_readable(int64_t fd, int64_t timeout_ms) {
    net_win_ready();
    if (pa_vt_active()) {
        if (timeout_ms < 0) return pa_vt_wait_fd(fd, 1, -1) ? 1 : 0;
        return net_vt_poll_slice(fd, timeout_ms, POLLIN);
    }
    return net_poll_wait(fd, timeout_ms, POLLIN);
}

int64_t pa_net_wait_writable(int64_t fd, int64_t timeout_ms) {
    net_win_ready();
    if (pa_vt_active()) {
        if (timeout_ms < 0) return pa_vt_wait_fd(fd, 2, -1) ? 1 : 0;
        return net_vt_poll_slice(fd, timeout_ms, POLLOUT);
    }
    return net_poll_wait(fd, timeout_ms, POLLOUT);
}

/* Win64 stubs: send coalescing and spin prefill are POSIX-only. */
void pa_net_sbuf_on_vt_block(void) {}
void pa_net_sbuf_on_vt_exit(void) {}
void pa_net_sbuf_on_vt_exit_noraise(void) {}
void pa_net_sbuf_vt_dispose(void** slot) { (void)slot; }
int pa_net_spin_prefillable(int64_t fd, int64_t token) { (void)fd; (void)token; return 0; }
int pa_net_spin_prefill(int64_t fd, int64_t token) { (void)fd; (void)token; return 0; }

#endif /* _WIN32 */
