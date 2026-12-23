#ifndef _GNU_SOURCE
#define _GNU_SOURCE   /* pthread_getattr_np（root 主栈区间捕获，ASan 注解用） */
#endif
// rt_vthread.c —— Go 式无色虚拟线程（M=1 协作调度，先验薄原型）
//
// 设计文档：docs/vthread-design.md。核心取舍：
// - 单 OS 线程跑调度器 + 全部 vthread：RC/GC/池/temp_stack 全是单线程全局态，
//   零原子零锁。切换只换 rsp + callee-saved + rip，外加每 vthread 一份
//   「栈水位」全局（帧链/handler 链/temp 栈/异常上下文/eh 深度）。
// - 让出点只在语句边界的运行时调用（chan send/recv、sleep、join）。
//   纯标量死循环不让出（协作饥饿，文档写明；Go 的异步抢占是后续）。
// - 主流程是第一个 vthread（root，用 OS 主栈）。另有专用调度器上下文
//   （sched，独立 mmap 栈，libco 式）：所有 vthread 阻塞/死亡都切回它，
//   它从 run queue 取下一个切入。不用对称 inline 调度——那会形成循环
//   ret 链，vthread 死亡后残留指向死栈的返回点（先验第一版实测踩过）。
// - GC：运行栈走既有精确根扫描；挂起栈按保存的帧链精确扫描（scan_mask）
//   + 每 vthread temp 栈；callee-saved 寄存器存在 VT payload 里，由 OBJ
//   保守扫描覆盖。VT 之间用 all_next 链保守互钉（生命周期仍归 RC 管）。
// - 异常：setjmp 与零开销 _Unwind 两条路径都在跳板捕获，存进 VT，join 重抛；
//   未 join 的死亡异常在退出时打印（Go 语义的薄化版）。
//
// 先验限制（不做）：M>1、可增长栈、select、抢占、跨栈 CFI 完整化、Windows。
#include "rt_internal.h"

#include <errno.h>
#include <stdatomic.h>

#if defined(_WIN32)
/* Win64 vthreads & channels (M=1 default, M>1 with per-M heap & PE-COFF TLS):
 * All cooperative/OS-thread stack switching saves/restores the full MS x64
 * callee-saved set (including rdi/rsi and xmm6..xmm15) and allocates stacks
 * via VirtualAlloc with a PAGE_NOACCESS guard page. */
typedef SRWLOCK vt_mutex_t;
#define VT_MUTEX_INITIALIZER SRWLOCK_INIT
static inline void vt_mutex_init(vt_mutex_t* m) { InitializeSRWLock(m); }
static inline void vt_mutex_destroy(vt_mutex_t* m) { (void)m; }
static inline void vt_mutex_lock(vt_mutex_t* m) { AcquireSRWLockExclusive(m); }
static inline void vt_mutex_unlock(vt_mutex_t* m) { ReleaseSRWLockExclusive(m); }

typedef CONDITION_VARIABLE vt_cond_t;
#define VT_COND_INITIALIZER CONDITION_VARIABLE_INIT
static inline void vt_cond_init(vt_cond_t* c) { InitializeConditionVariable(c); }
static inline void vt_cond_destroy(vt_cond_t* c) { (void)c; }
static inline void vt_cond_wait(vt_cond_t* c, vt_mutex_t* m) { SleepConditionVariableSRW(c, m, INFINITE, 0); }
static inline void vt_cond_timedwait_ms(vt_cond_t* c, vt_mutex_t* m, int64_t ms) {
    SleepConditionVariableSRW(c, m, ms > 0 ? (DWORD)ms : 0, 0);
}
static inline void vt_cond_signal(vt_cond_t* c) { WakeConditionVariable(c); }
static inline void vt_cond_broadcast(vt_cond_t* c) { WakeAllConditionVariable(c); }

typedef HANDLE vt_thread_t;
typedef struct { void* (*fn)(void*); void* arg; } VtWinStart;
static DWORD WINAPI vt_win_thread_entry(LPVOID p) {
    VtWinStart st = *(VtWinStart*)p;
    free(p);
    st.fn(st.arg);
    return 0;
}
static inline int vt_thread_create(vt_thread_t* t, void* (*fn)(void*), void* arg) {
    VtWinStart* st = (VtWinStart*)malloc(sizeof(VtWinStart));
    if (!st) return -1;
    st->fn = fn;
    st->arg = arg;
    HANDLE h = CreateThread(NULL, 0, vt_win_thread_entry, st, 0, NULL);
    if (!h) { free(st); return -1; }
    *t = h;
    return 0;
}
static inline void vt_thread_join(vt_thread_t t) { WaitForSingleObject(t, INFINITE); CloseHandle(t); }
static inline void vt_thread_exit(void) { ExitThread(0); }
static inline void vt_cpu_yield(void) { SwitchToThread(); }
static inline void vt_pause_us50(void) { SwitchToThread(); }
static inline void vt_pause_ms1(void) { Sleep(1); }

typedef WSAPOLLFD vt_pollfd_t;
typedef SOCKET vt_fd_t;
static inline int vt_poll(vt_pollfd_t* fds, int n, int timeout_ms) {
    return pa_wsa_WSAPoll(fds, (ULONG)n, timeout_ms);
}
static inline int vt_poll_eintr(void) { return 0; }

static inline void* vt_stack_os_alloc(size_t total, size_t page) {
    void* m = VirtualAlloc(NULL, total, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
    if (!m) panic_c("vthread stack VirtualAlloc failed");
    DWORD old = 0;
    if (!VirtualProtect(m, page, PAGE_NOACCESS, &old)) panic_c("vthread guard page failed");
    return m;
}
static inline void vt_stack_os_free(void* m, size_t sz) {
    (void)sz;
    VirtualFree(m, 0, MEM_RELEASE);
}

static int64_t vt_qpc_freq(void) {
    static int64_t f = 0;
    if (!f) { LARGE_INTEGER li; QueryPerformanceFrequency(&li); f = li.QuadPart; }
    return f;
}
static int64_t vt_now_ms(void) {
    LARGE_INTEGER li; QueryPerformanceCounter(&li);
    int64_t f = vt_qpc_freq();
    return (li.QuadPart / f) * 1000 + ((li.QuadPart % f) * 1000) / f;
}
static int64_t vt_now_ns(void) {
    LARGE_INTEGER li; QueryPerformanceCounter(&li);
    int64_t f = vt_qpc_freq();
    return (li.QuadPart / f) * 1000000000LL + ((li.QuadPart % f) * 1000000000LL) / f;
}
static void vt_nanosleep_ms(int64_t ms) {
    if (ms > 0) Sleep((DWORD)ms);
}
#else /* POSIX / SysV x86-64 */
#include <sched.h>
#include <poll.h>
#include <sys/mman.h>
#include <time.h>
#include <pthread.h>

typedef pthread_mutex_t vt_mutex_t;
#define VT_MUTEX_INITIALIZER PTHREAD_MUTEX_INITIALIZER
static inline void vt_mutex_init(vt_mutex_t* m) { pthread_mutex_init(m, NULL); }
static inline void vt_mutex_destroy(vt_mutex_t* m) { pthread_mutex_destroy(m); }
static inline void vt_mutex_lock(vt_mutex_t* m) { pthread_mutex_lock(m); }
static inline void vt_mutex_unlock(vt_mutex_t* m) { pthread_mutex_unlock(m); }

typedef pthread_cond_t vt_cond_t;
#define VT_COND_INITIALIZER PTHREAD_COND_INITIALIZER
static inline void vt_cond_init(vt_cond_t* c) { pthread_cond_init(c, NULL); }
static inline void vt_cond_destroy(vt_cond_t* c) { pthread_cond_destroy(c); }
static inline void vt_cond_wait(vt_cond_t* c, vt_mutex_t* m) { pthread_cond_wait(c, m); }
static inline void vt_cond_timedwait_ms(vt_cond_t* c, vt_mutex_t* m, int64_t ms) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    ts.tv_sec += (time_t)(ms / 1000);
    ts.tv_nsec += (long)((ms % 1000) * 1000000L);
    if (ts.tv_nsec >= 1000000000L) { ts.tv_sec += 1; ts.tv_nsec -= 1000000000L; }
    pthread_cond_timedwait(c, m, &ts);
}
static inline void vt_cond_signal(vt_cond_t* c) { pthread_cond_signal(c); }
static inline void vt_cond_broadcast(vt_cond_t* c) { pthread_cond_broadcast(c); }

typedef pthread_t vt_thread_t;
static inline int vt_thread_create(vt_thread_t* t, void* (*fn)(void*), void* arg) {
    return pthread_create(t, NULL, fn, arg);
}
static inline void vt_thread_join(vt_thread_t t) { pthread_join(t, NULL); }
static inline void vt_thread_exit(void) { pthread_exit(NULL); }
static inline void vt_cpu_yield(void) { sched_yield(); }
static inline void vt_pause_us50(void) { struct timespec ts = {0, 50000L}; nanosleep(&ts, NULL); }
static inline void vt_pause_ms1(void) { struct timespec ts = {0, 1000000L}; nanosleep(&ts, NULL); }

typedef struct pollfd vt_pollfd_t;
typedef int vt_fd_t;
static inline int vt_poll(vt_pollfd_t* fds, int n, int timeout_ms) {
    return poll(fds, (nfds_t)n, timeout_ms);
}
static inline int vt_poll_eintr(void) { return errno == EINTR; }

static inline void* vt_stack_os_alloc(size_t total, size_t page) {
    void* m = mmap(NULL, total, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS | MAP_STACK, -1, 0);
    if (m == MAP_FAILED) panic_c("vthread stack mmap failed");
    if (mprotect(m, page, PROT_NONE) != 0) panic_c("vthread guard page failed");
    return m;
}
static inline void vt_stack_os_free(void* m, size_t sz) { munmap(m, sz); }

static int64_t vt_now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}
static int64_t vt_now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}
static void vt_nanosleep_ms(int64_t ms) {
    struct timespec req;
    req.tv_sec = (time_t)(ms / 1000);
    req.tv_nsec = (long)((ms % 1000) * 1000000);
    while (nanosleep(&req, &req) != 0 && errno == EINTR) {}
}
#endif

/* ── 数据结构 ─────────────────────────────────────────────────────── */

#define PA_VT_MAGIC   0x5041565400000001LL  /* "PAVT" */
#define PA_CHAN_MAGIC 0x5041434800000001LL  /* "PACH" */

enum { VT_RUNNABLE = 0, VT_RUNNING = 1, VT_BLOCKED = 2, VT_DEAD = 3 };
enum { VT_WAIT_JOIN = 0, VT_WAIT_SEND, VT_WAIT_RECV, VT_WAIT_SLEEP, VT_WAIT_DRAIN, VT_WAIT_FD };

/* 切换上下文。 */
#if defined(_WIN32)
/* Win64 offsets: 0 sp / 8 rbx / 16 rbp / 24 rdi / 32 rsi / 40 r12 / 48 r13 /
   56 r14 / 64 r15 / 72 rip / 80 rcx / 88..247 xmm6..xmm15 (movups). */
typedef struct {
    uintptr_t sp, rbx, rbp, rdi, rsi, r12, r13, r14, r15, rip, rcx;
    unsigned char xmm[160];
} PaVtCtx;
#else
/* 布局与 pa_vt_swap 的偏移一一对应：
   0 sp / 8 rbx / 16 rbp / 24 r12 / 32 r13 / 40 r14 / 48 r15 / 56 rip / 64 rdi。
   rdi 只对新生 vthread 有意义（跳板第 0 实参 = VT*）；恢复旧上下文时
   rdi 是 caller-saved 垃圾，C 代码不依赖它。 */
typedef struct {
    uintptr_t sp, rbx, rbp, r12, r13, r14, r15, rip, rdi;
} PaVtCtx;
#endif

/* fd 等待集上限（per-M）：满了退化成 1ms 轮询（见 pa_vt_wait_fd）。 */
#define VT_POLL_MAX 1024

typedef struct PaVt {
    int64_t magic;
    /* 0.951（并发审计 P1-1）：本 VT 是不是某个 M 的调度器上下文。
       pa_vt_only_root_alive() 必须忽略它 —— 否则 M>1 下 GC 永不运行（见那里）。 */
    int64_t is_sched;
    _Atomic int64_t state;
    _Atomic int finished;   /* 0.901：vthread 收尾（栈退役/rc_dec）已完成，join 必须等它 */
    int64_t id;
    int home_m;              /* 0.856：vthread 钉住的 M（P2 隔离堆前置：不迁移） */
    int64_t scheduler_ref;   /* 调度器持有的一份引用：spawn 到死亡/放弃 */
    void* stack_map;         /* mmap 基址（root 为 NULL，用 OS 主栈） */
    int64_t stack_size;      /* mmap 总长（含 guard page） */
    PaVtCtx ctx;
    /* ASan 纤维切换用的目标栈区间（root 是 OS 主栈，需实测捕获） */
    const void* swap_bottom;
    int64_t swap_size;
    /* 每 vthread 的栈水位全局（切换时 save/load） */
    PyAdamasFrame* frame_top;
    PyAdamasHandler* handler_top;
    int64_t eh_depth;
    /* 0.951（异常审计 P2）：pa_eh_current 改成 PA_MT_TLS 后，vthread 切换
       必须一并保存/恢复 —— 否则被挂起的 vthread 的展开状态会丢。 */
    void* eh_current;
    void** temp_stack;
    int64_t temp_len;
    int64_t temp_cap;
    void* exc_node_top;
    int64_t exc_node_depth;
    PyAdamasExcSave* exc_save_top;
    PyAdamasException* current_exc;
    void* current_exc_inst;
    PyAdamasList* pending_exc_args;
    PyAdamasException* pending_exc;
    /* spawn 载荷与结果 */
    int64_t fn;              /* 包装闭包（owned） */
    PyAdamasException* exc;  /* 逃出的异常（owned，malloc） */
    int64_t joined;
    /* 阻塞链接 */
    struct PaVt* wait_next;  /* chan sendq/recvq、joinq、timers 通用 intrusive 链 */
    int64_t join_target;     /* join 等待期间对目标的一份引用 */
    int64_t chan_value;      /* 阻塞期间寄存的值（heap 种类时 owned） */
    int64_t chan_kind;
    int64_t chan_done;       /* send: 值被取走；recv: 值已送达 */
    int64_t wake_ms;
    int64_t fd_ready;      /* VT_WAIT_FD 就绪位：1 可读 2 可写 */
    int64_t fd_wait_fd;    /* 正在等的 fd（-1 表示未在等） */
    int64_t fd_wait_events;
    /* net 发送侧跨调用合并（rt_net.c，PYADAMAS_NET_SNDBUF）：本 vthread 的
       私有待发缓冲指针（裸 malloc，不是 RC 堆对象）。vthread 钉在 home M 上、
       同一时刻只在一处运行 → 无锁独占；退出/放弃时由 rt_net.c 释放。 */
    void* net_sbuf;
    struct PaVt* joinq;
    struct PaVt* all_next;   /* 全局 VT 链（GC 扫描挂起栈用） */
} PaVt;

typedef struct {
    int64_t magic;
    int64_t elem_kind;       /* 0 标量机器字 / 1 已知堆 / 2 unknown */
    int64_t cap;
    PyAdamasList* buf;       /* owned；FIFO 缓冲（GC 按 LIST 精确扫描） */
    PaVt* sendq;             /* 阻塞的发送者（借用：调度器引用保活） */
    PaVt* recvq;
    /* M>1 并发模式下 send/recv 的等待队列/缓冲需要 per-channel 互斥。 */
    vt_mutex_t lock;
} PaChan;

#define CHAN_LOCK(c) do { if (vt_mt_concurrent) vt_mutex_lock(&(c)->lock); } while (0)
#define CHAN_UNLOCK(c) do { if (vt_mt_concurrent) vt_mutex_unlock(&(c)->lock); } while (0)

/* ── 全局态（全是单线程，零原子） ─────────────────────────────────── */

static PaVt* vt_drain_vt;        /* 退出 drain 的阻塞者（root） */

/* 每个 M（OS 线程）一份调度器状态（0.740）：run queue/timer 链/当前 VT/调度器
   上下文。本轮只有 M0（主线程）在用；结构先拆开，M>1 轮次填线程与锁。 */
typedef struct PaVtM {
    PaVt* current;        /* 该 M 上正在运行的 vthread（NULL = 在调度器里） */
    PaVt* sched;          /* 该 M 的调度器上下文（独立 mmap 栈，libco 式） */
    PyAdamasList* rq;     /* runnable 队列（借用指针，调度器引用保活） */
    PaVt* timers;         /* sleep 中的 VT（intrusive） */
    int id;
    /* netio2：per-M run queue 锁/条件变量。原先所有 M 共享一把 vt_q_lock +
       一个 vt_q_cond，每次 rq_push 都 broadcast 唤醒全部空闲 M（惊群）；
       M 越多空转越贵。现在入队只 signal home M 的条件变量。 */
    vt_mutex_t q_lock;
    vt_cond_t q_cond;
    /* netio2：per-M fd 等待集。原先 vt_poll_* 是全局单例，只在 M0 上 poll，
       而 M>1 时各 worker M 上的 vthread 直接并发地 vt_poll_add/remove 它 ——
       无锁数据竞争（vt_poll_n++ 丢更新、poll 期间数组被改写），实测 pp 8 对
       M=8 首次即挂死。现在等待集归所属 M 独占：只有该 M 的调度器线程读写。 */
    vt_pollfd_t poll_fds[VT_POLL_MAX];
    PaVt* poll_vts[VT_POLL_MAX];
    int poll_n;
    int64_t last_run_ns;   /* 本 M 上次跑完用户 vthread 的时间（spin 启发式） */
    int64_t spin_next_ns;  /* 下次允许空闲 spin 的时间点（自适应退避） */
    int64_t spin_backoff_ns; /* 连续 spin 未命中后的退避量（命中即清零） */
    int64_t spin_hit_ns;   /* netperf4：最近一次 spin 命中的时间（命中后的「保持自旋」窗口） */
    int64_t spin_budget_ns;  /* net4：自适应单次 spin 预算（0 = 未初始化） */
    int64_t wake_ns;       /* 最近 poll 等待的唤醒耗时（只统计短等待样本） */
    int wake_short;        /* 近期「等到了且来得快（<200µs）」的样本数（带衰减） */
    int wake_long;         /* 近期「等到但等了很久」的样本数（带衰减） */
    /* net3：M>1 的 recv 折叠（一次带 SO_RCVTIMEO 的阻塞 recv 代替
       EAGAIN+挂起+重试）。block_recv_next_ns = 折叠超时后的退避时间点。 */
    int64_t block_recv_next_ns;
} PaVtM;

static PaVtM vt_m0 = { .q_lock = VT_MUTEX_INITIALIZER,
                       .q_cond = VT_COND_INITIALIZER };
static _Thread_local PaVtM* vt_tls_m;   /* 非 M0 线程用它自己的 M 状态 */
static PaVtM* vt_this(void) { return vt_tls_m ? vt_tls_m : &vt_m0; }
#define VTM vt_this()
#define vt_current (VTM->current)
#define vt_sched (VTM->sched)
#define vt_rq (VTM->rq)
#define vt_timers (VTM->timers)

/* ── M:N 骨架（0.749，P1.a）：多 OS 线程 + 全局锁；默认 M=1 全路径零变化 ──
   M>1 时本轮只起 worker M（各自建调度器上下文后空转待命），vthread 仍由 M0
   负责；下一轮再把调度循环接上全局锁/共享 run queue。 */
static int vt_nm = 1;                 /* M 数（1 = 现有单线程路径） */
static int vt_m_started;              /* worker 是否已尝试启动 */
static vt_cond_t vt_ready = VT_COND_INITIALIZER;  /* worker 初始化完成 */
static vt_mutex_t vt_ready_lock = VT_MUTEX_INITIALIZER;
static _Atomic int vt_stop;
static int vt_ready_n;
static vt_thread_t vt_worker_tid[8];
static PaVtM vt_worker_m[8];
static int vt_worker_n;
static PaVtM* vt_m_of(int id) { return id <= 0 ? &vt_m0 : &vt_worker_m[id - 1]; }
static void vt_sched_ensure(void);   /* worker 初始化期要用（定义在调度器段） */
static void vt_sched_loop(void);     /* worker 直接跑调度循环（0.763） */
static int vt_spin_budget_us(void);  /* netio5：空闲 spin 预算（定义在 fd 等待段） */

/* ── P1.b（0.763）：M:N 调度骨架（此后多 M 真并发）───────────── */
/* 0.858（P2）：per-M run queue——每个 vthread 只进 home M 的队列（0.856 钉 M 之后），
   各 M 只从自己的队列取，减少全局队列上的扫描/竞争；GC 根表注册每个队列。 */
static PyAdamasList* vt_m_rq[8];
static vt_mutex_t vt_q_lock = VT_MUTEX_INITIALIZER;
static void* vt_mn_roots[8];
static int vt_trace;   /* PYADAMAS_VT_TRACE=1：每个 vthread 恢复时打印执行它的 M id */
static _Atomic int vt_busy;   /* 正在执行用户代码或做死亡收尾的 M 数 */
/* 从登记 timer 到恢复执行，M0 不应直接读 worker 的私有链。 */
static _Atomic int vt_sleeping;
/* 0.899：已从队列弹出但尚未开始执行的 VT 数（drain 判定的窗口期保护）。 */
static _Atomic int vt_inflight;
/* 0.900：退出前静默握手（drain 后 worker 停到调度循环顶部，主 M 再拆堆）。 */
static _Atomic int vt_quiet_req;
static _Atomic int vt_quiet_acked;
/* GIL 已彻底删除。M>1 的唯一形态是「M>1 且 per-M 堆」的并发模式；M=1 保持
   原单线程零锁路径。所有跨 M 的加锁/原子/共享索引路径都以 vt_mt_concurrent 判定。 */
static int vt_mt_concurrent;
/* rt_net.c 热路径直接读的副本（见 rt_internal.h）：与 vt_mt_concurrent 同点置位。 */
int pa_mt_concurrent_flag;
/* 0.903：rq 条目持引用只在 M>1 并发模式启用（幽灵条目需要真并发窗口；M=1 下阻塞方
   在入队前已完成最后一次谓词判定，不存在该窗口，保持原路径零额外开销）。 */
static int vt_rq_refs;

int pa_mt_concurrent_mode(void) { return vt_mt_concurrent; }

int pa_vt_only_root_alive(void);

/* ── 0.906：协作式 GC 抢占（stop-the-world）────────────────────────
   GC 原来只在「除 root 外没有存活 vthread」时才能收集，长时多线程程序会一直
   涨内存。这里改成：主 M 要收集时置 stop_req，worker 在安全点（调度循环顶、
   vt_block、chan send/recv、sleep、join）登记 setjmp 寄存器快照并阻塞等待；
   主 M 等全部 worker 停住后扫描「帧链 + 各自的 jmp_buf 寄存器」，收完释放。
   只在 M>1 并发模式启用；worker 若在纯计算循环里不到安全点，等待超时后放弃
   本次收集（退回旧行为，不会挂死）。 */
static _Atomic int vt_gc_stop_req;
static _Atomic int vt_gc_parked;
static vt_mutex_t vt_gc_park_mu = VT_MUTEX_INITIALIZER;
static vt_cond_t vt_gc_park_cv = VT_COND_INITIALIZER;
static jmp_buf vt_gc_park_regs[8];
static _Atomic int vt_gc_park_valid[8];
static _Thread_local int vt_gc_stop_depth;
static _Thread_local int vt_gc_parked_self;

void pa_vt_gc_safepoint(void) {
    if (!atomic_load_explicit(&vt_gc_stop_req, memory_order_acquire)) return;
    int mid = (VTM && VTM->id > 0 && VTM->id < vt_nm) ? VTM->id : 0;
    if (mid <= 0 || vt_gc_parked_self) return;   /* M0 不能停自己；重入直接放行 */
    if (PA_C_SETJMP(vt_gc_park_regs[mid]) != 0) return;
    vt_gc_parked_self = 1;
    atomic_store_explicit(&vt_gc_park_valid[mid], 1, memory_order_release);
    atomic_fetch_add_explicit(&vt_gc_parked, 1, memory_order_seq_cst);
    vt_mutex_lock(&vt_gc_park_mu);
    while (atomic_load_explicit(&vt_gc_stop_req, memory_order_acquire))
        vt_cond_wait(&vt_gc_park_cv, &vt_gc_park_mu);
    vt_mutex_unlock(&vt_gc_park_mu);
    atomic_store_explicit(&vt_gc_park_valid[mid], 0, memory_order_release);
    atomic_fetch_sub_explicit(&vt_gc_parked, 1, memory_order_seq_cst);
    vt_gc_parked_self = 0;
}

/* 主 M 调用：尝试停住全部 worker（最多 ~100ms）。成功返回 1（stop_req 保持），
   失败返回 0（已撤销请求）。 */
static int vt_gc_preempt_on_cached = -1;
int pa_vt_gc_preempt_enabled(void) {
    if (vt_gc_preempt_on_cached < 0) {
        const char* on = getenv("PYADAMAS_VT_GC_PREEMPT");
        vt_gc_preempt_on_cached = (on && on[0] == '1') ? 1 : 0;
    }
    return vt_gc_preempt_on_cached;
}

static int vt_gc_stop_workers(void) {
    if (vt_worker_n <= 0 || !vt_mt_concurrent) return 1;
    if (!pa_vt_gc_preempt_enabled()) return 0;
    atomic_store_explicit(&vt_gc_stop_req, 1, memory_order_release);
    for (int i = 0; i < 20000; ++i) {
        if (atomic_load_explicit(&vt_gc_parked, memory_order_acquire) >= vt_worker_n) {
            if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gcpreempt] stopped=%d\n", vt_worker_n);
            return 1;
        }

        vt_pause_us50();
    }
    atomic_store_explicit(&vt_gc_stop_req, 0, memory_order_release);
    vt_mutex_lock(&vt_gc_park_mu);
    vt_cond_broadcast(&vt_gc_park_cv);
    vt_mutex_unlock(&vt_gc_park_mu);
    return 0;
}

static void vt_gc_release_workers(void) {
    if (!atomic_load_explicit(&vt_gc_stop_req, memory_order_acquire)) return;
    atomic_store_explicit(&vt_gc_stop_req, 0, memory_order_release);
    vt_mutex_lock(&vt_gc_park_mu);
    vt_cond_broadcast(&vt_gc_park_cv);
    vt_mutex_unlock(&vt_gc_park_mu);
}

/* GC 根扫描回调：扫描所有已停住 worker 的寄存器快照。 */
void pa_vt_gc_scan_parked_regs(void) {
    for (int m = 1; m < vt_nm && m < 8; ++m)
        if (atomic_load_explicit(&vt_gc_park_valid[m], memory_order_acquire))
            pa_gc_scan_regs_range(&vt_gc_park_regs[m], (int64_t)sizeof(jmp_buf));
}

int pa_vt_gc_may_collect(void) {
    if (!vt_mt_concurrent) return 1;
    if (!pa_vt_gc_preempt_enabled())
        return (int)(pa_cur_m == 0 && vt_busy == 0 && pa_vt_only_root_alive());
    if (pa_cur_m != 0 && !pa_gc_remote_collect_active()) { if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gcpreempt] not-main m=%lld\n", (long long)pa_cur_m); return 0; }   /* 只有主 M 做收集 */
    if (vt_gc_stop_depth > 0) { if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gcpreempt] reentry\n"); return 1; }   /* 同线程重入 */
    if (vt_busy == 0 && pa_vt_only_root_alive()) { if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gcpreempt] static\n"); return 1; }   /* 静止路径：无需抢占 */
    if (vt_gc_stop_workers()) { vt_gc_stop_depth = 1; if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gcpreempt] ok workers=%d\n", vt_worker_n); return 1; }
    if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gcpreempt] skip parked=%d/%d\n", (int)atomic_load_explicit(&vt_gc_parked, memory_order_acquire), vt_worker_n);
    return 0;
}
void pa_vt_gc_leave(void) {
    if (vt_gc_stop_depth > 0) { vt_gc_stop_depth = 0; vt_gc_release_workers(); }
}
static PaVt* vt_root_vt;        /* M0 的 root vthread：只能由 M0 执行 */
static PaVt* vt_all;             /* 全部存活 VT（intrusive，GC 扫描入口） */
int pa_vt_only_root_alive(void) {
    /* 0.892：必须等非 root VT **从 vt_all 摘除**（vt_destroy 完成栈退役/dec）后才允许 GC——
       只看 state==DEAD 不够：worker 调度器还在销毁 DEAD VT 时与主 M 的 GC 并发就
       会踩到正在释放的堆对象/栈。

       0.951（并发审计 P1-1）：**必须忽略每 M 的调度器 VT**。vt_sched_ensure() 给
       每个 worker M 都建了一份调度器上下文并挂进 vt_all，而它们活得和进程一样久；
       原判据「vt_all 里只剩 root」因此从 worker 启动起**永远为假** → M>1 下循环 GC
       完全不运行（不是文档说的「忙时推迟」）。实测主线程造 20 万轮环垃圾：
       M=1 RSS 7.0 MB，M=2 RSS 31.6 MB（单调增长，gc_runs=0）。
       调度器 VT 自己不持有用户对象，也从不进入 VT_DEAD，忽略它是安全的。 */
    for (PaVt* v = vt_all; v; v = v->all_next)
        if (v != vt_root_vt && !v->is_sched) return 0;
    return 1;
}
static _Atomic int64_t vt_next_id;
static int64_t vt_next_home;   /* 0.856：spawn 轮转选 M */
static int vt_roots_registered;
static void* vt_roots[3];
static size_t vt_stack_bytes = 256 * 1024;
static int vt_nopool;   /* PYADAMAS_VT_NOPOOL=1：停用栈池复用（诊断 M=8 偶发 stack smashing） */

#define VT_STACK_POOL_MAX 256
typedef struct StackBlock { struct StackBlock* next; void* map; size_t size; } StackBlock;
static StackBlock* vt_stack_pool;
static int vt_stack_pool_count;
/* 0.893：M>1 并发模式下 spawn（M0）与死亡调度器（worker M）会并发操作栈池。 */
static vt_mutex_t vt_pool_lock = VT_MUTEX_INITIALIZER;

/* ── 切换 asm ─────────────────────────────────────────────────────── */

void pa_vt_swap(PaVtCtx* from, PaVtCtx* to);
#if defined(__SANITIZE_ADDRESS__)
/* ASan 纤维切换注解：告诉插桩运行时栈换了，否则 vthread 栈上的
   longjmp/_Unwind 会触发 __asan_handle_no_return 警告（污染 expect 输出），
   且栈毒化记账错乱。非 ASan 构建不存在这两个符号。 */
void __sanitizer_start_switch_fiber(void** fake_stack_save, const void* bottom, size_t size);
void __sanitizer_finish_switch_fiber(void* fake_stack_save, const void** bottom_old, size_t* size_old);
#endif
void pa_vt_body_invoke(PaVt* vt);
void pa_vt_invoke_inner(PaVt* vt);
void pa_vt_exc_landing(void* unwound);
void pa_handler_discard_record(void* p);
void pa_exc_ctx_save(void** top, int64_t* depth);
void pa_exc_ctx_load(void* top, int64_t depth);

#if defined(_WIN32)
__asm__(
    ".text\n"
    ".globl pa_vt_swap\n"
    "pa_vt_swap:\n"
    "\tmovq %rbx, 8(%rcx)\n"
    "\tmovq %rbp, 16(%rcx)\n"
    "\tmovq %rdi, 24(%rcx)\n"
    "\tmovq %rsi, 32(%rcx)\n"
    "\tmovq %r12, 40(%rcx)\n"
    "\tmovq %r13, 48(%rcx)\n"
    "\tmovq %r14, 56(%rcx)\n"
    "\tmovq %r15, 64(%rcx)\n"
    "\tmovups %xmm6, 88(%rcx)\n"
    "\tmovups %xmm7, 104(%rcx)\n"
    "\tmovups %xmm8, 120(%rcx)\n"
    "\tmovups %xmm9, 136(%rcx)\n"
    "\tmovups %xmm10, 152(%rcx)\n"
    "\tmovups %xmm11, 168(%rcx)\n"
    "\tmovups %xmm12, 184(%rcx)\n"
    "\tmovups %xmm13, 200(%rcx)\n"
    "\tmovups %xmm14, 216(%rcx)\n"
    "\tmovups %xmm15, 232(%rcx)\n"
    "\tleaq 8(%rsp), %rax\n"
    "\tmovq %rax, 0(%rcx)\n"
    "\tmovq (%rsp), %rax\n"
    "\tmovq %rax, 72(%rcx)\n"
    "\tmovq 0(%rdx), %rsp\n"
    "\tmovq 8(%rdx), %rbx\n"
    "\tmovq 16(%rdx), %rbp\n"
    "\tmovq 24(%rdx), %rdi\n"
    "\tmovq 32(%rdx), %rsi\n"
    "\tmovq 40(%rdx), %r12\n"
    "\tmovq 48(%rdx), %r13\n"
    "\tmovq 56(%rdx), %r14\n"
    "\tmovq 64(%rdx), %r15\n"
    "\tmovups 88(%rdx), %xmm6\n"
    "\tmovups 104(%rdx), %xmm7\n"
    "\tmovups 120(%rdx), %xmm8\n"
    "\tmovups 136(%rdx), %xmm9\n"
    "\tmovups 152(%rdx), %xmm10\n"
    "\tmovups 168(%rdx), %xmm11\n"
    "\tmovups 184(%rdx), %xmm12\n"
    "\tmovups 200(%rdx), %xmm13\n"
    "\tmovups 216(%rdx), %xmm14\n"
    "\tmovups 232(%rdx), %xmm15\n"
    "\tmovq 80(%rdx), %rcx\n"
    "\tjmp *72(%rdx)\n");

__asm__(
    ".text\n"
    ".globl pa_vt_body_invoke\n"
    "pa_vt_body_invoke:\n"
    "\tsubq $40, %rsp\n"
    "\tcall pa_vt_invoke_inner\n"
    "\taddq $40, %rsp\n"
    "\tret\n");
#else
__asm__(
    ".text\n"
    ".globl pa_vt_swap\n"
    PA_TYPE_FUNC(pa_vt_swap)
    "pa_vt_swap:\n"
    "\t.cfi_startproc\n"
    /* 切换点之后栈不再连续：禁止 traceback/展开跨栈乱走。 */
    "\t.cfi_undefined %rip\n"
    "\tmovq %rsp, 0(%rdi)\n"
    "\tmovq %rbx, 8(%rdi)\n"
    "\tmovq %rbp, 16(%rdi)\n"
    "\tmovq %r12, 24(%rdi)\n"
    "\tmovq %r13, 32(%rdi)\n"
    "\tmovq %r14, 40(%rdi)\n"
    "\tmovq %r15, 48(%rdi)\n"
    /* sp 存「返回地址已弹出」的口径（rsp+8）：恢复用 jmp 而不是 ret，
       不弹栈。存原始 rsp 会让每次恢复后 rsp 低 8 字节，踩坏调用者帧。 */
    "\tleaq 8(%rsp), %rax\n"
    "\tmovq %rax, 0(%rdi)\n"
    "\tmovq (%rsp), %rax\n"      /* 返回地址 = 恢复时的 rip */
    "\tmovq %rax, 56(%rdi)\n"
    "\tmovq 0(%rsi), %rsp\n"
    "\tmovq 8(%rsi), %rbx\n"
    "\tmovq 16(%rsi), %rbp\n"
    "\tmovq 24(%rsi), %r12\n"
    "\tmovq 32(%rsi), %r13\n"
    "\tmovq 40(%rsi), %r14\n"
    "\tmovq 48(%rsi), %r15\n"
    "\tmovq 64(%rsi), %rdi\n"
    "\tjmp *56(%rsi)\n"
    "\t.cfi_endproc\n"
    PA_SIZE_FUNC(pa_vt_swap));

/* 跳板外壳：给 _Unwind 一个 catch-all landing pad（零开销异常路径）。
   setjmp 路径在 pa_vt_invoke_inner 里兜。LSDA 形态与 eh_emit.cpp 一致：
   LPStart omit / TType indirect|pcrel|sdata4 + null 项 / filter=1。
   CIE 还必须按 eh_emit.cpp 的同一形态登记 personality（0x9b + DW.ref 指针槽）：
   只发 .cfi_lsda 不发 .cfi_personality 时，libgcc 把本帧当「没有 personality」，
   phase 1 根本不会在这里记录 handler —— body 里逃出的零开销异常会直接穿到
   _URC_END_OF_STACK，被当成未捕获打印后 exit(1)，join 永远接不到。 */
__asm__(
    ".text\n"
    ".globl pa_vt_body_invoke\n"
    PA_TYPE_FUNC(pa_vt_body_invoke)
    "pa_vt_body_invoke:\n"
    "\t.cfi_startproc\n"
    "\tsubq $8, %rsp\n"
    "\t.cfi_def_cfa_offset 16\n"
    "\t.cfi_personality 0x9b, .Lvt_dwref\n"
    "\t.cfi_lsda 0x1b, .Lvt_lsda\n"
    ".Lvt_body_begin:\n"
    "\tcall pa_vt_invoke_inner\n"
    ".Lvt_body_end:\n"
    "\taddq $8, %rsp\n"
    "\t.cfi_def_cfa_offset 8\n"
    "\tret\n"
    ".Lvt_lp:\n"
    "\tmovq %rax, %rdi\n"
    "\tcall pa_vt_exc_landing\n"
    "\tud2\n"
    "\t.cfi_endproc\n"
    PA_SIZE_FUNC(pa_vt_body_invoke)
    ".section .gcc_except_table,\"a\",@progbits\n"
    ".Lvt_lsda:\n"
    "\t.byte 0xff\n"
    "\t.byte 0x9b\n"
    "\t.uleb128 .Lvt_tt_end - .Lvt_ttype_off\n"
    ".Lvt_ttype_off:\n"
    "\t.byte 0x01\n"
    "\t.uleb128 .Lvt_cs_end - .Lvt_cs_begin\n"
    ".Lvt_cs_begin:\n"
    "\t.uleb128 .Lvt_body_begin - pa_vt_body_invoke\n"
    "\t.uleb128 .Lvt_body_end - .Lvt_body_begin\n"
    "\t.uleb128 .Lvt_lp - pa_vt_body_invoke\n"
    "\t.uleb128 1\n"
    ".Lvt_cs_end:\n"
    "\t.byte 1\n"
    "\t.byte 0\n"
    "\t.balign 4\n"
    "\t.long 0\n"
    ".Lvt_tt_end:\n"
    /* personality 间接指针槽：0x9b（indirect|pcrel|sdata4）要求操作数是
       存放函数地址的槽，不能直接写 pa_personality；与生成代码的
       DW.ref.pa_personality 同形，这里用局部名避免和每个 TU 的自有槽重名。 */
    ".section .data.rel.local,\"aw\",@progbits\n"
    ".align 8\n"
    ".Lvt_dwref:\n"
    "\t.quad pa_personality\n"
    ".text\n");
#endif

/* ── 小工具 ───────────────────────────────────────────────────────── */

static void vt_unwind_handlers(PyAdamasHandler* stop) {
    while (handler_top && handler_top != stop) {
        PyAdamasHandler* d = handler_top;
        handler_top = d->prev;
        pa_handler_discard_record(d);
    }
    handler_top = stop;
}

/* 尾插：chan 等待队列按 FIFO 唤醒（Go 语义）；joinq/timers 顺序无关。 */
static void q_link(PaVt** head, PaVt* v) {
    v->wait_next = NULL;
    PaVt** pp = head;
    while (*pp) pp = &(*pp)->wait_next;
    *pp = v;
}
static void q_unlink(PaVt** head, PaVt* v) {
    PaVt** pp = head;
    while (*pp) {
        if (*pp == v) { *pp = v->wait_next; v->wait_next = NULL; return; }
        pp = &(*pp)->wait_next;
    }
}

/* ── 栈池 ─────────────────────────────────────────────────────────── */

static void vt_stack_underflow(void) {
    panic_c("vthread trampoline returned (stack underflow)");
}

static void vt_pool_cleanup(void) {
    while (vt_stack_pool) {
        StackBlock* b = vt_stack_pool;
        vt_stack_pool = b->next;
        vt_stack_os_free(b->map, b->size);
        free(b);
    }
    vt_stack_pool_count = 0;
}

static void vt_stack_alloc(PaVt* vt) {
    size_t page = 4096;
    size_t total = vt_stack_bytes + page;
    void* m = NULL;
    vt_mutex_lock(&vt_pool_lock);
    StackBlock* pb = (vt_stack_pool && !vt_nopool) ? vt_stack_pool : NULL;
    if (pb) {
        vt_stack_pool = pb->next;
        vt_stack_pool_count--;
        m = pb->map;
        total = pb->size;
    }
    vt_mutex_unlock(&vt_pool_lock);
    if (pb) {
        free(pb);
    } else {
        m = vt_stack_os_alloc(total, page);
    }
    vt->stack_map = m;
    vt->stack_size = (int64_t)total;
    vt->swap_bottom = (const char*)m + page;
    vt->swap_size = (int64_t)(total - page);
    uintptr_t top = ((uintptr_t)m + total) & ~(uintptr_t)15;
    /* 伪造返回地址：跳板永不 ret，真 ret 了说明栈被踩穿。 */
    *(uintptr_t*)(top - 8) = (uintptr_t)vt_stack_underflow;
    vt->ctx.sp = top - 8;               /* 函数入口口径 rsp%16==8 */
    vt->ctx.rip = (uintptr_t)pa_vt_body_invoke;
#if defined(_WIN32)
    vt->ctx.rcx = (uintptr_t)vt;
#else
    vt->ctx.rdi = (uintptr_t)vt;
#endif
}

/* 死亡/放弃时把栈还池。只挂 freelist 不 munmap：单线程下切换完成前
   不会有别的 vthread 复用这块内存，swap 读旧栈是安全的。 */
static void vt_stack_retire(PaVt* vt) {
    if (!vt->stack_map) return;
    void* m = vt->stack_map;
    size_t sz = (size_t)vt->stack_size;
    vt->stack_map = NULL;
    vt->stack_size = 0;
    vt_mutex_lock(&vt_pool_lock);
    if (!vt_nopool && vt_stack_pool_count < VT_STACK_POOL_MAX) {
        StackBlock* b = (StackBlock*)malloc(sizeof(StackBlock));
        if (b) {
            b->map = m; b->size = sz;
            b->next = vt_stack_pool;
            vt_stack_pool = b;
            vt_stack_pool_count++;
            vt_mutex_unlock(&vt_pool_lock);
            return;
        }
    }
    vt_mutex_unlock(&vt_pool_lock);
    vt_stack_os_free(m, sz);
}

/* 切换包装：ASan 下先注解「要去哪个栈」，切回后收尾。save  lives 在
   源栈的 C 帧里，源栈冻结期间一直有效。root/sched 之外的目标栈给出
   guard page 之上的真实区间。 */
static void vt_do_swap(PaVtCtx* from, PaVtCtx* to, PaVt* to_vt) {
#if defined(__SANITIZE_ADDRESS__)
    void* save = NULL;
    __sanitizer_start_switch_fiber(&save, to_vt->swap_bottom, (size_t)to_vt->swap_size);
    pa_vt_swap(from, to);
    __sanitizer_finish_switch_fiber(save, NULL, NULL);
#else
    (void)to_vt;
    pa_vt_swap(from, to);
#endif
}

/* ── 栈水位全局的 save/load ───────────────────────────────────────── */

static void vt_save_globals(PaVt* vt) {
    vt->frame_top = pa_frame_top;
    vt->handler_top = handler_top;
    vt->eh_depth = pa_eh_depth;
    vt->eh_current = pa_eh_current;
    vt->temp_stack = temp_stack;
    vt->temp_len = temp_len;
    vt->temp_cap = temp_cap;
    pa_exc_ctx_save(&vt->exc_node_top, &vt->exc_node_depth);
    vt->exc_save_top = exc_save_top;
    vt->current_exc = current_exc;
    vt->current_exc_inst = current_exc_inst;
    vt->pending_exc_args = pending_exc_args;
    vt->pending_exc = pending_exc;
}

static void vt_load_globals(PaVt* vt) {
    pa_frame_top = vt->frame_top;
    handler_top = vt->handler_top;
    pa_eh_depth = (int)vt->eh_depth;
    pa_eh_current = vt->eh_current;
    temp_stack = vt->temp_stack;
    temp_len = vt->temp_len;
    temp_cap = vt->temp_cap;
    pa_exc_ctx_load(vt->exc_node_top, vt->exc_node_depth);
    exc_save_top = vt->exc_save_top;
    current_exc = vt->current_exc;
    current_exc_inst = vt->current_exc_inst;
    pending_exc_args = vt->pending_exc_args;
    pending_exc = vt->pending_exc;
}

/* ── 调度器 ───────────────────────────────────────────────────────── */

void vt_destroy(void* p);

static void* vt_worker_main(void* arg) {
    PaVtM* m = (PaVtM*)arg;
    vt_tls_m = m;
    pa_cur_m = m->id;  /* 0.865：堆归属统计用 */
    vt_sched_ensure();          /* 每 M 一份调度器上下文（并入 vt_all） */
    vt_mutex_lock(&vt_ready_lock);
    vt_ready_n++;
    vt_cond_signal(&vt_ready);
    vt_mutex_unlock(&vt_ready_lock);
    vt_sched_loop();            /* 无全局互斥锁，多 M 直接并发跑调度循环 */
    return NULL;
}

/* M>1：起 N-1 个 worker 并等它们初始化完成（worker 空转待命；本轮不由它们
   执行 vthread，只验证线程模型/上下文创建，为下一轮调度接入做准备）。 */
static void vt_m_start_workers(int n) {
    vt_worker_n = n - 1;
    if (vt_worker_n > 7) vt_worker_n = 7;
    for (int i = 0; i < vt_worker_n; ++i) {
        vt_worker_m[i].id = i + 1;
        vt_mutex_init(&vt_worker_m[i].q_lock);
        vt_cond_init(&vt_worker_m[i].q_cond);
        if (vt_thread_create(&vt_worker_tid[i], vt_worker_main, &vt_worker_m[i]) != 0) {
            vt_worker_n = i;
            break;
        }
    }
    vt_mutex_lock(&vt_ready_lock);
    while (vt_ready_n < vt_worker_n) vt_cond_wait(&vt_ready, &vt_ready_lock);
    vt_mutex_unlock(&vt_ready_lock);
}

static void vt_ensure(void) {
    if (!vt_roots_registered) {
        /* 先登记根再分配（loop_ensure 同款教训）：根表登记槽地址，
           之后每次赋值立刻对 GC 可见。 */
        vt_roots[0] = (void*)&vt_current;
        vt_roots[1] = (void*)&vt_rq;
        vt_roots[2] = (void*)&vt_all;
        pa_gc_add_roots(vt_roots, 3);
        vt_roots_registered = 1;
        { const char* np = getenv("PYADAMAS_VT_NOPOOL"); if (np && np[0] != 0 && np[0] != 0x30) vt_nopool = 1; }
        const char* sk = getenv("PYADAMAS_VT_STACK_KB");
        if (sk) {
            long v = atol(sk);
            if (v >= 16 && v <= 65536) vt_stack_bytes = (size_t)v * 1024;
        }
        atexit(vt_pool_cleanup);
    }
    if (!vt_rq) vt_rq = pa_list_new(8, 1);
    if (!vt_current) {
        /* root vthread：主流程本身，用 OS 主栈，没有 mmap 栈。 */
        PaVt* root = (PaVt*)rc_alloc((int64_t)sizeof(PaVt), vt_destroy, NULL, PYADAMAS_RC_OBJ_VT);
        root->magic = PA_VT_MAGIC;
        root->state = VT_RUNNING;
        root->scheduler_ref = 1;
#if defined(__linux__)
        /* root 用 OS 主栈：捕获真实区间给 ASan 纤维注解。传 NULL 会把
           ASan 的主栈记录清零，root 栈上 longjmp 时触发 no_return 警告。 */
        pthread_attr_t attr;
        if (pthread_getattr_np(pthread_self(), &attr) == 0) {
            void* lo = NULL; size_t sz = 0;
            if (pthread_attr_getstack(&attr, &lo, &sz) == 0) {
                root->swap_bottom = lo;
                root->swap_size = (int64_t)sz;
            }
            pthread_attr_destroy(&attr);
        }
#endif
        vt_current = root;
        vt_root_vt = root;
        root->home_m = 0;
        root->all_next = vt_all;
        vt_all = root;
    }
    if (!vt_m_started) {
        vt_m_started = 1;
        const char* ms = getenv("PYADAMAS_VT_M");
        int n = ms ? atoi(ms) : 1;
        if (n < 1) n = 1;
        if (n > 8) n = 8;
        vt_nm = n;
#if defined(__SANITIZE_ADDRESS__)
        /* ASan 纤维注解只覆盖 M0 的「切换入口」；worker 直接从 pthread 栈进调度循环时，
           __sanitizer_finish_switch_fiber 会报 "finishing a fiber switch that has not started"。
           在补齐 worker 栈的 ASan 注解前，ASan 构建强制 M=1（语义与默认一致）。 */
        if (vt_nm > 1) vt_nm = 1;
#endif
        /* M>1 的唯一受支持形态是「M>1 + per-M 堆」并发模式
           （语义契约：跨 M 不共享可变堆对象，只传标量/标量 channel；违反属于数据
           竞争，同 C/Go 的 race 语义）。显式 PYADAMAS_HEAP_PER_M=0 与 M>1 组合会
           退化成无锁并发 + 共享堆，直接拒绝而不是静默 UB。 */
        if (vt_nm > 1 && !pa_heap_per_m_mode())
            panic_c("PYADAMAS_VT_M>1 requires per-M heap (PYADAMAS_HEAP_PER_M=0 is incompatible)");
        vt_mt_concurrent = (vt_nm > 1 && pa_heap_per_m_mode()) ? 1 : 0;
        pa_mt_concurrent_flag = vt_mt_concurrent;
        if (vt_mt_concurrent) pa_rc_atomic_enabled = 1;   /* 共享对象 RC 原子化 */
        if (vt_mt_concurrent) pa_rc_mode_refresh();       /* 同步四开关合并快判位 */
        /* 0.903：rq 条目引用只在 M>1 并发模式启用（见 rq_entry_inc；放在 ASan
           强制 M=1 之后，保证 ASan 口径下也不启用）。 */
        vt_rq_refs = vt_mt_concurrent;
        if (vt_nm > 1) (void)vt_spin_budget_us();   /* M0 先读环境变量，worker 不再竞争惰性初始化 */
        { const char* tr = getenv("PYADAMAS_VT_TRACE"); if (tr && tr[0] != 0 && tr[0] != 0x30) vt_trace = 1; }
        if (vt_nm > 1) {
            for (int mi = 0; mi < n; ++mi) {
                vt_m_rq[mi] = pa_list_new(8, 1);
                vt_mn_roots[mi] = (void*)&vt_m_rq[mi];
            }
            pa_gc_add_roots(vt_mn_roots, (int64_t)n);
            vt_m_start_workers(n);
        }
    }
}

static void vt_block(int reason);

#define rq_push(v) rq_push_at((v), __LINE__)

/* ── 0.903：run-queue 条目持一份引用 ────────────────────────────────
   唤醒方「置谓词 + rq_push」与阻塞方「vt_woken 判定 + 换出」之间存在窗口：
   阻塞方在唤醒方入队之前就看到谓词并返回继续运行/死亡，队列里于是留下指向
   已醒/已死 VT 的「幽灵条目」。旧实现条目只借指针不持引用，VT 在条目被消费
   前就可能被释放；PaVt 内存被下一次 spawn 复用时，条目会「变成」另一个 VT
   的指针（home_m 与所在队列不符），调度器于是在错误的 M 上 resume 它——
   两个 M 跑同一个 vthread/栈 → PC=0、stack smashing、channel 互斥假象、
   挂死。现在入队 inc、消费（resume 前/丢弃）dec：条目存活期间 VT 对象不会
   被释放，幽灵条目最坏只是一次无害的「空唤醒」（重查谓词后再次阻塞）。
   条目引用在 resume 开始前释放：此刻 VT 由自己的 scheduler_ref 保证存活。
   只在 M>1 并发模式启用：幽灵条目要求唤醒方与阻塞方**真正并发**执行；M=1 下
   阻塞方在入队前已完成最后一次谓词判定，不存在该窗口，保持原路径零额外开销。 */
static inline void rq_entry_inc(PaVt* v) { if (vt_rq_refs) pa_rc_inc(v); }
static inline void rq_entry_dec(PaVt* v) { if (vt_rq_refs) pa_rc_dec(v); }

static int64_t rq_len(void) {
    if (vt_nm <= 1) return vt_rq ? vt_rq->len : 0;
    int64_t n = 0;
    /* per-M 锁逐个读（不嵌套，避免锁序问题；只用于 drain/诊断判定）。 */
    for (int mi = 0; mi < vt_nm; ++mi) {
        PaVtM* m = vt_m_of(mi);
        vt_mutex_lock(&m->q_lock);
        if (vt_m_rq[mi]) n += vt_m_rq[mi]->len;
        vt_mutex_unlock(&m->q_lock);
    }
    return n;
}
static void rq_push_at(PaVt* v, int line) {
    if (vt_nm <= 1) { pa_list_append(vt_rq, (int64_t)v, 1); return; }
    int home = v->home_m < vt_nm ? v->home_m : 0;
    PaVtM* hm = vt_m_of(home);
    vt_mutex_lock(&hm->q_lock);
    PyAdamasList* q = vt_m_rq[home];
    for (int64_t k = 0; k < q->len; ++k) {
        if (q->data[k] == (int64_t)v) {
            /* 幂等入队：同一 VT 已在队列则不再重复 push（重复入队会导致同一 vthread 被两个 M
               同时/先后 resume，实测产生 dead-vthread-resumed、channel 数据竞争与栈踩踏）。
               根因仍在查；这里先消除「重复入队 → 双重 resume」这条放大路径。 */
            if (getenv("PYADAMAS_VT_RQCHECK"))
                fprintf(stderr, "[rq-dup] line=%d vt=%lld state=%lld\n", line, (long long)v->id, (long long)v->state);
            vt_mutex_unlock(&hm->q_lock);
            return;
        }
    }
    rq_entry_inc(v);   /* 条目持引用：见上方说明 */
    pa_list_append(q, (int64_t)v, 1);
    /* 只叫醒 home M（该队列唯一的消费者），不再 broadcast 全部空闲 M。 */
    vt_cond_signal(&hm->q_cond);
    vt_mutex_unlock(&hm->q_lock);
}
static PaVt* rq_pop(void) {
    if (vt_nm <= 1) {
        if (!vt_rq || vt_rq->len == 0) return NULL;
        return (PaVt*)(uintptr_t)list_take_at(vt_rq, 0);
    }
    /* 0.858：只看自己的 per-M 队列（vthread 钉 M，队列即 home M）。
       0.903：返回的条目自带一份引用（rq_entry_inc），由调用方在 resume 前/丢弃时
       rq_entry_dec。 */
    PyAdamasList* q = vt_m_rq[VTM->id];
    vt_mutex_lock(&VTM->q_lock);
    PaVt* v = (q && q->len > 0) ? (PaVt*)(uintptr_t)list_take_at(q, 0) : NULL;
    if (v) atomic_fetch_add_explicit(&vt_inflight, 1, memory_order_seq_cst);
    vt_mutex_unlock(&VTM->q_lock);
    return v;
}
/* 被唤醒的 vthread 可能已被 wake 方 rq_push；它自己的 vt_block 循环经
   woken 检查直接返回时必须把自己从队列摘掉，否则留下幽灵条目，之后被
   rq_pop 出来「resume 正在运行/阻塞的自己」→ 自切换踩栈。 */
static void rq_discard(PaVt* v) {
    PyAdamasList* q = vt_nm <= 1 ? vt_rq : vt_m_rq[v->home_m < vt_nm ? v->home_m : 0];
    if (!q) return;
    PaVtM* hm = vt_m_of(v->home_m < vt_nm ? v->home_m : 0);
    if (vt_nm > 1) vt_mutex_lock(&hm->q_lock);
    int found = 0;
    for (int64_t i = 0; i < q->len; ++i)
        if (q->data[i] == (int64_t)v) { list_take_at(q, i); found = 1; break; }
    if (vt_nm > 1) vt_mutex_unlock(&hm->q_lock);
    /* 0.903：摘掉的条目同时归还它持有的引用（dec 放锁外：可能级联销毁 VT）。 */
    if (found) rq_entry_dec(v);
}

/* ── fd 就绪等待（0.736）：事件驱动让出，替代 net 的 1ms 轮询 ──
   netio2：等待集**按 M 私有**（PaVtM.poll_*），只有该 M 的调度器线程
   （也就是发起等待的 vthread 所在的 OS 线程）访问，零锁。原先全局单例在
   M>1 下被多个 worker M 并发读写（vt_poll_n++ 丢更新 / poll 期间数组被改），
   是 M=8 网络并发挂死/段错误的根因。上限 1024：满了退化成 1ms 轮询。 */

static int vt_poll_add(int64_t fd, short events, PaVt* self) {
    PaVtM* m = VTM;
    if (m->poll_n >= VT_POLL_MAX) return -1;
    int i = m->poll_n++;
    m->poll_fds[i].fd = (vt_fd_t)fd;
    m->poll_fds[i].events = events;
    m->poll_fds[i].revents = 0;
    m->poll_vts[i] = self;
    return i;
}

static void vt_poll_remove_at(int i) {
    PaVtM* m = VTM;
    int last = --m->poll_n;
    m->poll_fds[i] = m->poll_fds[last];
    m->poll_vts[i] = m->poll_vts[last];
}

/* poll 一次 fd 集合；就绪的 vthread 标 fd_ready 并推入 rq。 */
static int vt_poll_ready(int wait_ms) {
    PaVtM* m = VTM;
    if (m->poll_n == 0) return 0;
    int64_t t0 = (vt_nm > 1 && wait_ms != 0) ? vt_now_ns() : 0;
    int rc = vt_poll(m->poll_fds, m->poll_n, wait_ms);
    if (t0 && rc > 0) {
        /* 只把「短等待」算进唤醒开销：长等待（等对端 1ms 才来数据）是负载本身，
           不代表唤醒贵；用它决定要不要 spin 会误判。 */
        int64_t d = vt_now_ns() - t0;
        if (d < 200000) {
            m->wake_ns = m->wake_ns == 0 ? d : (m->wake_ns * 7 + d) / 8;
            m->wake_short++;
        } else {
            m->wake_long++;
        }
        if (m->wake_short + m->wake_long > 64) {
            m->wake_short >>= 1;
            m->wake_long >>= 1;
        }
    }
    if (rc <= 0) return 0;
    int woke = 0;
    for (int i = 0; i < m->poll_n;) {
        short re = m->poll_fds[i].revents;
        if (re == 0) { ++i; continue; }
        PaVt* v = m->poll_vts[i];
        short want = m->poll_fds[i].events;
        int64_t mask = 0;
        if (re & (POLLIN | POLLHUP | POLLERR | POLLNVAL)) {
            if (want & POLLIN) mask |= 1;
        }
        if (re & POLLOUT) {
            if (want & POLLOUT) mask |= 2;
        }
        if (mask == 0) mask = (want & POLLIN) ? 1 : 2;
        v->fd_ready = mask;
        v->fd_wait_fd = -1;
        vt_poll_remove_at(i);
        rq_push(v);
        ++woke;
    }
    return woke;
}

/* 把 revents 归一成调用方的 events 位（1=可读 2=可写）。 */
static inline int64_t vt_poll_mask(short revents, short ev) {
    int64_t m = 0;
    if ((revents & (POLLIN | POLLHUP | POLLERR | POLLNVAL)) && (ev & POLLIN)) m |= 1;
    if ((revents & POLLOUT) && (ev & POLLOUT)) m |= 2;
    return m;
}

/* 调度器内挂起等 fd（仅调度器线程访问 poll 集）。
   precheck=1：先 poll(0) 探一次（pa_vt_wait_fd 的调用方可能已经就绪）；
   precheck=0：调用方刚拿到 EAGAIN，直接挂进集合（省一次系统调用）。 */
static int64_t vt_wait_fd_sched(int64_t fd, short ev, int64_t events, int precheck) {
    vt_pollfd_t one;
    one.fd = (vt_fd_t)fd;
    one.events = ev;
    one.revents = 0;
    if (precheck && vt_poll(&one, 1, 0) > 0) {
        int64_t m = vt_poll_mask(one.revents, ev);
        if (m) return m;
    }
    PaVt* self = vt_current;
    if (vt_poll_add(fd, ev, self) < 0) {
        /* 集合满：退化成 1ms 轮询（正确性优先）。 */
        while (vt_poll(&one, 1, 0) <= 0) pa_vt_sleep(1);
        return vt_poll_mask(one.revents, ev);
    }
    self->fd_ready = 0;
    self->fd_wait_fd = fd;
    self->fd_wait_events = events;
    vt_block(VT_WAIT_FD);
    self->fd_wait_fd = -1;
    return self->fd_ready;
}

int64_t pa_vt_wait_fd(int64_t fd, int64_t events, int64_t timeout_ms) {
    short ev = 0;
    if (events & 1) ev |= POLLIN;
    if (events & 2) ev |= POLLOUT;
    if (ev == 0) return 0;
    if (!vt_current || timeout_ms >= 0) {
        /* 没有 vthread，或有限超时：直接 poll（有限超时由 net 的 1ms 轮询循环兜底）。 */
        vt_pollfd_t one;
        one.fd = (vt_fd_t)fd;
        one.events = ev;
        one.revents = 0;
        int rc = vt_poll(&one, 1, timeout_ms < 0 ? -1 : (int)timeout_ms);
        if (rc <= 0) return 0;
        return vt_poll_mask(one.revents, ev);
    }
    return vt_wait_fd_sched(fd, ev, events, 1);
}

/* 0.952（netio）：调用方已确知 fd 未就绪（阻塞 fd 上刚拿到 EAGAIN），跳过 poll(0)
   预检直接挂进调度器 poll 集 —— 省一次系统调用。只给 rt_net.c 快速 IO 路径用。 */
int64_t pa_vt_wait_fd_nowait(int64_t fd, int64_t events) {
    short ev = 0;
    if (events & 1) ev |= POLLIN;
    if (events & 2) ev |= POLLOUT;
    if (ev == 0) return 0;
    if (!vt_current) {
        /* 防御：没有 vthread 时退化成阻塞 poll（rt_net 只在 vt_active 时来）。 */
        vt_pollfd_t one;
        one.fd = (vt_fd_t)fd;
        one.events = ev;
        one.revents = 0;
        int rc;
        do { rc = vt_poll(&one, 1, -1); } while (rc < 0 && vt_poll_eintr());
        if (rc <= 0) return 0;
        return vt_poll_mask(one.revents, ev);
    }
    return vt_wait_fd_sched(fd, ev, events, 0);
}

/* ── net3：M>1 的 recv 折叠（阻塞 recv + SO_RCVTIMEO）就绪判定 ─────────
   rt_net.c 在「同一 fd 上次 recv 进来时缓冲为空、且读缓冲从未被填满过」时，把
   「MSG_DONTWAIT recv(EAGAIN) → 挂进调度器 poll 集 → poll → 重试 recv」这条
   3 次系统调用的路径折成一次带超时的阻塞 recv（内核直接唤醒）。C 的阻塞
   pthread 版本就是 1 次 syscall，M>1 的 ping-pong/短请求路径因此能省 2 次。
   代价：本 M 在内核里最多阻塞 timeout（rt_net.c 侧 SO_RCVTIMEO=250µs），期间
   本 M 不跑别的 vthread。所以只在这些条件下允许（任一不满足回退调度器等待）：
     * M>1 并发模式（M=1 阻塞会挡住全部 vthread，绝不折叠）；
     * 本 M 没有定时器（sleep 到期处理会被推迟）、没有待跑 vthread、
       **没有其它 fd 等待者**（poll_n==0：有的话它们会被这次内核阻塞饿住——
       这是本判定的关键一条，也是 pp-8p/32p M=8 这类「每 M 多个 vthread」
       场景不折叠的原因）；
     * 没有 GC 抢占/静默请求（会把 ack 推迟最多一个 timeout）；
     * 近期 fd 等待以「短等待」为主（长等待型负载折叠不会更快，只会占住 M）；
     * 上次折叠超时后 5ms 内不再尝试（稀疏/突发负载自适应退避）。
   被推迟的跨 M 入队/GC ack 上界 = SO_RCVTIMEO（250µs），比空闲 M 现有的
   poll(2ms) 上界更小。 */
int pa_vt_block_recv_ok(void) {
    if (!vt_current || vt_nm <= 1 || !vt_mt_concurrent) return 0;
    PaVtM* m = VTM;
    if (vt_stop) return 0;
    if (m->timers) return 0;
    if (m->poll_n > 0) return 0;
    if (atomic_load_explicit(&vt_quiet_req, memory_order_acquire)) return 0;
    if (atomic_load_explicit(&vt_gc_stop_req, memory_order_acquire)) return 0;
    if (m->block_recv_next_ns > vt_now_ns()) return 0;
    if (m->wake_short < 8 || m->wake_short <= m->wake_long) return 0;
    int id = m->id;
    if (id >= 0 && id < vt_nm && vt_m_rq[id] &&
        __atomic_load_n(&vt_m_rq[id]->len, __ATOMIC_RELAXED) > 0) return 0;
    return 1;
}

/* 折叠的阻塞 recv 超时（timeout 内没有数据）：5ms 内不再折叠本 M，并把这次
   计进「长等待」样本（wake_short/wake_long 衰减计数由 vt_poll_ready 维护）。 */
void pa_vt_block_recv_timeout(void) {
    PaVtM* m = VTM;
    m->block_recv_next_ns = vt_now_ns() + 5000000;
    m->wake_long++;
}

/* ── netio5：空闲 spin（降低 M>1 的跨核唤醒延迟）────────────────────
   M>1 时 vthread 阻塞在 fd 上后，它所在的 M 会进 poll 睡觉；对端 M 执行 send
   到本 M 看到就绪之间隔着一次内核唤醒 + 调度（共享机器上还有降频/浅 C-state）。
   单对 ping-pong 实测 M=2 比 M=1 慢 2–3×，大头就是这次「睡下去再被叫醒」。
   本函数在「本 M 队列空 + 有 fd 等待 + 刚跑过用户代码（400µs 内）」时，用本 M
   的 fd 等待集 poll(0) 空转一小段（默认 25µs）：对端通常在这段时间内把数据推
   到 fd 上，于是不必进内核睡眠，唤醒延迟从「调度唤醒」降到「下一次 poll(0)」。
   稀疏/突发型负载（每次 spin 都等不到数据）会按 25µs→50µs→…→1ms 退避，避免
   把 CPU 烧在必然的等待上；一旦命中立即清零退避——延迟敏感期持续自旋。
   只影响 M>1：M=1 没有跨核唤醒，走原路径（行为逐字节不变）。
   PYADAMAS_VT_SPIN=0 关闭；=N 改单次预算（µs，0..10000）。
 M>1 一律是并发模式，spin 按上述预算默认启用（的「非并发模式自动关
   spin」门槛已随串行路径一并删除）。 */
#define VT_SPIN_WINDOW_NS 400000LL
#define VT_SPIN_BACKOFF_MAX_NS 1000000LL
/* 睡眠唤醒开销低于该阈值时，空转（poll 系统调用 + 占 CPU）比睡下去更贵 —— 不 spin。
   安静机器上 socketpair 唤醒 2–4µs、共享机器/UDP 唤醒 15–30µs；用实测值自适应。 */
#define VT_SPIN_MIN_WAKE_NS 12000LL
static int vt_spin_us = -1;

static int vt_spin_budget_us(void) {
    if (vt_spin_us >= 0) return vt_spin_us;
    const char* v = getenv("PYADAMAS_VT_SPIN");
    long x = 25;
    if (v) {
        if (v[0] == '0' && v[1] == 0) x = 0;
        else {
            char* end = NULL;
            long y = strtol(v, &end, 10);
            x = (end && *end == 0 && y >= 0 && y <= 10000) ? y : 25;
        }
    }
    vt_spin_us = (int)x;
    return vt_spin_us;
}

/* netperf4：spin 命中后的保持窗口（ns）。=0 回退旧判据。 */
static int vt_spin_hit_keep_ns(void) {
    static int v = -1;
    if (v < 0) {
        const char* e = getenv("PYADAMAS_VT_SPIN_HIT");
        v = (e && e[0] == '0' && e[1] == 0) ? 0 : 200000;
    }
    return v;
}

/* net4（PYADAMAS_VT_SPIN_ADAPT，默认开；=0 回退固定预算）：
   空闲 spin 的单次预算自适应 —— 基准 = PYADAMAS_VT_SPIN（默认 25µs），连续
   命中倍增、整段落空减半（上下界 [基准, 200µs]）。依据：M>1 的跨核唤醒延迟
   在共享机器上可达 5–20µs，固定 25µs 的预算常常刚好差一点就睡下去，随后要
   付一次内核唤醒；命中型负载（pp/fanin 这类「对端马上回包」形态）一旦连续
   命中就把预算拉到 200µs，把整串握手留在用户态。稀疏/长等待负载（每次预算
   都落空）迅速减半回基准，不长期烧 CPU。纯启发式，只影响 M>1 空闲等待的
   长度；M=1 不经过本路径（行为逐字节不变）。 */
#define VT_SPIN_ADAPT_CAP_NS 200000LL
static int vt_spin_adapt_on(void) {
    static int v = -1;
    if (v < 0) {
        const char* e = getenv("PYADAMAS_VT_SPIN_ADAPT");
        v = !(e && e[0] == '0' && e[1] == 0);
    }
    return v;
}
/* 本 M 当前的单次预算（首次用基准值；自适应由 vt_spin_idle 的命中/落空调整）。 */
static int64_t vt_spin_budget_ns(PaVtM* m) {
    int64_t base = (int64_t)vt_spin_budget_us() * 1000;
    if (m->spin_budget_ns <= 0) m->spin_budget_ns = base;
    return m->spin_budget_ns;
}

#if defined(__x86_64__) || defined(__i386__)
#define VT_CPU_RELAX() __builtin_ia32_pause()
#else
#define VT_CPU_RELAX() ((void)0)
#endif

/* net6（PYADAMAS_NET_SPINREAD，默认开；=0 回退）：
   M>1 空闲 spin 的「预读」路径 —— 本 M 的 fd 等待集里若全部是 POLLIN 等待者、
   且都正在 rt_net.c 的 wait-first 等待（登记了 vthread token），就在 spin 里
   直接让 rt_net.c 对这些 fd 做 MSG_DONTWAIT recv：成功即数据进读取缓冲、等待者
   只做 memcpy，省掉「poll(0) 探就绪 → resume → vthread 自己 recv」里的 poll
   系统调用（pp/pp-8p 每消息 syscall 3→2，与 C 的阻塞 send/recv 同量级）。
   部分等待者不能预读（POLLOUT / 非 net fd / 不在 wait-first）时整轮回落 poll(0)
 ——避免为可预读的那部分多付一次 recv 探测，行为与完全一致。
   返回：>0 = 已把就绪等待者推入本 M 队列（spin 命中）；0 = 有不能预读的等待者，
   调用方回落 poll(0)；-1 = 全部可预读但当前都 EAGAIN（本轮不必 poll）。 */
static int vt_net_spinread_on(void) {
    static int v = -1;
    if (v < 0) {
        const char* e = getenv("PYADAMAS_NET_SPINREAD");
        v = !(e && e[0] == '0' && e[1] == 0);
    }
    return v;
}
static int vt_spin_prefill(void) {
    PaVtM* m = VTM;
    /* 等待集超过 2 个时不做预读：poll(0) 一次能查全部 fd，而预读每个 fd 一次
       recv，pp-32p M=8（每 M 8 个等待者）实测回退 5–8%。 */
    if (m->poll_n == 0 || m->poll_n > 2) return 0;
    /* 第一遍只做廉价资格判定（不读内核）：有任何一个不能预读就整体回落 poll，
       避免「部分可预读」时每轮多付一次 recv 探测。 */
    for (int i = 0; i < m->poll_n; ++i) {
        if (!(m->poll_fds[i].events & POLLIN)) return 0;
        if (!pa_net_spin_prefillable((int64_t)m->poll_fds[i].fd,
                                     (int64_t)(uintptr_t)m->poll_vts[i]))
            return 0;
    }
    /* 第二遍：逐个真预读。任一成功 → 标就绪/摘出等待集/入队（与 vt_poll_ready
       的唤醒记账一致）；EAGAIN → 继续看下一个；不可预读/错误 → 回落 poll。 */
    for (int i = 0; i < m->poll_n;) {
        PaVt* v = m->poll_vts[i];
        int r = pa_net_spin_prefill((int64_t)m->poll_fds[i].fd, (int64_t)(uintptr_t)v);
        if (r > 0) {
            v->fd_ready = 1;
            v->fd_wait_fd = -1;
            vt_poll_remove_at(i);
            rq_push(v);
            return 1;
        }
        if (r < 0) { ++i; continue; }
        return 0;
    }
    return -1;
}

/* 返回 1 = 已把至少一个就绪 fd 的 vthread 推入本 M 的队列。 */
static int vt_spin_idle(void) {
    PaVtM* m = VTM;
    int us = vt_spin_budget_us();
    if (us <= 0) return 0;
    const int64_t spin_base_ns = (int64_t)us * 1000;
    const int64_t spin_budget_ns = vt_spin_budget_ns(m);
    int64_t now = vt_now_ns();
    if (m->spin_next_ns > now) return 0;          /* 退避中 */
    if (m->wake_ns < VT_SPIN_MIN_WAKE_NS) return 0;   /* 睡下去很便宜：不值得空转 */
    if (m->poll_n == 0) return 0;   /* 只有在等 fd 时才空转；队列入队由 cond 唤醒 */
    /* 多数 fd 等待都是长等待（数据要 0.1～1ms 后才来）：空转 25µs 必然落空，纯烧 CPU。
       短等待占多数（ping-pong/流水收包）才说明「对端很快会来」。 */
    /* netperf4：spin 命中后的短窗口内忽略「长等待占多数」门控。
       稳态 ping-pong 里 wake_short/wake_long 的衰减计数偶尔会翻到「长等待占多数」
       而把 spin 关掉，随后每次握手都要睡下去再被内核叫醒（M=8 pp-1p 实测
       spin 关掉后慢 2.4×）；一旦某一轮 spin 命中了数据已经到了，接下来 200µs
       内的等待大概率也是「对端马上就来」，保持自旋把这一串握手留在用户态。
       PYADAMAS_VT_SPIN_HIT=0 回退（只按原 wake_short/wake_long 判据）。 */
    if (m->wake_short <= m->wake_long &&
        !(vt_spin_hit_keep_ns() && m->spin_hit_ns &&
          now - m->spin_hit_ns < vt_spin_hit_keep_ns()))
        return 0;
    if (m->last_run_ns == 0 || now - m->last_run_ns > VT_SPIN_WINDOW_NS) return 0;
    int64_t deadline = now + spin_budget_ns;
    do {
        int hit = 0;
        if (__builtin_expect(vt_net_spinread_on(), 1)) {
            /* net6：先试「直接预读」——对 wait-first 等待集，一次成功的 recv
               兼作就绪探测，省掉一次 poll(0)（见 rt_net.c pa_net_spin_prefill）。 */
            int r = vt_spin_prefill();
            if (r > 0) hit = 1;
            else if (r == 0) hit = vt_poll_ready(0) > 0;
        } else {
            hit = vt_poll_ready(0) > 0;
        }
        if (hit) {
            m->spin_backoff_ns = 0;           /* 命中：延迟敏感期，保持自旋 */
            m->spin_hit_ns = vt_now_ns();     /* netperf4：记录命中，开启保持窗口 */
            if (vt_spin_adapt_on()) {         /* net4：命中 → 预算倍增 */
                int64_t nb = spin_budget_ns * 2;
                if (nb > VT_SPIN_ADAPT_CAP_NS) nb = VT_SPIN_ADAPT_CAP_NS;
                if (nb < spin_base_ns) nb = spin_base_ns;
                m->spin_budget_ns = nb;
            }
            return 1;
        }
        /* poll(0)/预读 recv 都是系统调用（~0.3µs）：查一次后用 pause 空转一小段
           再查，把「命中前浪费的系统调用」压到 1/4 左右，检测延迟仍 <1µs。 */
        for (int i = 0; i < 24; ++i) VT_CPU_RELAX();
    } while (vt_now_ns() < deadline);
    if (vt_spin_adapt_on()) {   /* net4：整段落空 → 预算减半回基准，别长期烧 CPU */
        int64_t nb = spin_budget_ns / 2;
        if (nb < spin_base_ns) nb = spin_base_ns;
        m->spin_budget_ns = nb;
    }
    /* 一整个预算都没等到数据：指数退避，避免把 CPU 烧在必然的等待上。 */
    int64_t bo = m->spin_backoff_ns ? m->spin_backoff_ns * 2 : 25000;
    if (bo > VT_SPIN_BACKOFF_MAX_NS) bo = VT_SPIN_BACKOFF_MAX_NS;
    m->spin_backoff_ns = bo;
    m->spin_next_ns = vt_now_ns() + bo;
    return 0;
}

static int vt_woken(PaVt* self, int reason) {
    switch (reason) {
        case VT_WAIT_JOIN: {
            PaVt* t = (PaVt*)(uintptr_t)self->join_target;
            return atomic_load_explicit(&t->finished, memory_order_acquire) != 0;
        }
        case VT_WAIT_SEND:
        case VT_WAIT_RECV: return self->chan_done != 0;
        case VT_WAIT_SLEEP: return vt_now_ms() >= self->wake_ms;
        case VT_WAIT_DRAIN:
            return !rq_len() && !vt_inflight && !vt_busy && !vt_sleeping && !vt_timers;
        case VT_WAIT_FD: return self->fd_ready != 0;
        default: return 1;
    }
}

/* 0.903：rq 条目消费前校验（幽灵条目防御）。
   返回 0 = 可 resume；1 = 已死条目（正常丢弃）；-1 = 损坏条目（拒绝 resume）。
   队列条目现在持引用，正常情况不会损坏；这里是最后一道防线：宁可少跑一个
   条目（会在下一次唤醒/调度里补上），也不能把已退役栈/已复用内存当上下文。 */
static int vt_rq_entry_sane(PaVt* v, int popped) {
    if (__builtin_expect(v->magic != PA_VT_MAGIC, 0)) return -1;
    if (v->state == VT_DEAD) return 1;
    if (__builtin_expect(v->state < VT_RUNNABLE || v->state > VT_BLOCKED, 0)) return -1;
    if (__builtin_expect(v->scheduler_ref != 1, 0)) return -1;
    if (popped && __builtin_expect(v->home_m != VTM->id, 0)) return -1;
    if (__builtin_expect(v->ctx.rip == 0, 0)) return -1;
    if (!v->stack_map) return v == vt_root_vt ? 0 : -1;
    {
        uintptr_t lo = (uintptr_t)v->stack_map + 4096;
        uintptr_t hi = (uintptr_t)v->stack_map + (uintptr_t)v->stack_size;
        if (__builtin_expect(v->ctx.sp < lo || v->ctx.sp > hi - 8, 0)) return -1;
    }
    return 0;
}

/* 专用调度器循环（libco 式）：所有 vthread 阻塞/死亡都切回这一个上下文，
   不存在「resume 者各自的调度循环」——那样会形成循环 ret 链，vthread 死亡
   后链上残留指向死栈的 ret，再切换就踩空（先验第一版实测踩过的坑）。
   调度器跑在自己的 mmap 栈上，纯 C，无 pyadamas 帧；第一次阻塞时懒创建，
   之后永远冻结在 pa_vt_swap 里等下一次切换，不会递归增长。 */
static void vt_sched_loop(void) {
#if defined(__SANITIZE_ADDRESS__)
    __sanitizer_finish_switch_fiber(NULL, NULL, NULL);   /* 新生栈首次进入 */
#endif
    for (;;) {
        if (vt_mt_concurrent) pa_vt_gc_safepoint();
        if (vt_nm > 1 && VTM != &vt_m0 && atomic_load_explicit(&vt_quiet_req, memory_order_acquire)) {
            atomic_fetch_add_explicit(&vt_quiet_acked, 1, memory_order_seq_cst);
            if (getenv("PYADAMAS_VT_DEBUG_MT")) fprintf(stderr, "[mt] ack M=%d\n", VTM->id);
            while (atomic_load_explicit(&vt_quiet_req, memory_order_acquire)) vt_cpu_yield();
            atomic_fetch_sub_explicit(&vt_quiet_acked, 1, memory_order_seq_cst);
        }
        if (vt_nm > 1 && vt_stop) {
            /* 调度器栈顶伪造了返回哨兵：直接 return 会 ret 进去并 panic；worker 退出改用 vt_thread_exit（M0 不会走到这里）。 */
            vt_thread_exit();
        }
        PaVt* next = rq_pop();
        int was_popped = (next != NULL);   /* 0.899：inflight 只对真正弹出的 VT 计数 */
        int have_entry_ref = (vt_rq_refs && was_popped);   /* 0.903：条目持有的引用 */
        if (!next && vt_nm > 1) {
            /* M>1 空闲：定时器→短睡；M0 有 fd 等待→短 poll；否则 2ms 轮询。 */
            /* netio5：有 fd 等待者且刚活动过 → 先空转一小段等对端把数据推过来，
               命中则不必进内核睡眠（省一次唤醒延迟）。定时器待处理时不做，避免
               推迟 timer 到期。 */
            if (!vt_timers && vt_spin_idle()) continue;
            if (vt_timers) {
                int64_t now = vt_now_ms(), earliest = INT64_MAX;
                for (PaVt* t = vt_timers; t; t = t->wait_next)
                    if (t->wake_ms < earliest) earliest = t->wake_ms;
                int64_t w = earliest > now ? earliest - now : 0;
                /* 0.905：不能只 nanosleep 到最早的 timer —— 别的 M 可能在这期间
                   rq_push 新 vthread 到本 M 的队列（spawn/唤醒），nanosleep 期间
                   收不到唤醒，要等 timer 到期才处理，表现为「同一 M 上
                   第 2 个 sleep vthread 被推迟一整轮」（n=4/M=2 实测 120ms）。
                   改成在本 M 条件变量上带 deadline 等待：新工作入队立刻唤醒。 */
                if (w > 0) {
                    vt_mutex_lock(&VTM->q_lock);
                    PyAdamasList* own = (VTM->id >= 0 && VTM->id < vt_nm) ? vt_m_rq[VTM->id] : NULL;
                    if (!vt_stop && (!own || own->len == 0))
                        vt_cond_timedwait_ms(&VTM->q_cond, &VTM->q_lock, w);
                    vt_mutex_unlock(&VTM->q_lock);
                }
            } else if (VTM->poll_n > 0) {
                /* netio2：每个 M 只 poll 自己登记的 fd（等待集已按 M 私有），
                   不再由 M0 代轮询全部 M 的等待者。 */
                vt_poll_ready(2);
            } else {
                /* 0.858：per-M 队列后，push 只会唤醒 home M；空闲 M 若只靠 2ms 轮询，
                   唤醒延迟最多 2ms（mn_skeleton 实测 2.0s → 7.7s）。改成在全局队列条件变量上
                   带 2ms 超时等待：rq_push 的 broadcast 会立刻叫醒对应 M。 */
                vt_mutex_lock(&VTM->q_lock);
                PyAdamasList* own = (VTM->id >= 0 && VTM->id < vt_nm) ? vt_m_rq[VTM->id] : NULL;
                if (!vt_stop && (!own || own->len == 0))
                    vt_cond_timedwait_ms(&VTM->q_cond, &VTM->q_lock, 2);
                vt_mutex_unlock(&VTM->q_lock);
            }
            int64_t now = vt_now_ms();
            PaVt** pp = &vt_timers;
            while (*pp) {
                if ((*pp)->wake_ms <= now) { PaVt* t = *pp; *pp = t->wait_next; t->wait_next = NULL; rq_push(t); }
                else pp = &(*pp)->wait_next;
            }
            if (VTM == &vt_m0 && vt_drain_vt && vt_woken(vt_drain_vt, VT_WAIT_DRAIN)) {
                /* drain 完成：直接 resume 阻塞的 root（不入队），落到下方 resume 路径。 */
                next = vt_drain_vt;
                vt_drain_vt = NULL;
                was_popped = 0;
                have_entry_ref = 0;   /* drain 直接 resume，不来自队列 */
            } else {
                continue;
            }
        }
        if (!next) {
            if (vt_timers || VTM->poll_n > 0) {
                int64_t wait_ms = -1;
                int64_t now = vt_now_ms();
                if (vt_timers) {
                    int64_t earliest = INT64_MAX;
                    for (PaVt* t = vt_timers; t; t = t->wait_next)
                        if (t->wake_ms < earliest) earliest = t->wake_ms;
                    wait_ms = earliest > now ? earliest - now : 0;
                }
                if (VTM->poll_n > 0 && wait_ms != 0) vt_poll_ready(wait_ms < 0 ? -1 : (int)wait_ms);
                now = vt_now_ms();
                PaVt** pp = &vt_timers;
                while (*pp) {
                    PaVt* t = *pp;
                    if (t->wake_ms <= now) {
                        *pp = t->wait_next;
                        t->wait_next = NULL;
                        rq_push(t);
                    } else {
                        pp = &t->wait_next;
                    }
                }
                continue;
            }
            if (vt_drain_vt && rq_len() == 0) {
                /* drain 完成：直接 resume 阻塞者（不入队，避免幽灵条目）。 */
                next = vt_drain_vt;
                vt_drain_vt = NULL;
                was_popped = 0;
            } else {
                panic_c("deadlock: all vthreads are blocked");
            }
        }
        // 0.899/0.903：队列里可能残留已死 VT 的条目（wake/dead 交叉窗口）或损坏
        // 条目；丢弃而不是 resume，并归还条目持有的引用。
        {
            int sane = vt_rq_entry_sane(next, was_popped);
            if (sane != 0) {
                if (__builtin_expect(sane < 0, 0) && getenv("PYADAMAS_VT_RQCHECK"))
                    fprintf(stderr, "[rq-bad] M=%d vt=%lld state=%lld magic=%llx home=%d "
                                    "sched_ref=%lld map=%p size=%lld sp=%p rip=%p popped=%d\n",
                            VTM->id, (long long)next->id, (long long)next->state,
                            (unsigned long long)next->magic, next->home_m,
                            (long long)next->scheduler_ref, next->stack_map,
                            (long long)next->stack_size, (void*)next->ctx.sp,
                            (void*)next->ctx.rip, was_popped);
                if (have_entry_ref) { pa_rc_dec(next); have_entry_ref = 0; }
                if (vt_nm > 1 && was_popped) atomic_fetch_sub_explicit(&vt_inflight, 1, memory_order_seq_cst);
                continue;
            }
        }
        /* 条目引用到此为止：resume 开始后 VT 由自己的 scheduler_ref 保活。 */
        if (have_entry_ref) { pa_rc_dec(next); have_entry_ref = 0; }
        if (vt_trace) fprintf(stderr, "[vt] M%d run vt%lld home=%d\n", VTM->id, (long long)next->id, next->home_m);
        next->state = VT_RUNNING;
        vt_current = next;
        vt_save_globals(vt_sched);
        vt_load_globals(next);
        /* 先记 busy 后交还 inflight，避免 drain 穿过两个计数都为零的窗口。 */
        int busy = vt_nm > 1 && next != vt_root_vt;
        if (busy) atomic_fetch_add_explicit(&vt_busy, 1, memory_order_seq_cst);
        if (vt_nm > 1 && was_popped) atomic_fetch_sub_explicit(&vt_inflight, 1, memory_order_seq_cst);
        vt_do_swap(&vt_sched->ctx, &next->ctx, next);
        if (vt_nm > 1) VTM->last_run_ns = vt_now_ns();   /* 空闲 spin 的「刚活动过」判定 */
        /* next 阻塞/死亡切回这里：全局水位已由切换方恢复成 sched 的。 */
        if (next->state == VT_DEAD) {
            /* 还栈 + 释放调度器引用都在调度器栈上做：池满 munmap 与
               dec 级联（可能跑用户代码）都不能在将死的栈上执行。 */
            vt_stack_retire(next);
            next->scheduler_ref = 0;
            /* 0.901：join 等待的是「收尾完成」而不是「state==DEAD」，
               否则 join 返回时 worker 可能还在销毁该 VT 的闭包/共享对象。 */
            atomic_store_explicit(&next->finished, 1, memory_order_seq_cst);
            /* 收尾完成后唤醒 join 等待者（逐个摘出再 rq_push，避免嵌套锁自死锁）。 */
            for (;;) {
                vt_mutex_lock(&vt_q_lock);
                PaVt* w = next->joinq;
                if (w) { next->joinq = w->wait_next; w->wait_next = NULL; }
                vt_mutex_unlock(&vt_q_lock);
                if (!w) break;
                rq_push(w);
            }
            pa_rc_dec(next);
        }
        if (busy) atomic_fetch_sub_explicit(&vt_busy, 1, memory_order_seq_cst);
    }
}

static void vt_sched_ensure(void) {
    if (vt_sched) return;
    PaVt* s = (PaVt*)rc_alloc((int64_t)sizeof(PaVt), vt_destroy, NULL, PYADAMAS_RC_OBJ_VT);
    s->magic = PA_VT_MAGIC;
    s->is_sched = 1;
    s->state = VT_RUNNING;
    s->scheduler_ref = 1;
    pa_gc_pin(s);
    vt_stack_alloc(s);
    s->ctx.rip = (uintptr_t)vt_sched_loop;   /* 覆盖跳板入口：直接进调度循环 */
    /* 0.897：多个 worker M 同时首次建调度器上下文，vt_all 插入需加锁。 */
    vt_mutex_lock(&vt_q_lock);
    s->all_next = vt_all;
    vt_all = s;
    vt_mutex_unlock(&vt_q_lock);
    vt_sched = s;
    pa_gc_unpin(s);
}

static void vt_block(int reason) {
    if (vt_mt_concurrent) pa_vt_gc_safepoint();
    /* 挂起前尽力冲刷 net 发送缓冲（非阻塞一次尝试；M=1 才有非空缓冲）。 */
    pa_net_sbuf_on_vt_block();
    PaVt* self = vt_current;
    self->state = VT_BLOCKED;
    if (reason == VT_WAIT_DRAIN) vt_drain_vt = self;
    vt_sched_ensure();
    for (;;) {
        if (vt_woken(self, reason)) {
            if (reason == VT_WAIT_SLEEP) q_unlink(&vt_timers, self);
            rq_discard(self);
            self->state = VT_RUNNING;
            return;
        }
        vt_current = vt_sched;
        vt_save_globals(self);
        vt_load_globals(vt_sched);
        vt_do_swap(&self->ctx, &vt_sched->ctx, vt_sched);
        /* 调度器 resume 了 self：全局水位已由 sched 的 resume 路径恢复。 */
    }
}

/* ── 跳板 ─────────────────────────────────────────────────────────── */

/* 死亡收尾：在将死 vthread 自己的栈上执行，切回 resume 者后不再回来。 */
static void vt_finish(PaVt* self, PyAdamasException* esc) {
    self->exc = esc;
    self->state = VT_DEAD;
    /* 0.901：join 等待者不再在死亡瞬间唤醒——调度器在「收尾完成(finished)」后
       统一摘出并 rq_push（否则 join 见到 finished=0 会重新阻塞而无人再唤醒）。 */
    if (temp_len != 0) pa_rc_cleanup(0);
    /* 帧链/handler 链随栈退役作废：先清掉，GC 不会扫死栈。
       **栈不在这里还**：池满时 vt_stack_retire 会 munmap，而此刻还
       跑在自己的栈上（10k 规模实测踩空）。还栈推迟到调度器循环里做。 */
    self->frame_top = NULL;
    self->handler_top = NULL;
    vt_save_globals(self);
    vt_load_globals(vt_sched);
    vt_current = vt_sched;
    vt_do_swap(&self->ctx, &vt_sched->ctx, vt_sched);
    panic_c("vt_finish: dead vthread resumed");
}

/* setjmp 兜底 + 正常调用。零开销异常从 body 逃出时 _Unwind 穿过本函数
   （无 LSDA），落在 pa_vt_body_invoke 的 catch-all LP。 */
void pa_vt_invoke_inner(PaVt* vt) {
#if defined(__SANITIZE_ADDRESS__)
    __sanitizer_finish_switch_fiber(NULL, NULL, NULL);   /* 新生栈首次进入 */
#endif
    PyAdamasHandler h;
    h.prev = handler_top;
    h.mark = pa_rc_mark();
    h.eh_depth_at_push = 0;   /* 新栈不继承调度者的 EH 深度 */
    h.frame = pa_frame_top;
    h.suspend_owner = NULL;
    h.heap_alloc = 0;
    handler_top = &h;
    int64_t exc_depth0 = pa_exc_depth();
    int saved_eh = pa_eh_depth;
    pa_eh_depth = 0;
    PyAdamasException* esc = NULL;
    if (PA_SETJMP(h.env) != 0) {
        /* exc_longjmp 已按 h.frame 释放 body 帧槽；这里归还 handler 记录。 */
        vt_unwind_handlers(h.prev);
        esc = pending_exc;
        pending_exc = NULL;
        pa_rc_cleanup(h.mark);
        pa_exc_unwind(exc_depth0);
    } else {
        pa_call1((void*)(uintptr_t)vt->fn, 0);
        /* body 正常返回：退出前把该 vthread 遗留的 net 发送缓冲阻塞发完
           （退出的 vthread 不会再有机会冲刷；错误按 send_all 语义上报给 join）。 */
        pa_net_sbuf_on_vt_exit();
        handler_top = h.prev;
        pa_exc_unwind(exc_depth0);
        pa_rc_cleanup(h.mark);
    }
    pa_eh_depth = saved_eh;
    vt_finish(vt, esc);
}

/* 零开销路径的 catch-all landing pad（pa_vt_body_invoke 的 LSDA 指到这里）。
   personality 的方案 G 钩子已在安装 LP 前释放 body 帧记录。 */
void pa_vt_exc_landing(void* unwound) {
    PaVt* vt = vt_current;
    /* _Unwind 已弹出 pa_vt_invoke_inner；其栈上兜底 h 已失效。新栈没有
       外层 handler，不能再沿旧链 discard（栈空间已被 landing 复用）。 */
    handler_top = NULL;
    pa_eh_depth = 0;
    (void)pa_eh_landing(unwound);
    pa_eh_done();
    pa_rc_cleanup(0);
    pa_exc_unwind(0);
    if (current_exc_inst) { pa_rc_dec(current_exc_inst); current_exc_inst = NULL; }
    if (pending_exc_args) { pa_rc_dec(pending_exc_args); pending_exc_args = NULL; }
    /* 异常退出：发完遗留的 net 发送缓冲，但错误只丢弃（栈上已无异常处理者）。 */
    pa_net_sbuf_on_vt_exit_noraise();
    PyAdamasException* esc = pending_exc;
    pending_exc = NULL;
    vt_finish(vt, esc);
}

/* ── spawn / join / sleep ─────────────────────────────────────────── */

/* 0.862（P2 隔离模式）：编译期检查（0.860）只认静态类型，unknown 实参挡不住。
   运行期在 spawn 时再查一遍：闭包 cell 里捕获的实参如果还是堆值（且不是 channel /
   vthread 句柄这类跨 M 共享句柄），直接抛 RuntimeError。cell 是单元素 list，
   闭包 payload 布局 [code, n_caps, cell0..] 与 pa_closure_new 一致。 */
static int vt_isolate_on(void) {
    static int on = -1;
    if (on < 0) on = getenv("PYADAMAS_VT_ISOLATE") ? 1 : 0;
    return on;
}

static void vt_isolate_check_caps(int64_t fn) {
    if (!vt_isolate_on()) return;
    PyAdamasRc* hdr = (PyAdamasRc*)(uintptr_t)fn - 1;
    if (hdr->kind != PYADAMAS_RC_CLOSURE) return;
    int64_t* c = (int64_t*)(uintptr_t)fn;
    int64_t ncap = c[1];
    if (ncap < 0 || ncap > 64) return; /* 异常形状：交给调用方/运行时其它检查 */
    for (int64_t i = 0; i < ncap; ++i) {
        PyAdamasList* cell = (PyAdamasList*)(uintptr_t)c[2 + i];
        if (!cell || cell->len < 1) continue;
        int64_t v = cell->data[0];
        if (!pa_unknown_is_heap(v)) continue;
        PyAdamasRc* vh = (PyAdamasRc*)(uintptr_t)v - 1;
        if (vh->kind == PYADAMAS_RC_OBJ_CHAN || vh->kind == PYADAMAS_RC_OBJ_VT) continue;
        pa_raise_c("RuntimeError",
                   "go 的实参含堆值（P2 隔离模式只允许标量、channel 与 vthread 句柄）");
    }
}

void* pa_vt_spawn(int64_t fn) {
    vt_isolate_check_caps(fn);
    vt_ensure();
    PaVt* vt = (PaVt*)rc_alloc((int64_t)sizeof(PaVt), vt_destroy, NULL, PYADAMAS_RC_OBJ_VT);
    vt->magic = PA_VT_MAGIC;
    vt->state = VT_RUNNABLE;
    vt->id = atomic_fetch_add_explicit(&vt_next_id, 1, memory_order_seq_cst) + 1;
    vt->home_m = (int)(vt_next_home++ % (vt_nm > 0 ? vt_nm : 1));
    vt->fn = fn;                 /* 调用方把闭包引用转移进来（temp_take） */
    pa_gc_pin(vt);
    vt_stack_alloc(vt);
    vt->scheduler_ref = 1;
    pa_rc_inc(vt);               /* 调度器引用：spawn → 死亡/放弃 */
    vt_mutex_lock(&vt_q_lock);
    vt->all_next = vt_all;
    vt_all = vt;
    vt_mutex_unlock(&vt_q_lock);
    rq_push(vt);
    pa_gc_unpin(vt);
    return vt;                   /* rc=1 的那份归调用方（handle） */
}

static PaVt* vt_check(int64_t h, const char* what) {
    if (!pa_unknown_is_heap(h)) pa_raise_c("TypeError", what);
    PyAdamasRc* hdr = (PyAdamasRc*)(uintptr_t)h - 1;
    if (hdr->kind != PYADAMAS_RC_OBJ_VT || ((PaVt*)(uintptr_t)h)->magic != PA_VT_MAGIC)
        pa_raise_c("TypeError", what);
    return (PaVt*)(uintptr_t)h;
}

void pa_vt_join(int64_t h) {
    if (vt_mt_concurrent) pa_vt_gc_safepoint();
    PaVt* vt = vt_check(h, "join() expects a vthread handle");
    vt->joined = 1;
    int blocked = 0;
    if (!atomic_load_explicit(&vt->finished, memory_order_acquire)) {
        PaVt* self = vt_current;
        if (self == vt) pa_raise_c("RuntimeError", "cannot join the current vthread");
        pa_rc_inc(vt);           /* 等待期间保活目标 */
        self->join_target = (int64_t)vt;
        /* 0.901：finished 与入队必须在同一把锁下判定，否则目标收尾的唤醒循环
           可能已经结束（错过本等待者）→ join 永久挂起。 */
        vt_mutex_lock(&vt_q_lock);
        int done = atomic_load_explicit(&vt->finished, memory_order_acquire) != 0;
        if (!done) q_link(&vt->joinq, self);
        vt_mutex_unlock(&vt_q_lock);
        if (done) {
            pa_rc_dec(vt);   /* 等待引用不再需要 */
        } else {
            vt_block(VT_WAIT_JOIN);
            self->join_target = 0;
            blocked = 1;
        }
    }
    /* 先克隆再释放等待引用：dec 可能触发 vt_destroy 释放 exc 本体。 */
    PyAdamasException* e = vt->exc ? exc_clone(vt->exc) : NULL;
    if (blocked) pa_rc_dec(vt);
    if (e) {
        exc_free(pending_exc);
        pending_exc = e;
        exc_longjmp();
    }
}

int64_t pa_vt_active(void) { return vt_current ? 1 : 0; }

/* net6：当前 vthread 的身份 token（= PaVt* 指针值；无 vthread 上下文返回 0）。
   rt_net.c 的 wait-first 挂起前用它登记 per-fd owner，spin 预读时用同一个值校验
   「这个 fd 上等着的确实是本 M 这个等待者」。 */
int64_t pa_vt_current_token(void) { return (int64_t)(uintptr_t)vt_current; }

/* rt_net.c 用：本 vthread 的 net 发送缓冲归属槽（没有 vthread 上下文返回 NULL）。 */
void** pa_vt_net_sbuf_slot(void) {
    return vt_current ? &vt_current->net_sbuf : NULL;
}

void pa_vt_sleep(int64_t ms) {
    if (ms < 0) pa_raise_c("ValueError", "sleep length must be non-negative");
    if (!vt_current) {
        /* 还没有任何 vthread：退化成普通 nanosleep，不引入调度器。 */
        vt_nanosleep_ms(ms);
        return;
    }
    if (ms == 0) return;
    if (vt_mt_concurrent) pa_vt_gc_safepoint();
    PaVt* self = vt_current;
    self->wake_ms = vt_now_ms() + ms;
    if (vt_nm > 1) atomic_fetch_add_explicit(&vt_sleeping, 1, memory_order_seq_cst);
    q_link(&vt_timers, self);
    vt_block(VT_WAIT_SLEEP);
    if (vt_nm > 1) atomic_fetch_sub_explicit(&vt_sleeping, 1, memory_order_seq_cst);
}

/* ── channel ──────────────────────────────────────────────────────── */

void chan_destroy(void* p) {
    PaChan* c = (PaChan*)p;
    if (vt_mt_concurrent) vt_mutex_lock(&c->lock);
    /* 通道被丢弃时还阻塞在上面的 vthread 永远等不到对端（退出时按
       放弃处理）。先把寄存的发送值释放掉，避免重复释放。 */
    for (PaVt* v = c->sendq; v; v = v->wait_next) {
        if (v->chan_kind) pa_rc_dec_unknown(v->chan_value);
        v->chan_value = 0;
        v->chan_kind = 0;
    }
    if (c->buf) pa_rc_dec(c->buf);
    if (vt_mt_concurrent) vt_mutex_unlock(&c->lock);
    vt_mutex_destroy(&c->lock);
}

static PaChan* chan_check(void* cp, const char* what) {
    if (!cp || !pa_unknown_is_heap((int64_t)cp)) pa_raise_c("TypeError", what);
    PyAdamasRc* hdr = (PyAdamasRc*)cp - 1;
    if (hdr->kind != PYADAMAS_RC_OBJ_CHAN || ((PaChan*)cp)->magic != PA_CHAN_MAGIC)
        pa_raise_c("TypeError", what);
    return (PaChan*)cp;
}

void* pa_chan_new(int64_t kind, int64_t cap) {
    if (kind < 0 || kind > 2) kind = 2;
    if (cap < 0) pa_raise_c("ValueError", "channel capacity must be non-negative");
    vt_ensure();
    PaChan* c = (PaChan*)rc_alloc((int64_t)sizeof(PaChan), chan_destroy, NULL,
                                  PYADAMAS_RC_OBJ_CHAN);
    c->magic = PA_CHAN_MAGIC;
    vt_mutex_init(&c->lock);
    c->elem_kind = kind;
    c->cap = cap;
    pa_gc_pin(c);
    /* 缓冲用 PyAdamasList：GC 按 LIST 精确扫描，所有权语义现成。
       0 容量也建空表（统一路径，FIFO take_at(0) 在先验规模下够用）。 */
    c->buf = pa_list_new(cap > 0 && cap < 8 ? cap : 8, kind == 0 ? 0 : 2);
    pa_gc_unpin(c);
    return c;
}

static int chan_heap_hint(PaChan* c) { return (int)c->elem_kind; }

/* send 接管 heap 种类值的一份引用（调用方 retain 后转入）。 */
void pa_chan_send(void* cp, int64_t v) {
    if (vt_mt_concurrent) pa_vt_gc_safepoint();
    pa_gc_insert_barrier(v);   /* 插入屏障：chan 缓冲/寄存值标灰（0.330） */
    PaChan* c = chan_check(cp, "send() expects a channel");
    CHAN_LOCK(c);
    if (c->recvq) {
        /* 直接交给第一个等待的接收者：引用转移，发送者不阻塞。 */
        PaVt* r = c->recvq;
        c->recvq = r->wait_next;
        r->wait_next = NULL;
        r->chan_value = v;
        r->chan_kind = c->elem_kind;
        r->chan_done = 1;
        rq_push(r);
        CHAN_UNLOCK(c);
        return;
    }
    if (c->buf->len < c->cap) {
        pa_list_append(c->buf, v, chan_heap_hint(c));
        CHAN_UNLOCK(c);
        return;
    }
    /* 满/无缓冲且无接收者：寄存值并阻塞。值挂在 VT payload 上，
       GC 的 OBJ 保守扫描可见。 */
    PaVt* self = vt_current;
    self->chan_value = v;
    self->chan_kind = c->elem_kind;
    self->chan_done = 0;
    q_link(&c->sendq, self);
    CHAN_UNLOCK(c);
    vt_block(VT_WAIT_SEND);
}

/* recv 返回一份 owned 引用（heap 种类）/裸机器字（标量）。 */
int64_t pa_chan_recv(void* cp) {
    if (vt_mt_concurrent) pa_vt_gc_safepoint();
    PaChan* c = chan_check(cp, "recv() expects a channel");
    CHAN_LOCK(c);
    if (c->buf->len > 0) {
        int64_t v = list_take_at(c->buf, 0);
        if (c->sendq) {
            /* 腾出位置：把第一个等待发送者的寄存值搬进缓冲。 */
            PaVt* s = c->sendq;
            c->sendq = s->wait_next;
            s->wait_next = NULL;
            int64_t sv = s->chan_value;
            s->chan_value = 0;
            s->chan_kind = 0;
            s->chan_done = 1;
            pa_list_append(c->buf, sv, chan_heap_hint(c));
            rq_push(s);
        }
        CHAN_UNLOCK(c);
        return v;
    }
    if (c->sendq) {
        PaVt* s = c->sendq;
        c->sendq = s->wait_next;
        s->wait_next = NULL;
        int64_t v = s->chan_value;
        s->chan_value = 0;
        s->chan_kind = 0;
        s->chan_done = 1;
        rq_push(s);
        CHAN_UNLOCK(c);
        return v;
    }
    PaVt* self = vt_current;
    self->chan_value = 0;
    self->chan_kind = 0;
    self->chan_done = 0;
    q_link(&c->recvq, self);
    CHAN_UNLOCK(c);
    vt_block(VT_WAIT_RECV);
    int64_t v = self->chan_value;
    self->chan_value = 0;
    self->chan_kind = 0;
    return v;
}

void pa_chan_send_f(void* cp, double d) {
    int64_t w;
    memcpy(&w, &d, 8);
    pa_chan_send(cp, w);
}

double pa_chan_recv_f(void* cp) {
    int64_t w = pa_chan_recv(cp);
    double d;
    memcpy(&d, &w, 8);
    return d;
}

/* ── GC 跨栈扫描 ──────────────────────────────────────────────────── */

/* gc_collect 的根扫描阶段调用（rt_core.c）。运行栈走既有路径；这里补
   挂起栈：帧链精确扫描（scan_mask）+ 每 vthread temp 栈。callee-saved
   寄存器/fn/寄存值在 VT payload 里，OBJ 保守扫描已覆盖；VT 之间经
   all_next 保守互钉，生命周期仍由 RC（调度器引用 + handle）管理。 */
void pa_vt_gc_scan(void) {
    for (PaVt* vt = vt_all; vt; vt = vt->all_next) {
        if (vt == vt_current || vt->state == VT_DEAD) continue;
        if (vt->frame_top) pa_gc_scan_frames_from(vt->frame_top);
        for (int64_t i = 0; i < vt->temp_len; ++i)
            pa_gc_mark_word((uintptr_t)vt->temp_stack[i]);
    }
}

/* ── 退出收尾 ─────────────────────────────────────────────────────── */

/* 放弃一个永久阻塞的 vthread：释放它持有的所有权状态，还栈。
   在 root 栈上执行，dec 级联有 sane 上下文。 */
static void vt_abandon(PaVt* vt) {
    for (PyAdamasHandler* h = vt->handler_top; h; h = h->prev)
        pa_handler_discard_record(h);
    vt->handler_top = NULL;
    for (int64_t i = 0; i < vt->temp_len; ++i)
        if (vt->temp_stack[i]) pa_rc_dec(vt->temp_stack[i]);
    vt->temp_len = 0;
    if (vt->chan_kind) pa_rc_dec_unknown(vt->chan_value);
    vt->chan_value = 0;
    vt->chan_kind = 0;
    if (vt->join_target) {
        pa_rc_dec((void*)(uintptr_t)vt->join_target);
        vt->join_target = 0;
    }
    /* 异常上下文：临时装上它的再 unwind 到 0，然后恢复 root 的。 */
    void* save_node = NULL; int64_t save_depth = 0;
    pa_exc_ctx_save(&save_node, &save_depth);
    PyAdamasExcSave* save_s = exc_save_top;
    PyAdamasException* save_cur = current_exc;
    void* save_inst = current_exc_inst;
    PyAdamasList* save_args = pending_exc_args;
    PyAdamasException* save_pend = pending_exc;
    pa_exc_ctx_load(vt->exc_node_top, vt->exc_node_depth);
    exc_save_top = vt->exc_save_top;
    current_exc = vt->current_exc;
    current_exc_inst = vt->current_exc_inst;
    pending_exc_args = vt->pending_exc_args;
    pending_exc = vt->pending_exc;
    pa_exc_unwind(0);
    if (current_exc_inst) pa_rc_dec(current_exc_inst);
    if (pending_exc_args) pa_rc_dec(pending_exc_args);
    exc_free(pending_exc);
    pa_exc_ctx_load(save_node, save_depth);
    exc_save_top = save_s;
    current_exc = save_cur;
    current_exc_inst = save_inst;
    pending_exc_args = save_args;
    pending_exc = save_pend;
    vt->frame_top = NULL;
    /* 被放弃的 vthread 可能还有未冲刷的 net 发送缓冲（它在 fd 等待上永久
       阻塞）：尽力推给内核后释放，避免泄漏/被对端永久等待。 */
    pa_net_sbuf_vt_dispose(&vt->net_sbuf);
    vt->state = VT_DEAD;
    vt_stack_retire(vt);
    vt->scheduler_ref = 0;
    atomic_store_explicit(&vt->finished, 1, memory_order_seq_cst);
    pa_rc_dec(vt);
}

/* 入口退出时调用（release_globals 之前）：把剩余 vthread 跑完（drain），
   打印未 join 的死亡异常，放弃永久阻塞者。与 Go 的「main 返回即杀」不同：
   先验取确定性 drain，方便 expect 钉输出（文档写明）。 */
/* netio2：把信号发给每个 M 自己的条件变量（原先是对全局 vt_q_cond broadcast，
   现在没有全局 cond 了）。用于静默握手/退出唤醒。 */
static void vt_wake_all_ms(void) {
    for (int i = 0; i <= vt_worker_n && i < 8; ++i) {
        PaVtM* m = vt_m_of(i);
        vt_mutex_lock(&m->q_lock);
        vt_cond_broadcast(&m->q_cond);
        vt_mutex_unlock(&m->q_lock);
    }
}

/* Workers must acknowledge quiescence before M0 can consume their queues. */
static void vt_quiet_begin(void) {
    /* M>1 时 worker 可能正在用户代码/调度循环里跑，退出前必须
       逐个停到循环顶部再拆堆。 */
    if (vt_worker_n <= 0) return;
    atomic_store_explicit(&vt_quiet_acked, 0, memory_order_seq_cst);
    atomic_store_explicit(&vt_quiet_req, 1, memory_order_seq_cst);
    vt_wake_all_ms();
    /* 等 worker 全部停到循环顶部（最多 2s；broadcast 唤醒 cond 等待者）。 */
    for (int i = 0; i < 2000; ++i) {
        if (atomic_load_explicit(&vt_quiet_acked, memory_order_acquire) >= vt_worker_n) return;
        if ((i & 7) == 0) {
            vt_wake_all_ms();
        }
        vt_pause_ms1();
    }
    if (getenv("PYADAMAS_VT_DEBUG_MT"))
        fprintf(stderr, "[mt] quiet timeout acked=%d/%d\n",
                atomic_load_explicit(&vt_quiet_acked, memory_order_acquire), vt_worker_n);
    panic_c("worker did not quiesce before heap shutdown");
}

void pa_vt_shutdown(void) {
    if (!vt_current) return;
    PaVt* root = vt_current;
    if (!vt_woken(root, VT_WAIT_DRAIN)) vt_block(VT_WAIT_DRAIN);
    fflush(NULL);
    /* 0.900：drain 后先静默 worker，再拆堆/索引/VT（修非隔离退出期竞态）。 */
    vt_quiet_begin();
    /* 0.899：drain 完成后、拆堆前把 stdio 缓冲刷掉（worker 的 print 可能还在缓冲里，
       而退出路径随后立即发生）。 */
    fflush(NULL);
    pa_heap_drain_all();  /* 0.884：排空跨 M 延迟释放队列（worker 已停，无并发） */
    pa_mstat_dump();  /* 0.865：PYADAMAS_VT_STATS 下打印堆归属统计 */
    for (PaVt* vt = vt_all; vt; vt = vt->all_next) {
        if (vt == root) continue;
        if (vt->state == VT_DEAD && vt->exc && !vt->joined) {
            pa_print_lock();
            fflush(stdout);
            fprintf(stderr, "pyadamas: uncaught %s in unjoined vthread %lld: %s\n",
                    vt->exc->type, (long long)vt->id, vt->exc->message);
            fflush(stderr);
            pa_print_unlock();
            vt->joined = 1;
        }
    }
    /* 0.951（修 UAF）：**先取下 next 再 abandon**。

       vt_abandon 末尾的 pa_rc_dec(vt) 可能让引用计数归零、触发 vt_destroy，
       那里会把节点从 vt_all 摘掉并 free 掉。原来写成
           for (PaVt* vt = vt_all; vt; vt = vt->all_next)
       循环体内把 vt 释放后，再读 vt->all_next 就是 UAF（ASan 实测：
       heap-use-after-free in pa_vt_shutdown，freed by vt_abandon）。

       既然 abandon 之后这个节点必然不可用（它要么被 free、要么既然被摘链就
       不该再访问），提前把 next 存下来是唯一安全写法。 */
    for (PaVt* vt = vt_all; vt; ) {
        PaVt* next = vt->all_next;
        if (vt != root && vt->state == VT_BLOCKED) vt_abandon(vt);
        vt = next;
    }
    /* root 的 temp 数组就是进程全局那一份（主流程一直在用）：以当前
       全局为准收进 root，清掉全局指针，vt_destroy(root) 释放它，
       pa_rc_shutdown 随后 free(NULL) —— 否则双重释放（ASan 实测）。 */
    root->temp_stack = temp_stack;
    root->temp_len = temp_len;
    root->temp_cap = temp_cap;
    pa_rc_cleanup(0);
    temp_stack = NULL;
    temp_len = 0;
    temp_cap = 0;
    /* 调度器上下文：循环永远冻结在 swap 里，不会再被 resume，栈可还。 */
    if (vt_sched) {
        PaVt* s = vt_sched;
        vt_sched = NULL;
        vt_stack_retire(s);
        s->scheduler_ref = 0;
        pa_rc_dec(s);
    }
    /* root 自己的调度器引用 */
    vt_current = NULL;
    root->scheduler_ref = 0;
    pa_rc_dec(root);
    /* M>1：放行静默的 worker 并通知退出（此时拆堆已完成）。 */
    if (vt_worker_n > 0) {
        vt_stop = 1;
        atomic_store_explicit(&vt_quiet_req, 0, memory_order_seq_cst);
        vt_wake_all_ms();
        for (int i = 0; i < vt_worker_n; ++i) vt_thread_join(vt_worker_tid[i]);
        vt_worker_n = 0;
    }
}

void vt_destroy(void* p) {
    PaVt* vt = (PaVt*)p;
    /* 防御：正常退出路径已在 pa_net_sbuf_on_vt_exit 释放并置 NULL。 */
    pa_net_sbuf_vt_dispose(&vt->net_sbuf);
    if (vt->exc) {
        if (!vt->joined) {
            pa_print_lock();
            fflush(stdout);
            fprintf(stderr, "pyadamas: uncaught %s in unjoined vthread %lld: %s\n",
                    vt->exc->type, (long long)vt->id, vt->exc->message);
            fflush(stderr);
            pa_print_unlock();
        }
        exc_free(vt->exc);
    }
    if (vt->fn) pa_rc_dec((void*)(uintptr_t)vt->fn);
    if (vt->temp_stack) free(vt->temp_stack);
    if (vt->stack_map) vt_stack_retire(vt);
    vt_mutex_lock(&vt_q_lock);
    PaVt** pp = &vt_all;
    while (*pp && *pp != vt) pp = &(*pp)->all_next;
    if (*pp) *pp = vt->all_next;
    vt_mutex_unlock(&vt_q_lock);
}
