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
#define NET_WIN_RBUF_MIN (8 * 1024)
#define NET_WIN_RBUF_CAP (64 * 1024)
#define NET_WIN_SBUF_MIN (8 * 1024)
#define NET_WIN_SBUF_CAP (64 * 1024)

typedef struct {
    SRWLOCK lock;
    _Atomic int refs;
    int dead;
    char* data;
    int cap;
    int len;
    int off;
    int eof;
    int grow;
} NetWinRbuf;

/* M=1 per-fd send coalescing buffer (mirrors POSIX NetSbuf in rt_net.c). */
typedef struct NetWinSbuf {
    char* data;
    int cap;
    int off;
    int len;
    int grow;
    SOCKET sock;
    int listed;
    int refs;
    int dead;
    struct NetWinSbuf* prev;
    struct NetWinSbuf* next;
} NetWinSbuf;

typedef struct {
    SOCKET sock;
    uint8_t used;
    uint8_t sb_hot;
    NetWinRbuf* rb;
    NetWinSbuf* sb;
} NetWinRbEntry;

static SRWLOCK net_win_rb_lock = SRWLOCK_INIT;
static NetWinRbEntry* net_win_rb_tab = NULL;
static size_t net_win_rb_len = 0;
static size_t net_win_rb_cap = 0;
static int net_win_recvbuf_cached = -1;
static int net_win_sndbuf_cached = -1;
static NetWinSbuf* net_win_sbuf_pending = NULL;
static int net_win_sbuf_pending_n = 0;
static int net_win_sbuf_flush_depth = 0;

static int net_win_recvbuf_on(void) {
    if (net_win_recvbuf_cached < 0) {
        const char* v = getenv("PYADAMAS_NET_WIN_RECVBUF");
        net_win_recvbuf_cached = (v && v[0] == '0' && v[1] == '\0') ? 0 : 1;
    }
    return net_win_recvbuf_cached;
}

static int net_win_sndbuf_env_on(void) {
    if (net_win_sndbuf_cached < 0) {
        const char* v = getenv("PYADAMAS_NET_SNDBUF");
        net_win_sndbuf_cached = !(v && v[0] == '0' && v[1] == '\0');
    }
    return net_win_sndbuf_cached;
}

static int net_win_sndbuf_on(void) {
    return net_win_sndbuf_env_on() && !pa_mt_concurrent_flag &&
           pa_vt_active() && net_win_fastio();
}

static void net_win_sbuf_unpend(NetWinSbuf* sb) {
    if (!sb->listed) return;
    if (sb->prev) sb->prev->next = sb->next;
    else net_win_sbuf_pending = sb->next;
    if (sb->next) sb->next->prev = sb->prev;
    sb->prev = sb->next = NULL;
    sb->listed = 0;
    net_win_sbuf_pending_n--;
}

static void net_win_sbuf_pend(NetWinSbuf* sb) {
    if (sb->listed) return;
    sb->prev = NULL;
    sb->next = net_win_sbuf_pending;
    if (net_win_sbuf_pending) net_win_sbuf_pending->prev = sb;
    net_win_sbuf_pending = sb;
    sb->listed = 1;
    net_win_sbuf_pending_n++;
}

static void net_win_sbuf_ref(NetWinSbuf* sb) { if (sb) sb->refs++; }
static void net_win_sbuf_unref(NetWinSbuf* sb) {
    if (!sb) return;
    if (--sb->refs == 0) {
        free(sb->data);
        free(sb);
    }
}

static void net_win_sbuf_grow(NetWinSbuf* sb) {
    if (sb->cap >= NET_WIN_SBUF_CAP) return;
    int nc = sb->cap * 2;
    if (nc > NET_WIN_SBUF_CAP) nc = NET_WIN_SBUF_CAP;
    char* nd = (char*)malloc((size_t)nc);
    if (!nd) return;
    free(sb->data);
    sb->data = nd;
    sb->cap = nc;
}

static int net_win_sbuf_flush_ex(NetWinSbuf* sb, int complete, int noraise) {
    SOCKET s = sb->sock;
    int entered = net_win_enter_nb(s);
    while (sb->len > 0) {
        int n;
        do {
            n = send(s, sb->data + sb->off, sb->len, 0);
        } while (n < 0 && WSAGetLastError() == WSAEINTR);
        if (n > 0) {
            sb->off += n;
            sb->len -= n;
            if (sb->len == 0) sb->off = 0;
            continue;
        }
        if (n == 0) break;
        int e = WSAGetLastError();
        if (e != WSAEWOULDBLOCK) {
            sb->len = 0;
            sb->off = 0;
            net_win_sbuf_unpend(sb);
            net_win_leave_nb(s, entered);
            return noraise ? 0 : e;
        }
        if (!complete || net_win_sbuf_flush_depth) {
            net_win_leave_nb(s, entered);
            return 0;
        }
        if (!entered) {
            sb->len = 0;
            sb->off = 0;
            net_win_sbuf_unpend(sb);
            return noraise ? 0 : e;
        }
        net_win_sbuf_flush_depth++;
        pa_vt_wait_fd_nowait((int64_t)(uintptr_t)s, 2);
        net_win_reassert_nb(s, entered);
        net_win_sbuf_flush_depth--;
    }
    net_win_leave_nb(s, entered);
    if (sb->len > 0) return 0;
    sb->off = 0;
    net_win_sbuf_unpend(sb);
    if (sb->grow && sb->cap < NET_WIN_SBUF_CAP) {
        net_win_sbuf_grow(sb);
        sb->grow = 0;
    }
    return 0;
}

static void net_win_sbuf_flush_all(int complete, int noraise) {
    if (pa_mt_concurrent_flag || net_win_sbuf_pending_n == 0) return;
    NetWinSbuf* sb = net_win_sbuf_pending;
    net_win_sbuf_ref(sb);
    while (sb) {
        NetWinSbuf* nx = sb->next;
        net_win_sbuf_ref(nx);
        int err = net_win_sbuf_flush_ex(sb, complete, noraise);
        net_win_sbuf_unref(sb);
        if (err != 0 && !noraise) {
            net_win_sbuf_unref(nx);
            net_raise("send_all", err);
        }
        sb = nx;
    }
}

static void net_win_sbuf_touch(SOCKET s) {
    if (pa_mt_concurrent_flag || !net_win_rb_cap) return;
    size_t mask = net_win_rb_cap - 1;
    size_t i = net_win_nb_hash(s, mask);
    while (net_win_rb_tab[i].used) {
        if (net_win_rb_tab[i].sock == s) {
            net_win_rb_tab[i].sb_hot = 0;
            return;
        }
        i = (i + 1) & mask;
    }
}

static void net_win_sbuf_mark_hot(SOCKET s) {
    if (pa_mt_concurrent_flag || !net_win_rb_cap) return;
    size_t mask = net_win_rb_cap - 1;
    size_t i = net_win_nb_hash(s, mask);
    while (net_win_rb_tab[i].used) {
        if (net_win_rb_tab[i].sock == s) {
            net_win_rb_tab[i].sb_hot = 1;
            return;
        }
        i = (i + 1) & mask;
    }
}

static void net_win_sbuf_flush_sock(SOCKET s, int complete, int noraise) {
    if (pa_mt_concurrent_flag || net_win_sbuf_pending_n == 0 || !net_win_rb_cap) return;
    size_t mask = net_win_rb_cap - 1;
    size_t i = net_win_nb_hash(s, mask);
    while (net_win_rb_tab[i].used) {
        if (net_win_rb_tab[i].sock == s) {
            NetWinSbuf* sb = net_win_rb_tab[i].sb;
            if (sb && sb->len > 0) {
                net_win_sbuf_ref(sb);
                int err = net_win_sbuf_flush_ex(sb, complete, noraise);
                net_win_sbuf_unref(sb);
                if (err != 0 && !noraise) net_raise("send_all", err);
            }
            return;
        }
        i = (i + 1) & mask;
    }
}

static int net_win_sbuf_try_append(SOCKET s, PyAdamasStr* data) {
    if (!net_win_rb_cap || data->len <= 0 || data->len > NET_WIN_SBUF_CAP) return 0;
    if (net_win_nb_get(s) == 2) return 0;
    size_t mask = net_win_rb_cap - 1;
    size_t i = net_win_nb_hash(s, mask);
    while (net_win_rb_tab[i].used) {
        if (net_win_rb_tab[i].sock == s) {
            NetWinSbuf* sb = net_win_rb_tab[i].sb;
            if (!net_win_rb_tab[i].sb_hot && !(sb && sb->len > 0)) return 0;
            if (!sb) {
                char* buf = (char*)malloc((size_t)NET_WIN_SBUF_MIN);
                sb = (NetWinSbuf*)calloc(1, sizeof(NetWinSbuf));
                if (!buf || !sb) { free(buf); free(sb); return 0; }
                sb->data = buf;
                sb->cap = NET_WIN_SBUF_MIN;
                sb->sock = s;
                sb->refs = 1;
                net_win_rb_tab[i].sb = sb;
            }
            if (sb->dead) return 0;
            net_win_sbuf_ref(sb);
            if ((int64_t)sb->off + sb->len + data->len > sb->cap) {
                if ((int64_t)sb->len + data->len <= sb->cap) {
                    memmove(sb->data, sb->data + sb->off, (size_t)sb->len);
                    sb->off = 0;
                } else {
                    int err = net_win_sbuf_flush_ex(sb, 1, 0);
                    if (err != 0) {
                        net_win_sbuf_unref(sb);
                        net_raise("send_all", err);
                    }
                    if (sb->dead || sb->len > 0 || data->len > sb->cap) {
                        net_win_sbuf_unref(sb);
                        return 0;
                    }
                }
            }
            memcpy(sb->data + sb->off + sb->len, data->data, (size_t)data->len);
            sb->len += (int)data->len;
            net_win_sbuf_pend(sb);
            if (sb->off + sb->len >= sb->cap) {
                int err = net_win_sbuf_flush_ex(sb, 1, 0);
                if (err != 0) {
                    net_win_sbuf_unref(sb);
                    net_raise("send_all", err);
                }
                if (!sb->dead) sb->grow = 1;
            }
            int buffered = sb->dead == 0 ? 1 : 0;
            net_win_sbuf_unref(sb);
            if (buffered) net_win_sbuf_mark_hot(s);
            return buffered;
        }
        i = (i + 1) & mask;
    }
    return 0;
}

static void net_win_rb_release(NetWinRbuf* rb) {
    if (!rb) return;
    if (__atomic_sub_fetch(&rb->refs, 1, __ATOMIC_ACQ_REL) == 0) {
        free(rb->data);
        free(rb);
    }
}

static void net_win_rb_grow_locked(void) {
    size_t ncap = net_win_rb_cap ? net_win_rb_cap * 2 : 64;
    NetWinRbEntry* ntab = (NetWinRbEntry*)calloc(ncap, sizeof(NetWinRbEntry));
    if (!ntab) return;
    size_t nmask = ncap - 1;
    for (size_t i = 0; i < net_win_rb_cap; ++i) {
        if (!net_win_rb_tab[i].used) continue;
        size_t j = net_win_nb_hash(net_win_rb_tab[i].sock, nmask);
        while (ntab[j].used) j = (j + 1) & nmask;
        ntab[j] = net_win_rb_tab[i];
    }
    free(net_win_rb_tab);
    net_win_rb_tab = ntab;
    net_win_rb_cap = ncap;
}

static void net_win_rb_register(SOCKET s) {
    AcquireSRWLockExclusive(&net_win_rb_lock);
    if ((net_win_rb_len + 1) * 2 > net_win_rb_cap) {
        net_win_rb_grow_locked();
        if ((net_win_rb_len + 1) * 2 > net_win_rb_cap) {
            ReleaseSRWLockExclusive(&net_win_rb_lock);
            return;
        }
    }
    size_t mask = net_win_rb_cap - 1;
    size_t i = net_win_nb_hash(s, mask);
    while (net_win_rb_tab[i].used) {
        if (net_win_rb_tab[i].sock == s) {
            NetWinRbuf* old = net_win_rb_tab[i].rb;
            NetWinSbuf* old_sb = net_win_rb_tab[i].sb;
            net_win_rb_tab[i].rb = NULL;
            net_win_rb_tab[i].sb = NULL;
            net_win_rb_tab[i].sb_hot = 0;
            ReleaseSRWLockExclusive(&net_win_rb_lock);
            if (old) {
                AcquireSRWLockExclusive(&old->lock);
                old->dead = 1;
                ReleaseSRWLockExclusive(&old->lock);
                net_win_rb_release(old);
            }
            if (old_sb) {
                old_sb->dead = 1;
                net_win_sbuf_unpend(old_sb);
                net_win_sbuf_unref(old_sb);
            }
            return;
        }
        i = (i + 1) & mask;
    }
    net_win_rb_tab[i].sock = s;
    net_win_rb_tab[i].used = 1;
    net_win_rb_tab[i].sb_hot = 0;
    net_win_rb_tab[i].rb = NULL;
    net_win_rb_tab[i].sb = NULL;
    net_win_rb_len++;
    ReleaseSRWLockExclusive(&net_win_rb_lock);
}

static NetWinRbuf* net_win_rb_acquire(SOCKET s) {
    AcquireSRWLockExclusive(&net_win_rb_lock);
    if (net_win_rb_cap == 0) {
        ReleaseSRWLockExclusive(&net_win_rb_lock);
        return NULL;
    }
    size_t mask = net_win_rb_cap - 1;
    size_t i = net_win_nb_hash(s, mask);
    while (net_win_rb_tab[i].used) {
        if (net_win_rb_tab[i].sock == s) {
            NetWinRbuf* rb = net_win_rb_tab[i].rb;
            if (!rb) {
                char* buf = (char*)malloc((size_t)NET_WIN_RBUF_MIN);
                rb = (NetWinRbuf*)calloc(1, sizeof(NetWinRbuf));
                if (!buf || !rb) {
                    free(buf);
                    free(rb);
                    ReleaseSRWLockExclusive(&net_win_rb_lock);
                    return NULL;
                }
                InitializeSRWLock(&rb->lock);
                __atomic_store_n(&rb->refs, 2, __ATOMIC_RELAXED);
                rb->data = buf;
                rb->cap = NET_WIN_RBUF_MIN;
                net_win_rb_tab[i].rb = rb;
            } else {
                __atomic_add_fetch(&rb->refs, 1, __ATOMIC_RELAXED);
            }
            ReleaseSRWLockExclusive(&net_win_rb_lock);
            return rb;
        }
        i = (i + 1) & mask;
    }
    ReleaseSRWLockExclusive(&net_win_rb_lock);
    return NULL;
}

static int net_win_rb_readable(int64_t fd) {
    if (!net_win_recvbuf_on()) return 0;
    SOCKET s = net_sock(fd);
    AcquireSRWLockShared(&net_win_rb_lock);
    if (net_win_rb_cap == 0) {
        ReleaseSRWLockShared(&net_win_rb_lock);
        return 0;
    }
    size_t mask = net_win_rb_cap - 1;
    size_t i = net_win_nb_hash(s, mask);
    NetWinRbuf* rb = NULL;
    while (net_win_rb_tab[i].used) {
        if (net_win_rb_tab[i].sock == s) {
            rb = net_win_rb_tab[i].rb;
            if (rb) __atomic_add_fetch(&rb->refs, 1, __ATOMIC_RELAXED);
            break;
        }
        i = (i + 1) & mask;
    }
    ReleaseSRWLockShared(&net_win_rb_lock);
    if (!rb) return 0;
    AcquireSRWLockExclusive(&rb->lock);
    int rdy = (!rb->dead && (rb->len > rb->off || rb->eof));
    ReleaseSRWLockExclusive(&rb->lock);
    net_win_rb_release(rb);
    return rdy;
}

static void net_win_rb_drop(SOCKET s) {
    NetWinRbuf* rb = NULL;
    NetWinSbuf* sb = NULL;
    AcquireSRWLockExclusive(&net_win_rb_lock);
    if (net_win_rb_cap > 0) {
        size_t mask = net_win_rb_cap - 1;
        size_t i = net_win_nb_hash(s, mask);
        while (net_win_rb_tab[i].used) {
            if (net_win_rb_tab[i].sock == s) {
                rb = net_win_rb_tab[i].rb;
                sb = net_win_rb_tab[i].sb;
                size_t j = i;
                for (;;) {
                    j = (j + 1) & mask;
                    if (!net_win_rb_tab[j].used) {
                        net_win_rb_tab[i].used = 0;
                        net_win_rb_tab[i].sb_hot = 0;
                        net_win_rb_tab[i].rb = NULL;
                        net_win_rb_tab[i].sb = NULL;
                        break;
                    }
                    size_t k = net_win_nb_hash(net_win_rb_tab[j].sock, mask);
                    if ((i <= j) ? (k <= i || k > j) : (k <= i && k > j)) {
                        net_win_rb_tab[i] = net_win_rb_tab[j];
                        i = j;
                    }
                }
                net_win_rb_len--;
                break;
            }
            i = (i + 1) & mask;
        }
    }
    ReleaseSRWLockExclusive(&net_win_rb_lock);
    if (sb) {
        sb->dead = 1;
        net_win_sbuf_unpend(sb);
        net_win_sbuf_flush_ex(sb, 1, 1);
        net_win_sbuf_unref(sb);
    }
    if (rb) {
        AcquireSRWLockExclusive(&rb->lock);
        rb->dead = 1;
        ReleaseSRWLockExclusive(&rb->lock);
        net_win_rb_release(rb);
    }
}

static SOCKET net_win_socket_new(int type, int proto) {
    SOCKET s = socket(AF_INET, type, proto);
    if (s == INVALID_SOCKET) net_raise("socket", WSAGetLastError());
    SetHandleInformation((HANDLE)(uintptr_t)s, HANDLE_FLAG_INHERIT, 0);
    if (type == SOCK_STREAM) net_win_rb_register(s);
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
    net_win_rb_register(a);
    net_win_rb_register(b);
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
    net_win_rb_register(c);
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
    SOCKET s = net_sock(fd);
    net_win_sbuf_touch(s);
    net_win_sbuf_flush_sock(s, 1, 0);
    if (total == 0) return 0;
    int chunk = total > (size_t)INT_MAX ? INT_MAX : (int)total;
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
    if (net_win_sndbuf_on() && data->len > 0 && net_win_sbuf_try_append(s, data)) {
        return data->len;
    }
    net_win_sbuf_flush_sock(s, 1, 0);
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
    if (sent > 0 && net_win_sndbuf_on()) net_win_sbuf_mark_hot(s);
    return sent;
}

static PyAdamasStr* net_win_recv_direct(int64_t fd, int64_t n) {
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

PyAdamasStr* pa_net_recv(int64_t fd, int64_t n) {
    net_win_ready();
    SOCKET sk = net_sock(fd);
    net_win_sbuf_touch(sk);
    if (net_win_sbuf_pending_n) net_win_sbuf_flush_all(0, 1);
    if (!net_win_recvbuf_on() || n <= 0) return net_win_recv_direct(fd, n);
    NetWinRbuf* rb = net_win_rb_acquire(sk);
    if (!rb) return net_win_recv_direct(fd, n);
    int entered = net_win_enter_nb(sk);
    for (;;) {
        AcquireSRWLockExclusive(&rb->lock);
        if (rb->dead) {
            ReleaseSRWLockExclusive(&rb->lock);
            net_win_rb_release(rb);
            net_win_leave_nb(sk, entered);
            return net_win_recv_direct(fd, n);
        }
        int avail = rb->len - rb->off;
        if (avail > 0) {
            int64_t k = avail < n ? avail : n;
            PyAdamasStr* s = str_alloc_raw(k);
            memcpy((char*)s->data, rb->data + rb->off, (size_t)k);
            s->len = k;
            s->pub = k;
            rb->off += (int)k;
            if (rb->off >= rb->len) { rb->off = 0; rb->len = 0; }
            ReleaseSRWLockExclusive(&rb->lock);
            net_win_rb_release(rb);
            net_win_leave_nb(sk, entered);
            return s;
        }
        if (rb->eof) {
            PyAdamasStr* s = str_alloc_raw(0);
            s->pub = 0;
            ReleaseSRWLockExclusive(&rb->lock);
            net_win_rb_release(rb);
            net_win_leave_nb(sk, entered);
            return s;
        }
        if (n > NET_WIN_RBUF_CAP) {
            ReleaseSRWLockExclusive(&rb->lock);
            net_win_rb_release(rb);
            net_win_leave_nb(sk, entered);
            return net_win_recv_direct(fd, n);
        }
        if (rb->grow && rb->cap < NET_WIN_RBUF_CAP) {
            int nc = rb->cap * 2;
            if (nc > NET_WIN_RBUF_CAP) nc = NET_WIN_RBUF_CAP;
            char* nd = (char*)malloc((size_t)nc);
            if (nd) {
                free(rb->data);
                rb->data = nd;
                rb->cap = nc;
            }
            rb->grow = 0;
        }
        int got = 0;
        do {
            got = recv(sk, rb->data, rb->cap, 0);
        } while (got < 0 && WSAGetLastError() == WSAEINTR);
        if (got > 0) {
            rb->len = got;
            rb->off = 0;
            rb->grow = (got == rb->cap);
            ReleaseSRWLockExclusive(&rb->lock);
            continue;
        }
        if (got == 0) {
            rb->eof = 1;
            ReleaseSRWLockExclusive(&rb->lock);
            continue;
        }
        int e = WSAGetLastError();
        ReleaseSRWLockExclusive(&rb->lock);
        if (e == WSAEWOULDBLOCK && entered) {
            net_win_rb_release(rb);
            pa_vt_wait_fd_nowait(fd, 1);
            net_win_reassert_nb(sk, entered);
            rb = net_win_rb_acquire(sk);
            if (!rb) {
                net_win_leave_nb(sk, entered);
                return net_win_recv_direct(fd, n);
            }
            continue;
        }
        net_win_rb_release(rb);
        net_win_leave_nb(sk, entered);
        net_raise("recv", e);
    }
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
    net_win_rb_drop(s);
    net_win_nb_set(s, 0);
    if (closesocket(s) != 0) {
        int e = WSAGetLastError();
        /* Ignore WSAENOTSOCK, matching POSIX close ignoring EBADF. */
        if (e != WSAENOTSOCK) net_raise("close", e);
    }
}

void pa_net_shutdown(int64_t fd, int64_t how) {
    net_win_ready();
    SOCKET s = net_sock(fd);
    net_win_sbuf_touch(s);
    net_win_sbuf_flush_sock(s, 1, 0);
    int h;
    switch (how) {
        case 0: h = SD_RECEIVE; break;
        case 1: h = SD_SEND; break;
        case 2: h = SD_BOTH; break;
        default: pa_raise_c("ValueError", "shutdown: how must be 0/1/2");
    }
    if (shutdown(s, h) != 0) net_raise("shutdown", WSAGetLastError());
}

void pa_net_set_nonblocking(int64_t fd, int64_t on) {
    net_win_ready();
    SOCKET s = net_sock(fd);
    net_win_sbuf_touch(s);
    net_win_sbuf_flush_sock(s, 1, 0);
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
    net_win_sbuf_touch(net_sock(fd));
    if (net_win_sbuf_pending_n) net_win_sbuf_flush_all(0, 1);
    if (net_win_rb_readable(fd)) return 1;
    if (pa_vt_active()) {
        if (timeout_ms < 0) return pa_vt_wait_fd(fd, 1, -1) ? 1 : 0;
        return net_vt_poll_slice(fd, timeout_ms, POLLIN);
    }
    return net_poll_wait(fd, timeout_ms, POLLIN);
}

int64_t pa_net_wait_writable(int64_t fd, int64_t timeout_ms) {
    net_win_ready();
    net_win_sbuf_touch(net_sock(fd));
    if (net_win_sbuf_pending_n) net_win_sbuf_flush_all(0, 1);
    if (pa_vt_active()) {
        if (timeout_ms < 0) return pa_vt_wait_fd(fd, 2, -1) ? 1 : 0;
        return net_vt_poll_slice(fd, timeout_ms, POLLOUT);
    }
    return net_poll_wait(fd, timeout_ms, POLLOUT);
}

/* M=1 send coalescing hooks called by rt_vthread.c; spin prefill remains POSIX-only. */
void pa_net_sbuf_on_vt_block(void) {
    if (pa_mt_concurrent_flag || net_win_sbuf_pending_n == 0 || net_win_sbuf_flush_depth) return;
    net_win_sbuf_flush_all(0, 1);
}
void pa_net_sbuf_on_vt_exit(void) {
    if (pa_mt_concurrent_flag || net_win_sbuf_pending_n == 0 || net_win_sbuf_flush_depth) return;
    net_win_sbuf_flush_all(1, 0);
}
void pa_net_sbuf_on_vt_exit_noraise(void) {
    if (pa_mt_concurrent_flag || net_win_sbuf_pending_n == 0 || net_win_sbuf_flush_depth) return;
    net_win_sbuf_flush_all(1, 1);
}
void pa_net_sbuf_vt_dispose(void** slot) { (void)slot; }
int pa_net_spin_prefillable(int64_t fd, int64_t token) { (void)fd; (void)token; return 0; }
int pa_net_spin_prefill(int64_t fd, int64_t token) { (void)fd; (void)token; return 0; }

#endif /* _WIN32 */
