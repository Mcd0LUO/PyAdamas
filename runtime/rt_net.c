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
#include "rt_internal.h"

#if defined(_WIN32)

/* Win64：先验不支持（fd/errno/poll 都是 POSIX 口径）。生成代码只有 import net
   时才调这些符号，给出明确运行期错误而不是链接期未定义。 */
int64_t pa_net_socket(void) { panic_c("net is not supported on Windows yet"); return -1; }
PyAdamasList* pa_net_socketpair(void) { panic_c("net is not supported on Windows yet"); return NULL; }
void pa_net_bind(int64_t fd, PyAdamasStr* host, int64_t port) { (void)fd; (void)host; (void)port; panic_c("net is not supported on Windows yet"); }
void pa_net_listen(int64_t fd, int64_t backlog) { (void)fd; (void)backlog; panic_c("net is not supported on Windows yet"); }
int64_t pa_net_accept(int64_t fd) { (void)fd; panic_c("net is not supported on Windows yet"); return -1; }
void pa_net_connect(int64_t fd, PyAdamasStr* host, int64_t port) { (void)fd; (void)host; (void)port; panic_c("net is not supported on Windows yet"); }
int64_t pa_net_send(int64_t fd, PyAdamasStr* data) { (void)fd; (void)data; panic_c("net is not supported on Windows yet"); return -1; }
int64_t pa_net_send_all(int64_t fd, PyAdamasStr* data) { (void)fd; (void)data; panic_c("net is not supported on Windows yet"); return -1; }
PyAdamasStr* pa_net_recv(int64_t fd, int64_t n) { (void)fd; (void)n; panic_c("net is not supported on Windows yet"); return NULL; }
void pa_net_close(int64_t fd) { (void)fd; panic_c("net is not supported on Windows yet"); }
void pa_net_shutdown(int64_t fd, int64_t how) { (void)fd; (void)how; panic_c("net is not supported on Windows yet"); }
void pa_net_set_nonblocking(int64_t fd, int64_t on) { (void)fd; (void)on; panic_c("net is not supported on Windows yet"); }
int64_t pa_net_getsockname_port(int64_t fd) { (void)fd; panic_c("net is not supported on Windows yet"); return -1; }
int64_t pa_net_wait_readable(int64_t fd, int64_t timeout_ms) { (void)fd; (void)timeout_ms; panic_c("net is not supported on Windows yet"); return 0; }
int64_t pa_net_wait_writable(int64_t fd, int64_t timeout_ms) { (void)fd; (void)timeout_ms; panic_c("net is not supported on Windows yet"); return 0; }
int64_t pa_net_socket_dgram(void) { panic_c("net is not supported on Windows yet"); return -1; }
int64_t pa_net_sendto(int64_t fd, PyAdamasStr* data, PyAdamasStr* host, int64_t port) { (void)fd; (void)data; (void)host; (void)port; panic_c("net is not supported on Windows yet"); return -1; }
PyAdamasList* pa_net_recvfrom(int64_t fd, int64_t n) { (void)fd; (void)n; panic_c("net is not supported on Windows yet"); return NULL; }
PyAdamasStr* pa_net_resolve(PyAdamasStr* host) { (void)host; panic_c("net is not supported on Windows yet"); return NULL; }
PyAdamasStr* pa_net_gethostname(void) { panic_c("net is not supported on Windows yet"); return NULL; }
PyAdamasStr* pa_net_getpeername_host(int64_t fd) { (void)fd; panic_c("net is not supported on Windows yet"); return NULL; }
PyAdamasStr* pa_net_getsockname_host(int64_t fd) { (void)fd; panic_c("net is not supported on Windows yet"); return NULL; }
void pa_net_setsockopt_int(int64_t fd, int64_t level, int64_t name, int64_t value) { (void)fd; (void)level; (void)name; (void)value; panic_c("net is not supported on Windows yet"); }
int64_t pa_net_getsockopt_int(int64_t fd, int64_t level, int64_t name) { (void)fd; (void)level; (void)name; panic_c("net is not supported on Windows yet"); return 0; }

#else /* POSIX */

#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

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
static int net_resolve4(const char* host, int64_t port, int passive,
                        struct sockaddr_in* out) {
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

// vthread 协作等待：只在「有 vthread 且 fd 是阻塞模式」时用。
// 0.736：无限等待交给调度器 poll 集（事件驱动，fd 就绪直接唤醒本 vthread，
// 不再 1ms 轮询）；无 vthread 或未来有限超时路径仍由调用方处理。
// 这里挂起时本 C 帧只持有标量（fd/events），GC 扫描挂起栈不扫这一帧是安全的。
static void net_wait_ready(int64_t fd, short events) {
    int64_t ev = (events & POLLIN) ? 1 : 2;
    (void)pa_vt_wait_fd(fd, ev, -1);
}

int64_t pa_net_socket(void) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) net_raise("socket", errno);
    net_cloexec(fd);
    return (int64_t)fd;
}

PyAdamasList* pa_net_socketpair(void) {
    int sv[2] = {-1, -1};
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, sv) != 0) net_raise("socketpair", errno);
    net_cloexec(sv[0]);
    net_cloexec(sv[1]);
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
    if (pa_vt_active() && !net_fd_nonblocking((int)fd)) net_wait_ready(fd, POLLIN);
    int c;
    do {
        c = accept((int)fd, NULL, NULL);
    } while (c < 0 && errno == EINTR);
    if (c < 0) net_raise("accept", errno);
    net_cloexec(c);
    return (int64_t)c;
}

void pa_net_connect(int64_t fd, PyAdamasStr* host, int64_t port) {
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
    if (pa_vt_active() && !net_fd_nonblocking((int)fd)) net_wait_ready(fd, POLLOUT);
    ssize_t n;
    do {
        n = send((int)fd, data->data, (size_t)data->len, MSG_NOSIGNAL);
    } while (n < 0 && errno == EINTR);
    if (n < 0) net_raise("send", errno);
    return (int64_t)n;
}

int64_t pa_net_send_all(int64_t fd, PyAdamasStr* data) {
    int64_t sent = 0;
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

PyAdamasStr* pa_net_recv(int64_t fd, int64_t n) {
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

int64_t pa_net_socket_dgram(void) {
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) net_raise("socket", errno);
    net_cloexec(fd);
    return (int64_t)fd;
}

int64_t pa_net_sendto(int64_t fd, PyAdamasStr* data, PyAdamasStr* host, int64_t port) {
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
    PyAdamasList* out = pa_list_new(3, 2);
    pa_list_append(out, (int64_t)(uintptr_t)s, 1);
    pa_list_append(out, (int64_t)(uintptr_t)h, 1);
    pa_list_append(out, (int64_t)port, 0);
    return out;
}

void pa_net_close(int64_t fd) {
    if (close((int)fd) != 0 && errno != EBADF) net_raise("close", errno);
}

void pa_net_shutdown(int64_t fd, int64_t how) {
    int h;
    switch (how) {
        case 0: h = SHUT_RD; break;
        case 1: h = SHUT_WR; break;
        case 2: h = SHUT_RDWR; break;
        default: pa_raise_c("ValueError", "shutdown: how must be 0/1/2");
    }
    if (shutdown((int)fd, h) != 0) net_raise("shutdown", errno);
}

void pa_net_set_nonblocking(int64_t fd, int64_t on) {
    int flags = fcntl((int)fd, F_GETFL, 0);
    if (flags < 0) net_raise("set_nonblocking", errno);
    if (on) flags |= O_NONBLOCK;
    else flags &= ~O_NONBLOCK;
    if (fcntl((int)fd, F_SETFL, flags) < 0) net_raise("set_nonblocking", errno);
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
