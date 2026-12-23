// rt_net.c —— net 模块：原生 TCP/Unix socket（0.735）
//
// 设计（docs/net-lib-design.md）：
//   * fd 就是普通 int，不新增堆对象 —— RC/GC 零改动，和 os/文件模块同构；
//   * 默认阻塞 syscall；set_nonblocking 打开后按 Python 语义抛 BlockingIOError；
//   * go 式原语兼容（0.735 v1）：在 vthread 里对**阻塞 fd** 的 accept/connect/recv/
//     send/send_all 会在真正 syscall 前先轮询等待，等待时 pa_vt_sleep(1) 让出，
//     于是 M=1 调度器上的其它 vthread 可以继续跑（互 ping-pong 不死锁）。
//     非阻塞 fd 保持 EAGAIN/BlockingIOError 语义，不偷偷帮用户等。
//   * wait_readable/wait_writable 在 vthread 里同样让出等待，是后续 M:N/async
//     统一调度器的挂起点；main 线程（无 vthread）退化为 poll 阻塞。
#if !defined(_WIN32) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE 1   /* accept4 / SOCK_CLOEXEC（仅 Linux 用到，其余目标忽略） */
#endif
#include "rt_internal.h"

#if defined(_WIN32)

/* ── Win64（Winsock2）实现 ─────────────────────────────────────────
   与 POSIX 侧保持同一套公开签名与语义：
     * fd 是 SOCKET 句柄（按 int64_t 传出），不新增堆对象；
     * 默认阻塞 socket，set_nonblocking 走 ioctlsocket(FIONBIO)，非阻塞
       无数据时 recv/send/accept 抛 BlockingIOError；
     * 错误按 Winsock 错误码映射到 BlockingIOError / TimeoutError /
       ConnectionError / OSError（与 POSIX 的 errno 映射同口径）；
     * Windows 运行期启用了 M=1 协作式 vthread：当 pa_vt_active() 且 fd 为
       阻塞模式时，accept/connect/send/send_all/recv/sendto/recvfrom 临时切换
       FIONBIO=1，遇到 WSAEWOULDBLOCK 经 pa_vt_wait_fd_nowait 让出调度器并在
       退出前恢复阻塞模式；用户显式 set_nonblocking(True) 的 fd 仍直接抛
       BlockingIOError。POSIX 侧的发送聚合/读缓冲优化暂未移植到 Win64。
   socketpair 用回环 TCP 连接模拟（Windows Winsock 没有 AF_UNIX
   socketpair）；两端都是阻塞 stream socket，shutdown/close 语义与 POSIX
   socketpair 一致。 */
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <ws2tcpip.h>

/* 所有 Winsock 调用走 ws2_lazy.h 的懒加载封装，避免静态导入 WS2_32.dll。 */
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

/* ── WSAStartup 懒初始化 ─────────────────────────────────────────── */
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

/* ── 错误文本与异常类型映射 ──────────────────────────────────────── */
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

/* 用户显式 set_nonblocking(True) 的 SOCKET 记录：Winsock 无查询 FIONBIO 的 API，
   也无 MSG_DONTWAIT；只有显式非阻塞的 socket 才存入列表，常态阻塞路径零开销。 */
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

/* socket() 句柄默认不继承给子进程（对齐 POSIX 的 CLOEXEC；best-effort，
   某些 Winsock 实现对 socket 句柄不支持 SetHandleInformation，失败忽略）。 */
static SOCKET net_win_socket_new(int type, int proto) {
    SOCKET s = socket(AF_INET, type, proto);
    if (s == INVALID_SOCKET) net_raise("socket", WSAGetLastError());
    SetHandleInformation((HANDLE)(uintptr_t)s, HANDLE_FLAG_INHERIT, 0);
    return s;
}

/* IPv4 解析：数字点分地址走 inet_pton 快路径，其余回落 getaddrinfo（同 POSIX）。 */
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

/* socketpair：Windows 无 AF_UNIX socketpair，用回环 TCP 建一对已连接 stream。
   两端设 TCP_NODELAY，贴近 AF_UNIX socketpair 的低延迟语义。 */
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
        /* 非阻塞 connect 在 Winsock 返回 WSAEWOULDBLOCK；POSIX 侧对应
           EINPROGRESS，net_raise 不把它归入 BlockingIOError。 */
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
    s->pub = (int64_t)got;   /* bytes 语义：码点数 == 字节数 */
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
        /* 与 POSIX close 忽略 EBADF 同口径。 */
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

/* send 侧跨调用合并 / 预读的 vthread 钩子：Win64 暂不启用发送聚合优化。 */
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

/* ── 快速 IO 路径（PYADAMAS_NET_FASTIO，默认开；=0 逐位回退旧路径）─────────
   旧路径每次 send/recv/recvfrom/accept 都先 fcntl(F_GETFL) 判「用户是否把 fd
   设成非阻塞」，再 poll(0) 探一次就绪，最后才做真正的 syscall —— 一个本来
   数据已就绪的 IO 要 3 次系统调用（ping-pong 一轮 4 次 IO 就是 12 次 + 调度器
   唤醒的 2 次 poll）。新路径把顺序反过来：**先带 MSG_DONTWAIT 直接做 IO**，
   就绪路径 1 次系统调用；只有拿到 EAGAIN 才 fcntl 判用户语义、才进入等待，
   而此时已经确知 fd 未就绪，调度器 poll 集不必再做 poll(0) 预检
   （pa_vt_wait_fd_nowait）。recv/recvfrom 直接把数据收进目标字符串的字符区，
   省掉临时 malloc + memcpy + free。（MSG_DONTWAIT 是每次调用独立的标志，不改
   fd 的 O_NONBLOCK 状态，因此阻塞/非阻塞语义与旧路径逐条一致。） */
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

// 解析 IPv4 地址（v1 只做 IPv4；IPv6 随 M:N 轮次补）。passive=1 用于 bind。
//
// 快速路径：目标本来就是数字点分地址（UDP/TCP 回包、benchmark 的常态）时
// inet_pton 直接填 sockaddr，不走 getaddrinfo（实测 286ns → 32ns/次，含
// snprintf 端口串的开销一起省掉）。非数字主机名仍原样回落 getaddrinfo，
// 解析语义（含 NSS/DNS 与 AI_PASSIVE）与旧路径完全一致。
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
/* ── 用户 O_NONBLOCK 记账（fastio 路径专用）─────────────────────────────
   阻塞 fd 上拿到 EAGAIN 时要回答一个问题：这个 fd 是用户显式设成非阻塞的
   （→ 抛 BlockingIOError）还是本运行期自己的阻塞 fd（→ 等就绪再重试）。
   旧路径每次 IO 都 fcntl(F_GETFL) 问内核；net 模块创建/关闭所有自己的 fd、
   set_nonblocking 是改这个状态的唯一入口，所以在创建/close/set_nonblocking
   处记账，IO 热路径就零系统调用。查不到记录的（外来 fd，例如 os.open/
   os.dup 拿到的）**不缓存**、仍走 fcntl，语义与旧路径一致。
   已知边界：绕过 net.close（例如 os.close）关闭 fd 后再被 os.open/os.dup
   复用同一 fd 号并按 net API 使用时，记账可能过期；PYADAMAS_NET_FASTIO=0
   整体回到旧路径。原子 relaxed 读写：M>1 并发模式下与 TSan 兼容（单字节值，
   最坏只是一次过期读 → 与上面的边界同一后果）。 */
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

/* IO 热路径用：记录命中就直接返回，未记录（外来 fd）回退 fcntl。 */
static int net_fd_nonblocking_io(int fd) {
    if (fd >= 0 && fd < NET_NB_FDS) {
        unsigned char k = atomic_load_explicit(&net_nb_flat[fd], memory_order_relaxed);
        if (k == NET_NB_BLOCKING) return 0;
        if (k == NET_NB_NONBLOCK) return 1;
    }
    return net_fd_nonblocking(fd);
}

/* ── fd 种类记账（接收缓冲只对 net 自建的 stream fd 生效）─────────────
   net.recv 的读缓冲必须知道 fd 是不是字节流：UDP 数据报有边界，绝不能合并
   读（一次 recvmmsg 会吞掉后续数据报）；外来 fd（os.open/os.dup 等）状态
   不可知，同样不缓冲。socket/socketpair/accept 建 stream，socket_dgram 建
   dgram，close 清空。查不到记录 = 不缓冲（语义与旧路径一致）。 */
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

/* ── stream 接收缓冲（PYADAMAS_NET_RECVBUF，默认开；=0 逐位回退旧路径）──
   字节流没有消息边界：每次 recv(n) 直接一次 recv 系统调用，意味着「每 n 字节
   一次 syscall」。M=1 stream 4KB 实测每条消息 2 次 syscall（1 次 send + 1 次
   recv），其中 recv 这一次完全可以按 64KB 粒度摊薄：本层一次 read 最多取
   NET_RBUF_CAP 字节进私有缓冲，后续 recv 从缓冲切片返回，syscall 从「每条
   消息 1 次」降到「每 64KB 一次」（4KB 消息 16×、64B 消息 1024×）。

   语义保持：recv(n) 仍返回 ≤n 字节（短读本来就合法）；EOF 后返回空 bytes；
   用户显式非阻塞 fd 无数据时仍抛 BlockingIOError；缓冲里还有数据时
   wait_readable(POLLIN) 直接返回 True（等价于内核排队数据）。UDP/外来 fd
   不缓冲。已知边界（bufio 同款）：同一 fd 上混用 net.recv 与
   os.read/net.recvfrom 时，缓冲里的剩余字节对后者不可见；close 时释放缓冲。
   缓冲按 fd 私有锁保护：M>1 下不同 fd 零竞争，同一 fd 多读者退化为串行
   （与内核接收队列本身串行一致）。 */
#define NET_RBUF_CAP (64 * 1024)   /* 上限；按需从 NET_RBUF_MIN 倍增上来 */
#define NET_RBUF_MIN (8 * 1024)

typedef struct NetRbuf {
    pthread_mutex_t mu;
    _Atomic int spin;   /* M>1 无竞争快路径锁（PYADAMAS_NET_RBSPIN=0 用回 mu） */
    char* data;
    int cap;   /* 当前缓冲容量（NET_RBUF_MIN..NET_RBUF_CAP） */
    int len;   /* 有效字节数 */
    int off;   /* 已消费字节数 */
    int eof;
    int grow;  /* 上一次 read 填满缓冲 → 下次补数据前扩容 */
} NetRbuf;

static _Atomic(NetRbuf*) net_rbuf_tab[NET_NB_FDS];

/* M=1 单线程调度下没有并发读者：每 recv 两次 uncontended lock/unlock 是白付
   （实测 ~30ns/次）。M>1 才真的需要 per-fd 私有锁，保持原路径。
   模式由 rt_vthread.c 在第一次 `go` 时写进 pa_mt_concurrent_flag（只 0→1），
   这里一次全局 int 读即可 —— 原先每次调 pa_mt_concurrent_mode() 是跨 TU 调用，
   M=1 的 recv 路径（RB 锁 + 发送聚合判定）每次 IO 要摸两次。 */
static int net_mt_mode(void) { return pa_mt_concurrent_flag; }
/* net2：M>1 的 per-fd 读缓冲锁由 pthread_mutex 换成「原子交换 + pause 自旋 +
   让出」的自旋锁。临界区很短（≤ 一次 MSG_DONTWAIT recv + 一次小 memcpy，内部无
   vthread 让出点），无竞争时一次交换即得（实测 ~8ns，pthread_mutex 约 40–60ns/对），
   竞争（同一 fd 被多个 M 上的 vthread 并发读，少见）时先 pause 自旋 64 次再
   sched_yield，避免长时间烧 CPU。语义与 mutex 等价（互斥 + acquire/release 序）：
   同一 M 上的 vthread 是协作调度，临界区内没有让出点，因此自旋锁不会被同 M 的
   另一个 vthread 阻塞。M=1 不加锁（原路径不变）；=0 回退 pthread_mutex。 */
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

/* ── net3：M>1 recv 的 syscall 折叠 ──────────────────────────────────
   账：M>1 的 ping-pong/短请求路径上，一次「数据还没到」的 recv 现在是
   「MSG_DONTWAIT recv → EAGAIN（1）→ 挂进本 M poll 集 → poll（1）→ 重试
   recv（1）」= 3 次系统调用；C 的阻塞 pthread 版本只有 1 次。pp-8p M=8 实测
   一个 RTT 8 次 syscall（2 次成功 recv + 2 次 EAGAIN recv + 2 次 poll +
   2 次 send），C 对照 4 次（2 send + 2 阻塞 recv）。两个开关都只在 M>1
   （pa_mt_concurrent_flag）生效，M=1 路径逐位不变：

   1. PYADAMAS_NET_BLOCKRECV（默认开）：把「EAGAIN + 挂起 + 重试」折成一次带
      SO_RCVTIMEO(=250µs) 的阻塞 recv —— 内核直接把 vthread 唤醒在 recv 里，
      省 2 次 syscall。折叠条件（全部满足才走）：fd 是 net 自建阻塞 stream fd
      （建 fd 时设好 RCVTIMEO）、读缓冲从未被填满过（cap 仍是 8KB：说明这个
      fd 的 recv 一直是「一次一条消息」形态，批量读不可能摊薄 syscall）、读
      缓冲当前为空/未 EOF、上次 recv 是「空着进来」的（hint，见下），且调度器
      侧判定本 M 没有必须及时处理的定时器/待跑 vthread/GC 请求
      （pa_vt_block_recv_ok，同时要求近期 fd 等待以短等待为主）。250µs 内没
      数据 = 超时，落回普通等待路径，5ms 内不再折叠（稀疏/突发负载自适应退避，
      退避期内 WAITFIRST 照常生效）。
   2. PYADAMAS_NET_WAITFIRST（默认开）：普通路径的自适应「先等再读」—— 同一
      fd 上次是空着进来的，这次先挂进调度器 poll 集等就绪再补读，省掉一次
      必然 EAGAIN 的 recv（3 → 2 次 syscall）。每 8 次用一次直读探针重新校准
      （直读就成功 = 数据常备，清 hint），避免对热 fd 白付一次等待。

   两者共享 per-fd 的 hint（=「上次 recv 进来时缓冲为空、需要等待」），
   BLOCKRECV 不适用或 =0 回退时由 WAITFIRST 兜底；两个开关都 =0 时逐位回到
 路径。M=1 不读写这些表。已知边界：折叠/等待判定基于「单读者」形态
   （同一 fd 多读者时 hint 只是保守失效，语义不变；与读缓冲同 fd 多读者的
   既有串行化边界同类）。 */
#define NET_BR_TIMEOUT_US 250
#define NET_WF_PROBE_EVERY 8
static _Atomic unsigned char net_bt_flat[NET_NB_FDS];    /* 已设 SO_RCVTIMEO */
static _Atomic unsigned char net_wf_hint[NET_NB_FDS];    /* 上次 recv 进来时空 */
static _Atomic unsigned char net_wf_probe[NET_NB_FDS];   /* wait-first 直读探针计数 */

/* ── net6：M>1 spin 预读（PYADAMAS_NET_SPINREAD，默认开；=0 回退）─────────
 的 wait-first 让 recv 先挂进调度器 poll 集、等就绪再补读，省掉一次必然
   EAGAIN 的 recv；但每个消息仍要付「poll(0) 探就绪 → resume → vthread 自己
   recv」里的 poll 系统调用（pp-8p M=8 实测每消息 ~3.05 次 syscall：recv + poll
   + send；C 的阻塞 send/recv 是 2 次）。这里把等待者 spin 阶段的就绪探测换成
   **直接预读**：等待者登记 per-fd owner（vthread token）后挂起，rt_vthread.c 的
   空闲 spin 对这些 fd 直接做 MSG_DONTWAIT recv 把数据读进它的读缓冲 —— 一次
   成功的 recv 同时兼作就绪探测，等待者被唤醒后只做 memcpy，不再进内核。
   只对 M>1 + 等待者处于 wait-first 等待 + 读缓冲空/未 EOF/cap 仍 8KB（一次一
   条消息形态，与 wait-first 同一前提）的 fd 生效；同一 fd 多读者时 owner 是最
   后一个等待者，其它等待者的 M token 不符就回落 poll（语义不变）。
   返回 1 = 数据/EOF 已就绪；-1 = 可预读但当前 EAGAIN（纯预读自旋可跳过 poll）；
   0 = 不可预读（调用方回落 poll(0)）。 */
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
/* 廉价资格判定（不读、不改状态）：rt_vthread.c 先用它确认整个等待集都可预读，
   再调用下面的真预读；避免「部分可预读」时多付一次 recv 系统调用。 */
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
    if (got == 0) {   /* EOF：与 poll 的 POLLHUP 同语义，唤醒后返回空 bytes */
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

/* close 复用 fd 前清掉折叠/等待记账（与 net_nb_del / net_kind_set 同口径）。 */
static void net_bt_del(int fd) {
    if (fd < 0 || fd >= NET_NB_FDS) return;
    atomic_store_explicit(&net_bt_flat[fd], 0, memory_order_relaxed);
    atomic_store_explicit(&net_wf_hint[fd], 0, memory_order_relaxed);
    atomic_store_explicit(&net_wf_probe[fd], 0, memory_order_relaxed);
    atomic_store_explicit(&net_pf_owner[fd], 0, memory_order_relaxed);
}

/* net 自建的阻塞 stream fd：设 SO_RCVTIMEO，供上面的折叠阻塞 recv 用。
   只是 socket 选项（不改 fd 的 O_NONBLOCK），而且本运行期只有折叠路径用
   阻塞 recv —— 用户可见语义不变。FASTIO=0 / BLOCKRECV=0 时不设（老路径的
   阻塞 recv 不能被超时打断）。 */
static void net_set_rcvtimeo(int fd) {
    if (!net_fastio() || !net_blockrecv_on()) return;
    if (fd < 0 || fd >= NET_NB_FDS) return;
    struct timeval tv;
    tv.tv_sec = 0;
    tv.tv_usec = NET_BR_TIMEOUT_US;
    if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, (socklen_t)sizeof tv) == 0)
        atomic_store_explicit(&net_bt_flat[fd], 1, memory_order_relaxed);
}

/* M>1 的接收批量上限单独放大：发送侧聚合（下方 NetSv 段）+ 更大的读块一起
   把跨核唤醒次数从「每 64KB 一次」降到「每 256KB 一次」—— M>1 流式吞吐的
 瓶颈是跨核唤醒/往返，不是拷贝。M=1 的 64KB 口径（已结账）保持不变；
 PYADAMAS_NET_SNDBUF=0 时回到口径。 */
#define NET_RBUF_CAP_MT (256 * 1024)
static int net_sndbuf_env_on(void);   /* 定义在发送侧跨调用合并段 */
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

/* 取（必要时建）fd 的接收缓冲。懒分配：只有真的在 stream fd 上 recv 才建。 */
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

/* 缓冲里是否已有可读字节（或已 EOF —— read 会立即返回 0，poll 的 POLLHUP 语义）。 */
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
/* 等 fd 就绪：vthread 里挂进调度器 poll 集（跳过 poll(0) 预检，调用方刚拿到
   EAGAIN 已确知未就绪）；主线程/无调度器退化为 poll 阻塞。 */
static void net_block_until(int64_t fd, short events) {
    if (pa_vt_active()) (void)pa_vt_wait_fd_nowait(fd, (events & POLLIN) ? 1 : 2);
    else (void)net_poll_wait(fd, -1, events);
}

/* 阻塞 fd 上拿到 EAGAIN：用户显式把 fd 设成非阻塞时按 CPython 语义抛
   BlockingIOError；否则（本运行期自己的阻塞 fd）等到就绪再让调用方重试。
   只有慢路径才 fcntl(F_GETFL)，就绪路径零额外系统调用。 */
static void net_eagain_wait(int64_t fd, short events, const char* what) {
    int e = errno;
    if (net_fd_nonblocking_io((int)fd)) net_raise(what, e);
    net_block_until(fd, events);
}

/* ── send 侧跨调用合并（PYADAMAS_NET_SNDBUF，默认开；=0 逐位回退旧路径）──────
   背景：字节流 send_all 每次调用 = 一次 send(2)。M=1 stream 基准里发送端每条
 消息摸一次内核（20000 条 4KB 消息 = 20000 次 syscall），而接收端的读
   缓冲已经把每 64KB 一次 read 摊薄到 syscall 占比很小；发送端没有。本层把
   **同一 fd 的连续 send_all** 聚合进一块私有缓冲，聚合满（64KB；冷连接从
   8KB 起，发满一次才倍增）或让出/关闭/退出时才真正 send。

   只在「M=1 + vthread 内 + net 自建阻塞 stream fd」启用，每条都是语义前提：
     * M>1：用户态缓冲里的字节不在内核，对端若在别的核上阻塞等待就可能被饿住
       （协作式单 M 下对端只在本 vthread 让出后才跑，而我们在让出前一定冲刷）；
     * 非 vthread（main 线程）：没有挂起/退出钩子可依托，保持「send_all 返回即
       已交给内核」的原语义（main 线程本就不是吞吐路径）；
     * 用户显式非阻塞 fd：send_all 的 BlockingIOError 语义必须逐条保持；
     * 外来 fd / UDP：fd 种类未知或数据报有边界，绝不聚合。

   冲刷时机（覆盖「数据最迟在阻塞/关闭/退出前进内核」）：
     1. 聚合满（装不下下一条 或 正好装满）；
     2. 同 fd 的直接发送路径、close/shutdown/set_nonblocking；
     3. recv/recvfrom/wait_readable/wait_writable 入口：尽力冲刷（非阻塞一次
        尝试）—— 本方缓冲里的数据可能是对端回包的前提（跨 fd 请求/应答协议）；
     4. vthread 即将挂起（on_vt_block：尽力，不能阻塞，正要睡的 vthread 自己
        可能就是消费者）与 vthread 退出（on_vt_exit：阻塞发完，退出的 vthread
        不会再替自己冲刷）。
   错误语义：send_all 当时成功、冲刷时才出现的错误（EPIPE/ECONNRESET 等）在
   下一次 net 调用/挂起/关闭/退出时按同样的 OSError 子类抛出；close 前会先把
   数据发完。已知边界（bufio 同款）：同一 fd 混用 net.send_all 与 os.write 时，
   本层缓冲里的字节对 os.write 不可见；数据可能滞留运行期到上述冲刷点。

   实现前提：只在 M=1 单线程调度下启用，所以表/链都是普通读写，无锁无原子。
   内存：每 fd 懒分配（首次聚合才 malloc），close 释放；缓冲是裸 malloc，不是
   RC 堆对象 —— 挂起路径不持堆引用，GC 扫描语义不变。 */
#define NET_SBUF_CAP (64 * 1024)
#define NET_SBUF_MIN (8 * 1024)

typedef struct NetSbuf {
    char* data;
    int cap;
    int off;    /* 已发出但还没搬走的前缀（避免每次部分发送都 memmove） */
    int len;    /* [off, off+len) 是待发字节 */
    int grow;   /* 上一次把缓冲发满 → 下次发空前扩容 */
    int fd;
    int listed; /* 在 pending 链上 */
    struct NetSbuf* prev;
    struct NetSbuf* next;
} NetSbuf;

static NetSbuf* net_sbuf_tab[NET_NB_FDS];
static NetSbuf* net_sbuf_pending;  /* 有非空待发数据的 fd 链（通常 0~2 个） */
static int net_sbuf_pending_n;
static int net_sbuf_flush_depth;   /* 阻塞冲刷重入保护（挂起钩子内避免递归） */
/* 突发态：上一次同 fd 的 net 操作是 send_all（1 字节/ fd）。第一条 send_all
   永远走直接发送（低延迟语义不变），只有「紧接着的下一条 send_all」才进缓冲。
   这样 ping-pong 型（send_all 后立刻 recv/wait）每个 RTT 都不会为聚合付代价；
   任何非 send_all 的 net 操作都清掉突发态。 */
static unsigned char net_sbuf_hot[NET_NB_FDS];

static void net_sv_touch(int64_t fd);   /* M>1 私有缓冲：结束突发态并尽力冲刷 */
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

/* M>1 并发模式下不启用（见上面的语义前提）。M 模式在第一次 `go` 时定下来，
   所以这里每次现查、不缓存 —— 不能因为「早期在主线程做过一次 send_all」就把
   并发布尔值固化。 */
static int net_sndbuf_on(void) {
    return net_sndbuf_env_on() && !pa_mt_concurrent_flag;
}

/* 这次 send_all 能否进缓冲（fd 是 net 自建 fd，种类/非阻塞状态都有记账）。 */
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
    if (!nd) return;   /* 分配失败：保持当前容量继续用 */
    free(sb->data);
    sb->data = nd;
    sb->cap = nc;
}

/* 把 sb 的待发数据交给内核。complete=0：非阻塞试一次（EAGAIN 保留 pending 返回）；
   complete=1：循环到发完，EAGAIN 走调度器等待（与 send_all 的阻塞语义一致）。
   noraise=1 时硬错误丢弃该缓冲而不抛（用于「尽力冲刷」钩子，避免把无关调用
   的语义变成发送错误）。 */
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
            /* 缓冲只对阻塞 fd 启用；若期间被改成非阻塞（不应发生），按 EAGAIN 处理 */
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
    if (sb->len > 0) return;   /* 防御：send 返回 0（不该发生）时保留 pending */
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

/* 冲同 fd 的待发数据（保持发送顺序）。 */
static void net_sbuf_flush_fd(int fd, int complete, int noraise) {
    if (fd < 0 || fd >= NET_NB_FDS) return;
    NetSbuf* sb = net_sbuf_tab[fd];
    if (sb && sb->len > 0) net_sbuf_flush_ex(sb, complete, noraise);
}

/* 聚合一次 send_all。返回 1 = 已由缓冲接管（整段都已拷贝）；返回 0 = 数据比缓冲
   上限还大（或分配失败），调用方走直接发送路径（此时 pending 已被冲掉）。 */
static int net_sbuf_append(int fd, PyAdamasStr* data) {
    NetSbuf* sb = net_sbuf_get(fd);
    if (!sb) return 0;
    if ((int64_t)sb->off + sb->len + data->len > sb->cap) {
        if ((int64_t)sb->len + data->len <= sb->cap) {
            /* 尾部放不下但整体放得下：把已发前缀搬掉（一次 memmove 摊薄多次部分发送） */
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
    if (sb->off + sb->len >= sb->cap) {   /* 尾部填满：立即发（单次 syscall 至少搬一个缓冲） */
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

/* ── M>1：每 vthread 私有发送缓冲（同一个 PYADAMAS_NET_SNDBUF 开关）──────────
 的发送聚合只在 M=1 启用（全局表/链无锁；M>1 担心「用户态缓冲里的字节
   不在内核」会饿死别的核上的对端）。这里给 M>1 一个安全版本：

   归属：每个 vthread 钉在自己的 home M 上（不迁移）、同一时刻只在一处运行，
   所以缓冲归**产生数据的 vthread** 私有 —— 无锁、无跨 M 共享、无全局链。
   饿死前提因此不成立：字节只会在本 vthread 继续跑时堆积，堆满即冲刷；本
   vthread 阻塞/退出前的钩子还会再冲一次。对端在别的核上等的是内核队列里的
   数据，而本 vthread 一旦让出，数据必然已推进（或至少尝试推进）内核 —— 不
   存在「消费者在别的核等一个还躺在别人用户态缓冲里、而生产者不打算再运行」
   的窗口。

   与 M=1 相同的语义面：只对 net 自建**阻塞 stream** fd 生效；突发检测保证
   每条消息直发（ping-pong 零聚合开销）；冲刷点覆盖满/同 fd 直发/close/
   shutdown/set_nonblocking/recv·recvfrom·wait 入口/挂起/退出。
   已知边界：同一 fd 上多个 vthread 并发 send_all 时，跨 vthread 的发送顺序
   退化为块级（块内有序；与内核并发 send 的竞态同量级），bufio 同类边界。 */
#define NET_SVBUF_MIN (8 * 1024)
#define NET_SVBUF_CAP (256 * 1024)

typedef struct NetSv {
    char* data;
    int cap;
    int off;   /* 已发出但还没搬走的前缀 */
    int len;   /* [off, off+len) 是待发字节 */
    int grow;  /* 上一次把缓冲发满 → 下次发空前扩容 */
    int fd;    /* 当前聚合的 fd；-1 = 未绑定 */
    int hot;   /* 上一次同 fd 操作是 send_all（突发态） */
} NetSv;

static int net_sv_on(void) {
    /* 用 rt_net.c 自己缓存的 M 模式（net_mt_mode），避免每个 IO 一次跨 TU 调用；
       模式只可能 0→1（第一次 go 时定下来），与 net_mt_mode 的缓存语义一致。 */
    return net_sndbuf_env_on() && net_mt_mode();
}

static void net_sv_grow(NetSv* sv) {
    if (sv->cap >= NET_SVBUF_CAP) return;
    int nc = sv->cap * 2;
    if (nc > NET_SVBUF_CAP) nc = NET_SVBUF_CAP;
    char* nd = (char*)malloc((size_t)nc);
    if (!nd) return;   /* 分配失败：保持当前容量继续用 */
    free(sv->data);
    sv->data = nd;
    sv->cap = nc;
}

/* 取本 vthread 的缓冲（懒分配；不在 vthread 里/分配失败返回 NULL）。
   只在调用方已确认是 net 自建阻塞 stream fd 时才调。 */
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

/* 本 vthread 缓冲的冲刷（M=1 的 net_sbuf_flush_ex 的私有版：没有 pending
   链，在途状态就是 len > 0）。complete=0：非阻塞试一次；complete=1：循环到
   发完，EAGAIN 走调度器等待（与 send_all 的阻塞语义一致）。noraise=1 时硬
   错误丢弃该缓冲而不抛（尽力冲刷钩子用）。 */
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
            /* 缓冲只对阻塞 fd 启用；若期间被改成非阻塞（不应发生），按 EAGAIN 处理 */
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

/* 进缓冲资格：net 自建阻塞 stream fd（懒查记账）。 */
static int net_sv_ok(int64_t fd) {
    int fdi = (int)fd;
    if (fdi < 0 || fdi >= NET_NB_FDS) return 0;
    if (net_kind_get(fdi) != NET_KIND_STREAM) return 0;
    return !net_fd_nonblocking_io(fdi);
}

/* 聚合一次 send_all。返回 1 = 已由缓冲接管；返回 0 = 数据比缓冲上限还大
   （或分配失败），调用方走直接发送路径（pending 已冲掉）。 */
static int net_sv_append(NetSv* sv, PyAdamasStr* data) {
    if ((int64_t)sv->off + sv->len + data->len > sv->cap) {
        if ((int64_t)sv->len + data->len <= sv->cap) {
            /* 尾部放不下但整体放得下：把已发前缀搬掉 */
            memmove(sv->data, sv->data + sv->off, (size_t)sv->len);
            sv->off = 0;
        } else {
            net_sv_flush(sv, 1, 0);
            if (sv->len > 0 || data->len > sv->cap) return 0;
        }
    }
    memcpy(sv->data + sv->off + sv->len, data->data, (size_t)data->len);
    sv->len += (int)data->len;
    if (sv->off + sv->len >= sv->cap) {   /* 尾部填满：立即发 */
        net_sv_flush(sv, 1, 0);
        sv->grow = 1;
    }
    return 1;
}

/* send_all 的 M>1 分支：返回 1 = 整个 data 已进缓冲（调用方直接返回 len）。
   只在「上一次同 fd 操作也是 send_all」即突发态里聚合（第一条直发，低延迟
   ping-pong 语义与 M=1 一致）。 */
static int net_sv_send_all(int fdi, PyAdamasStr* data) {
    if (!net_sv_ok(fdi)) return 0;
    NetSv* sv = net_sv_get();
    if (!sv) return 0;
    if (sv->fd != fdi) {   /* 换 fd：先把旧 fd 的待发数据发完（顺序优先） */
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

/* 直发成功后标记突发态（下一次同 fd send_all 可聚合）。 */
static void net_sv_mark_hot(int fdi) {
    NetSv* sv = net_sv_get();
    if (!sv) return;
    if (sv->fd != fdi) {
        if (sv->len > 0) net_sv_flush(sv, 1, 0);
        sv->fd = fdi;
    }
    sv->hot = 1;
}

/* 冲本 vthread 在指定 fd 上的待发数据（其他 fd 的留在原处）。 */
static void net_sv_flush_fd(int fdi, int complete, int noraise) {
    if (!net_sv_on() || fdi < 0 || fdi >= NET_NB_FDS) return;
    void** slot = pa_vt_net_sbuf_slot();
    if (!slot || !*slot) return;
    NetSv* sv = (NetSv*)*slot;
    if (sv->len > 0 && sv->fd == fdi) net_sv_flush(sv, complete, noraise);
}

/* 非 send_all 的 net 操作入口：结束突发态；本方缓冲里的数据可能是对端回包
   的前提，所以先尽力（非阻塞一次）推给内核。 */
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

/* vthread 正常退出：阻塞发完再释放（退出的 vthread 不会再替自己冲刷）。 */
static void net_sv_release(int noraise) {
    void** slot = pa_vt_net_sbuf_slot();
    if (!slot || !*slot) return;
    NetSv* sv = (NetSv*)*slot;
    *slot = NULL;
    if (sv->len > 0) net_sv_flush(sv, 1, noraise);
    free(sv->data);
    free(sv);
}

/* rt_vthread.c 的 vt_abandon / vt_destroy 用：槽可能属于已死的 vthread，
   直接按槽指针释放。不阻塞（调用点可能在退出收尾/拆堆途中）。 */
void pa_net_sbuf_vt_dispose(void** slot) {
    if (!slot || !*slot) return;
    NetSv* sv = (NetSv*)*slot;
    *slot = NULL;
    if (sv->len > 0) net_sv_flush(sv, 0, 1);
    free(sv->data);
    free(sv);
}


/* vthread 挂起前：尽力把待发数据推给内核（非阻塞一次尝试）。不能阻塞等
   POLLOUT —— 正要挂起的这个 vthread 自己可能就是唯一的消费者。 */
void pa_net_sbuf_on_vt_block(void) {
    /* M>1：只冲**本 vthread** 的私有缓冲（不碰别的 vthread/别的 M 的数据）。 */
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

/* vthread 退出前：阻塞发完（退出的 vthread 不会再替自己冲刷，数据必须进内核，
   否则对端可能永远等不到）。 */
void pa_net_sbuf_on_vt_exit(void) {
    if (net_sv_on()) net_sv_release(0);
    if (net_sbuf_pending_n == 0 || net_sbuf_flush_depth) return;
    net_sbuf_flush_all(1, 0);
}

/* 异常退出路径（栈上已无异常处理者）：发完但错误只丢弃不抛。 */
void pa_net_sbuf_on_vt_exit_noraise(void) {
    if (net_sv_on()) net_sv_release(1);
    if (net_sbuf_pending_n == 0 || net_sbuf_flush_depth) return;
    net_sbuf_flush_all(1, 1);
}

// vthread 协作等待：只在「有 vthread 且 fd 是阻塞模式」时用。
// 0.736：无限等待交给调度器 poll 集（事件驱动，fd 就绪直接唤醒本 vthread，
// 不再 1ms 轮询）；无 vthread 或未来有限超时路径仍由调用方处理。
// 这里挂起时本 C 帧只持有标量（fd/events），GC 扫描挂起栈不扫这一帧是安全的。
static void net_wait_ready(int64_t fd, short events) {
    int64_t ev = (events & POLLIN) ? 1 : 2;
    (void)pa_vt_wait_fd(fd, ev, -1);
}

/* 建 fd 的统一收尾：快速路径用 SOCK_CLOEXEC 原子设位（省 2 次 fcntl），
   老内核/非 Linux 或 =0 回退时仍走 fcntl 兜底。 */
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
    /* accept 没有「单次调用非阻塞」标志：阻塞监听 fd 上直接 accept 会挂住整个
       M，所以仍要先探就绪。旧路径 fcntl + poll(0) + accept；新路径先 poll(0)，
       只在未就绪时才 fcntl 判用户是否显式把 fd 设成非阻塞，就绪时直接
       accept4(SOCK_CLOEXEC)（省掉 fcntl + cloexec 共 3 次系统调用）。 */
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
        // vthread 里：非阻塞 connect + 让出等待可写 + SO_ERROR 检查。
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
    net_sbuf_touch(fd);   /* 非 send_all 操作：结束发送突发态 */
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
    net_sbuf_flush_fd((int)fd, 1, 0);   /* 同 fd 先冲缓冲，保持发送顺序 */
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
    /* send 侧跨调用合并：**突发**里的连续 send_all 才聚合 —— 本次 send_all 的
       前一次同 fd 操作也是 send_all 才进缓冲，否则直发（低延迟语义不变：
       ping-pong 每个 RTT 的第一条 send_all 永远不走缓冲）。超过缓冲上限的大块
       直接写（append 内部先把 pending 冲掉，顺序不变）。 */
    int fdi = (int)fd;
    if (fdi >= 0 && fdi < NET_NB_FDS && data->len > 0 && net_sndbuf_env_on()) {
        if (__builtin_expect(net_mt_mode(), 0)) {
            /* M>1：每 vthread 私有缓冲（见上面 NetSv 段的语义说明）。 */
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
    if (net_sv_on()) net_sv_flush_fd(fdi, 1, 0);   /* 同 fd 先冲，保持发送顺序 */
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
        /* 进入突发态：紧接着的同 fd send_all 可聚合。 */
        if (net_sv_on()) net_sv_mark_hot(fdi);
        else net_sbuf_mark_hot(fd);
    }
    return sent;
}

/* 直接 syscall 路径（0.952 快路径，也是 RECVBUF=0 的逐位回退路径）：
   数据一次性收进目标串字符区，零拷贝；EAGAIN 时先释放目标串再挂起。 */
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
    /* 字符区就是目标串的 data：省掉临时 malloc + memcpy + free。
       注意：vthread 挂起时本 C 帧**不被 GC 扫描**（见 net_wait_ready 注释），
       所以 EAGAIN 时必须先把未 seal 的串放掉再等，绝不能让堆对象跨挂起点。 */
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
            s->pub = (int64_t)got;   /* bytes 语义：码点数 == 字节数 */
            return s;
        }
        int e = errno;
        pa_rc_dec(s);
        if (e != EAGAIN && e != EWOULDBLOCK) net_raise("recv", e);
        if (net_fd_nonblocking_io((int)fd)) net_raise("recv", e);
        net_block_until(fd, POLLIN);
    }
}

/* 折叠阻塞 recv 的廉价前置判定（「读缓冲空/未满」在调用方锁内复查）。 */
static int net_br_eligible(int fdi, int64_t n, int rcap) {
    if (!net_blockrecv_on() || !net_bt_get(fdi)) return 0;
    if (n <= 0 || n > rcap) return 0;
    if (!atomic_load_explicit(&net_wf_hint[fdi], memory_order_relaxed)) return 0;
    if (net_fd_nonblocking_io(fdi)) return 0;
    return pa_vt_block_recv_ok();
}
/* net8：M>1 recv 快路径（PYADAMAS_NET_RECVFAST，默认开；=0 回退）。
 的折叠阻塞 recv 与 wait-first 都是为「一次一条消息形态」（读缓冲 cap 停在
   8KB）设计的；但 stream 这类批量 fd 的 cap 会涨到 64–256KB，此时：
   1) 折叠在锁内必然因 mincap 不成立而放弃，却仍先付一次折叠资格判定（含跨 TU 的
      pa_vt_block_recv_ok）；快路径用一次无锁 cap 窥视（只由本 fd 的读者单调放大；
      多读者竞态最多多/少走一次折叠尝试，mincap 仍在 net_blockrecv_fold 锁内复查）
      直接跳过整段。
   2) 旧 wait-first 在拿主锁前另取一次锁做「空缓冲探测」；快路径把这次探测并入主锁
      临界区（锁内已确认为空/未 EOF）：缓冲有数据时省掉一次锁/解锁，cap>8KB 的
      批量 fd 仍只在本次调用首轮（等价旧「进入时缓冲为空」）等待。
 M=1 下 fold_on==0，不经过新分支；=0 时逐位回退的判定顺序与代码路径。 */
static int net_recvfast_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* v = getenv("PYADAMAS_NET_RECVFAST");
        on = !(v && v[0] == '0' && v[1] == 0);
    }
    return on;
}


/* 折叠体的执行部分：锁内确认「空/未 EOF/cap==8KB」后一次带 RCVTIMEO 的
   阻塞 recv。成功返回串；超时返回 NULL（调用方落回普通等待路径）。 */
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
            pa_vt_block_recv_timeout();   /* 超时：落回普通等待路径 */
            return NULL;
        }
        if (net_fd_nonblocking_io(fdi)) net_raise("recv", e);
        net_raise("recv", e);
    }
}

PyAdamasStr* pa_net_recv(int64_t fd, int64_t n) {
    net_sbuf_touch(fd);
    /* 入口尽力冲刷：本方待发数据可能是对端回包的前提（跨 fd 请求/应答协议）。 */
    if (net_sbuf_pending_n) net_sbuf_flush_all(0, 1);
    if (!net_fastio()) return net_recv_direct(fd, n);
    if (!net_recvbuf_on() || n <= 0) return net_recv_direct(fd, n);
    int fdi = (int)fd;
    if (fdi < 0 || fdi >= NET_NB_FDS || net_kind_get(fdi) != NET_KIND_STREAM)
        return net_recv_direct(fd, n);
    NetRbuf* rb = net_rbuf_get(fdi);
    const int rcap = net_rbuf_cap();   /* M>1 用更大的批量读块（见 net_rbuf_cap） */
    const int fold_on = net_mt_mode();   /* 折叠只对 M>1 生效，M=1 恒 0 */
    /* BLOCKRECV：一次带 SO_RCVTIMEO 的阻塞 recv 代替「EAGAIN + 挂起 + 重试」。
       只在「这个 fd 的 recv 一直是空着进来（hint）+ 读缓冲从未被填满过
       （cap==8KB，一次一条消息形态）+ 调度器判定本 M 现在适合在内核里等」时。
       返回成功 = 已把数据收进目标串；超时 = 落到下面的普通等待路径。 */
    /* net8（RECVFAST）：折叠只在「读缓冲从未被填满过（cap 仍 8KB）」时可能成立；
       cap 涨上来的批量 fd（stream 等）原来仍要先过一遍折叠资格判定（含跨 TU 的
       pa_vt_block_recv_ok）再在锁内发现 mincap 不成立。这里先用一次无锁 cap 窥视
       （只可能在锁内由本 fd 的读者单调放大；多读者竞态时最多多/少走一次折叠尝试，
       真正的 mincap 判定仍在 net_blockrecv_fold 的锁内复查）整段跳过。
 =0 时保持的判定顺序（不过滤 cap）。 */
    const int recvfast = __builtin_expect(fold_on, 0) ? net_recvfast_on() : 0;   /* M=1 零改动 */
    if (__builtin_expect(fold_on, 0) && (!recvfast || rb->cap <= NET_RBUF_MIN) &&
        net_br_eligible(fdi, n, rcap)) {
        PyAdamasStr* s = net_blockrecv_fold(rb, fdi, n);
        if (s) return s;
    }
    int wf_waited = 0;   /* 本次调用已经先等过一次（wait-first） */
    int wf_first = 1;    /* 循环首轮（= 旧「进循环前空缓冲探测」的时机） */
    for (;;) {
        /* WAITFIRST：上次这个 fd 是空着进来的 → 先挂起等就绪再补读，省掉
           一次必然 EAGAIN 的 recv。每 NET_WF_PROBE_EVERY 次直读探针校准一次。
           关键：**必须先确认读缓冲为空**——缓冲里可能已经有成批数据（M>1 的
           批量读块达 256KB），此时内核队列是空的，先等就会等内容永不到来的
           POLLIN（stream 基准确认会挂死）。有缓冲数据时直接服务、探针不消耗。
 net8：RECVFAST 时本块不在这里做（并进下方同一次锁，省一次锁/解锁）。 */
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
            /* 单次要得比缓冲还多：缓冲区已空，直接读进目标串（保持零拷贝）。 */
            NET_RB_UNLOCK(rb);
            return net_recv_direct(fd, n);
        }
        /* WAITFIRST：上次这个 fd 是空着进来的 → 先挂起等就绪再补读，省掉
           一次必然 EAGAIN 的 recv。在锁内判定：读缓冲已确认为空（有数据时上面
           已经直接返回 —— 否则内核可能已空、先等会等一个永不到来的 POLLIN，
           stream 基准确认会挂死）；每 NET_WF_PROBE_EVERY 次直读探针校准一次。
 net8：RECVFAST 时这里是唯一的 wait-first 判定点（旧路径的「循环前
           空缓冲探测」已并入本次锁）：内存缓冲有数据时直接上方的返回路径服务，
           不再多取一次锁；cap>8KB 的批量 fd 只在本调用首轮（wf_first，等价旧
           「进循环前缓冲为空」）做，cap==8KB 沿用旧判据每轮可做。 */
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
        /* 补数据：一次最多 cap 字节。冷连接从 8KB 起，上次读满（说明还有排队
           数据、是流水型负载）才倍增到 64KB —— 只有真的按批收的连接才占大内存。
           MSG_DONTWAIT 不阻塞，锁内 syscall 的临界区只有这次拷贝；EAGAIN 必须
           解锁后再挂起（挂起期间不能持 fd 锁，同 M 的其它 vthread 可能用同一 fd）。 */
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
                /* 直读就拿到数据：这个 fd 数据常备，清掉 wait-first hint。 */
                atomic_store_explicit(&net_wf_hint[fdi], 0, memory_order_relaxed);
                atomic_store_explicit(&net_wf_probe[fdi], 0, memory_order_relaxed);
            }
            continue;
        }
        if (got == 0) {
            rb->eof = 1;
            /* EOF：后续 recv 直接返回空 bytes，不要留下「进来时空」的 hint，
               否则 wait-first 会永远等一个不会再有数据的 fd。 */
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
            /* 这次是空着进来的（EAGAIN 已确知未就绪）：记 hint，下次先等再读。 */
            atomic_store_explicit(&net_wf_hint[fdi], 1, memory_order_relaxed);
        }
        wf_waited = 1;   /* 下面已经要挂起等，循环头不要再等一次 */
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

/* 本机主机名（0.779）：gethostname(2) 包装。 */
PyAdamasStr* pa_net_gethostname(void) {
    char buf[256];
    if (gethostname(buf, sizeof buf) != 0) net_raise("gethostname", errno);
    buf[sizeof buf - 1] = 0;
    return str_new(buf, (int64_t)strlen(buf));
}

/* 对端 IP（0.784）：getpeername(2) + inet_ntop(AF_INET)。 */
PyAdamasStr* pa_net_getpeername_host(int64_t fd) {
    struct sockaddr_in addr;
    socklen_t len = (socklen_t)sizeof addr;
    if (getpeername((int)fd, (struct sockaddr*)&addr, &len) != 0)
        net_raise("getpeername", errno);
    char buf[64];
    if (!inet_ntop(AF_INET, &addr.sin_addr, buf, sizeof buf)) buf[0] = '\0';
    return str_new(buf, (int64_t)strlen(buf));
}

/* 本端 IP（0.785）：getsockname(2) + inet_ntop(AF_INET)。 */
PyAdamasStr* pa_net_getsockname_host(int64_t fd) {
    struct sockaddr_in addr;
    socklen_t len = (socklen_t)sizeof addr;
    if (getsockname((int)fd, (struct sockaddr*)&addr, &len) != 0)
        net_raise("getsockname", errno);
    char buf[64];
    if (!inet_ntop(AF_INET, &addr.sin_addr, buf, sizeof buf)) buf[0] = '\0';
    return str_new(buf, (int64_t)strlen(buf));
}

/* 通用 int 套接字选项（0.756）：level/name 直接透传（SOL_SOCKET/SO_*、IPPROTO_TCP/TCP_*）。
   值域是 C int；PyAdamas 侧传 int 即可。 */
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

/* DNS 解析（IPv4）：getaddrinfo 是阻塞调用；M=1 下直接阻塞（与 CPython 一致），
   后续 M:N 轮次再做异步解析。 */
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

/* 返回 (data: bytes, host: str, port: int) 三元组（与 CPython recvfrom 一致）。 */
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
        /* 定长三元组：一次分配 + 直接填 inline data，省掉 list_new 的缓冲分配
           与 3 次 append 调用（tuple 与 list 同为 PyAdamasList 布局，解包/下标
           语义不变）。 */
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
    /* WAITFIRST（UDP/数据报同款）：上次这个 fd 是空着进来的，这次先挂进
       调度器 poll 集等就绪，省掉一次必然 EAGAIN 的 recvfrom。只在 M>1 生效；
       每 NET_WF_PROBE_EVERY 次直读探针校准。 */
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
        /* 同 pa_net_recv：挂起前不放堆对象到 C 帧里。 */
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
        wf_waited = 1;   /* 下面已经要挂起等，循环头不要再等一次 */
        net_block_until(fd, POLLIN);
    }
    buf[got] = '\0';
    s->len = (int64_t)got;
    s->pub = (int64_t)got;
    if (fold_on && !wf_waited) {
        /* 直读就拿到数据报：清掉 hint（这是「进来时就有数据」的常备路径）。 */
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
    if (net_sv_on()) net_sv_flush_fd((int)fd, 1, 0);   /* close 前先把待发数据发完 */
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
    /* 注意：SHUT_RD 不清运行期读缓冲。Linux 的 shutdown(SHUT_RD) 只禁止后续
       接收，**不丢弃已排队数据**（实测：shutdown 后 recv 仍先返回队列里的
       字节，排空后才返回 0）；缓冲里的字节是同一批已排队数据，保留它们才能
       保持与无缓冲路径逐字节一致。 */
    net_sbuf_flush_fd((int)fd, 1, 0);   /* 先发完再 shutdown（FIN 在数据之后） */
    if (net_sv_on()) net_sv_flush_fd((int)fd, 1, 0);
    if (shutdown((int)fd, h) != 0) net_raise("shutdown", errno);
}

void pa_net_set_nonblocking(int64_t fd, int64_t on) {
    net_sbuf_touch(fd);
    /* 切模式前把缓冲发完：send_all 已返回成功的数据必须先交内核，否则切到
       非阻塞后就没有合法的冲刷点了。 */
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
    /* 缓冲里已有数据（或已 EOF）：POLLIN 立即就绪，不必惊动内核。 */
    if ((events & POLLIN) && net_rbuf_readable(fd)) return 1;
    if (!pa_vt_active()) return net_poll_wait(fd, timeout_ms, events);
    if (timeout_ms < 0) {
        // 无限等待：交给调度器 poll 集，fd 就绪即唤醒。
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
