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
#include <pthread.h>
#include <stdatomic.h>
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
   整体回到旧路径。原子 relaxed 读写：M>1 无 GIL 下与 TSan 兼容（单字节值，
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
    char* data;
    int cap;   /* 当前缓冲容量（NET_RBUF_MIN..NET_RBUF_CAP） */
    int len;   /* 有效字节数 */
    int off;   /* 已消费字节数 */
    int eof;
    int grow;  /* 上一次 read 填满缓冲 → 下次补数据前扩容 */
} NetRbuf;

static _Atomic(NetRbuf*) net_rbuf_tab[NET_NB_FDS];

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
    pthread_mutex_lock(&rb->mu);
    int avail = (rb->len > rb->off) || rb->eof;
    pthread_mutex_unlock(&rb->mu);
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
    if (net_recvbuf_on()) net_kind_set(fd, NET_KIND_STREAM);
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
    if (net_recvbuf_on()) {
        net_kind_set(sv[0], NET_KIND_STREAM);
        net_kind_set(sv[1], NET_KIND_STREAM);
    }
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
            if (net_recvbuf_on()) net_kind_set(c, NET_KIND_STREAM);
            return (int64_t)c;
        }
        if (errno == EINTR) continue;
        net_raise("accept", errno);
    }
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
    if (!net_fastio()) {
        if (pa_vt_active() && !net_fd_nonblocking((int)fd)) net_wait_ready(fd, POLLOUT);
        ssize_t n;
        do {
            n = send((int)fd, data->data, (size_t)data->len, MSG_NOSIGNAL);
        } while (n < 0 && errno == EINTR);
        if (n < 0) net_raise("send", errno);
        return (int64_t)n;
    }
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

PyAdamasStr* pa_net_recv(int64_t fd, int64_t n) {
    if (!net_fastio()) return net_recv_direct(fd, n);
    if (!net_recvbuf_on() || n <= 0) return net_recv_direct(fd, n);
    int fdi = (int)fd;
    if (fdi < 0 || fdi >= NET_NB_FDS || net_kind_get(fdi) != NET_KIND_STREAM)
        return net_recv_direct(fd, n);
    NetRbuf* rb = net_rbuf_get(fdi);
    for (;;) {
        pthread_mutex_lock(&rb->mu);
        int avail = rb->len - rb->off;
        if (avail > 0) {
            int64_t k = avail < n ? avail : n;
            PyAdamasStr* s = str_alloc_raw(k);
            memcpy((char*)s->data, rb->data + rb->off, (size_t)k);
            s->len = k;
            s->pub = k;
            rb->off += (int)k;
            if (rb->off >= rb->len) { rb->off = 0; rb->len = 0; }
            pthread_mutex_unlock(&rb->mu);
            return s;
        }
        if (rb->eof) {
            PyAdamasStr* s = str_alloc_raw(0);
            s->pub = 0;
            pthread_mutex_unlock(&rb->mu);
            return s;
        }
        if (n > NET_RBUF_CAP) {
            /* 单次要得比缓冲还多：缓冲区已空，直接读进目标串（保持零拷贝）。 */
            pthread_mutex_unlock(&rb->mu);
            return net_recv_direct(fd, n);
        }
        /* 补数据：一次最多 cap 字节。冷连接从 8KB 起，上次读满（说明还有排队
           数据、是流水型负载）才倍增到 64KB —— 只有真的按批收的连接才占大内存。
           MSG_DONTWAIT 不阻塞，锁内 syscall 的临界区只有这次拷贝；EAGAIN 必须
           解锁后再挂起（挂起期间不能持 fd 锁，同 M 的其它 vthread 可能用同一 fd）。 */
        if (rb->grow && rb->cap < NET_RBUF_CAP) {
            int nc = rb->cap * 2;
            if (nc > NET_RBUF_CAP) nc = NET_RBUF_CAP;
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
            pthread_mutex_unlock(&rb->mu);
            continue;
        }
        if (got == 0) {
            rb->eof = 1;
            pthread_mutex_unlock(&rb->mu);
            continue;
        }
        int e = errno;
        pthread_mutex_unlock(&rb->mu);
        if (e != EAGAIN && e != EWOULDBLOCK) net_raise("recv", e);
        if (net_fd_nonblocking_io(fdi)) net_raise("recv", e);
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
    if (net_recvbuf_on()) net_kind_set(fd, NET_KIND_DGRAM);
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
    for (;;) {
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
        net_block_until(fd, POLLIN);
    }
    buf[got] = '\0';
    s->len = (int64_t)got;
    s->pub = (int64_t)got;
    char hostbuf[64];
    if (!inet_ntop(AF_INET, &from.sin_addr, hostbuf, sizeof hostbuf)) hostbuf[0] = '\0';
    int port = (int)ntohs(from.sin_port);
    PyAdamasStr* h = str_new(hostbuf, (int64_t)strlen(hostbuf));
    PyAdamasList* out = pa_tuple_new_filled(3, 2, (int64_t)(uintptr_t)s,
                                           (int64_t)(uintptr_t)h, (int64_t)port, 0);
    return out;
}

void pa_net_close(int64_t fd) {
    net_kind_set((int)fd, NET_KIND_UNKNOWN);
    net_rbuf_del((int)fd);
    net_nb_del((int)fd);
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
    /* 注意：SHUT_RD 不清运行期读缓冲。Linux 的 shutdown(SHUT_RD) 只禁止后续
       接收，**不丢弃已排队数据**（实测：shutdown 后 recv 仍先返回队列里的
       字节，排空后才返回 0）；缓冲里的字节是同一批已排队数据，保留它们才能
       保持与无缓冲路径逐字节一致。 */
    if (shutdown((int)fd, h) != 0) net_raise("shutdown", errno);
}

void pa_net_set_nonblocking(int64_t fd, int64_t on) {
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
