#ifndef _GNU_SOURCE
#define _GNU_SOURCE   /* pthread_getattr_np for capturing main stack bounds under ASan */
#endif
// rt_vthread.c: cooperative/M:N virtual threads and channels.
// Each M has a dedicated scheduler stack (libco-style); blocked or dead
// vthreads switch back to it instead of forming return chains onto dead stacks.
// Cooperative yield points are chan send/recv, sleep, join, and fd waits.
// Suspended stacks are scanned via saved frame_top chains and per-VT temp stacks;
// VT payloads are conservatively scanned and pinned via vt_all.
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


#define PA_VT_MAGIC   0x5041565400000001LL  /* "PAVT" */
#define PA_CHAN_MAGIC 0x5041434800000001LL  /* "PACH" */

enum { VT_RUNNABLE = 0, VT_RUNNING = 1, VT_BLOCKED = 2, VT_DEAD = 3 };
enum { VT_WAIT_JOIN = 0, VT_WAIT_SEND, VT_WAIT_RECV, VT_WAIT_SLEEP, VT_WAIT_DRAIN, VT_WAIT_FD };

#if defined(_WIN32)
/* Win64 offsets: 0 sp / 8 rbx / 16 rbp / 24 rdi / 32 rsi / 40 r12 / 48 r13 /
   56 r14 / 64 r15 / 72 rip / 80 rcx / 88..247 xmm6..xmm15 (movups). */
typedef struct {
    uintptr_t sp, rbx, rbp, rdi, rsi, r12, r13, r14, r15, rip, rcx;
    unsigned char xmm[160];
} PaVtCtx;
#else
/* Offsets match pa_vt_swap: 0 sp / 8 rbx / 16 rbp / 24 r12 / 32 r13 / 40 r14 /
   48 r15 / 56 rip / 64 rdi. rdi only carries VT* on initial trampoline entry. */
typedef struct {
    uintptr_t sp, rbx, rbp, r12, r13, r14, r15, rip, rdi;
} PaVtCtx;
#endif

/* Per-M fd wait-set cap; falls back to 1ms polling when full. */
#define VT_POLL_MAX 1024

typedef struct PaVt {
    int64_t magic;
    /* True for each M's scheduler VT; pa_vt_only_root_alive() must skip these or GC never runs under M>1. */
    int64_t is_sched;
    _Atomic int64_t state;
    _Atomic int finished;   /* Set after stack retirement and rc_dec complete; join must wait on this, not state==DEAD. */
    int64_t id;
    int home_m;              /* Pinned home M (no migration). */
    int64_t scheduler_ref;   /* One ref held by scheduler from spawn until death/abandon. */
    void* stack_map;
    int64_t stack_size;
    PaVtCtx ctx;
    /* Target stack bounds for ASan fiber switch annotations. */
    const void* swap_bottom;
    int64_t swap_size;
    /* Per-vthread runtime stack/exception globals saved/restored across swaps. */
    PyAdamasFrame* frame_top;
    PyAdamasHandler* handler_top;
    int64_t eh_depth;
    /* Saved/restored because pa_eh_current is TLS under multi-M execution. */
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
    int64_t fn;              /* Wrapper closure (owned). */
    PyAdamasException* exc;  /* Escaped exception (owned, malloc). */
    int64_t joined;
    struct PaVt* wait_next;  /* Intrusive link for chan sendq/recvq, joinq, and timers. */
    int64_t join_target;     /* Extra ref keeping join target alive while waiting. */
    int64_t chan_value;      /* Stashed value while blocked on chan (owned for heap kinds). */
    int64_t chan_kind;
    int64_t chan_done;
    int64_t wake_ms;
    int64_t fd_ready;      /* VT_WAIT_FD readiness mask: 1 readable, 2 writable. */
    int64_t fd_wait_fd;
    int64_t fd_wait_events;
    /* Per-VT private send buffer owned by rt_net.c (raw malloc, lock-free while pinned to home M). */
    void* net_sbuf;
    struct PaVt* joinq;
    struct PaVt* all_next;   /* Global VT list for GC stack scanning. */
} PaVt;

typedef struct {
    int64_t magic;
    int64_t elem_kind;       /* 0 scalar word / 1 known heap / 2 unknown */
    int64_t cap;
    PyAdamasList* buf;       /* Owned FIFO list (scanned precisely as LIST by GC). */
    PaVt* sendq;             /* Borrowed waiters (kept alive by scheduler ref). */
    PaVt* recvq;
    /* Per-channel mutex used only when vt_mt_concurrent is enabled. */
    vt_mutex_t lock;
} PaChan;

#define CHAN_LOCK(c) do { if (vt_mt_concurrent) vt_mutex_lock(&(c)->lock); } while (0)
#define CHAN_UNLOCK(c) do { if (vt_mt_concurrent) vt_mutex_unlock(&(c)->lock); } while (0)


static PaVt* vt_drain_vt;

/* Per-M scheduler state (M0 uses vt_m0; workers use vt_tls_m). */
typedef struct PaVtM {
    PaVt* current;
    PaVt* sched;
    PyAdamasList* rq;
    PaVt* timers;
    int id;
    /* Per-M run-queue lock/cond so enqueues signal only the home M. */
    vt_mutex_t q_lock;
    vt_cond_t q_cond;
    /* Per-M fd wait set; accessed exclusively by its owning scheduler thread. */
    vt_pollfd_t poll_fds[VT_POLL_MAX];
    PaVt* poll_vts[VT_POLL_MAX];
    int poll_n;
    int64_t last_run_ns;
    int64_t spin_next_ns;
    int64_t spin_backoff_ns;
    int64_t spin_hit_ns;   /* Timestamp of last idle spin hit (keeps spinning briefly on bursty exchanges). */
    int64_t spin_budget_ns;  /* Adaptive single-spin budget in ns (0 = uninitialized). */
    int64_t wake_ns;
    int wake_short;
    int wake_long;
    /* Backoff deadline after a timed-out blocking recv fold. */
    int64_t block_recv_next_ns;
} PaVtM;

static PaVtM vt_m0 = { .q_lock = VT_MUTEX_INITIALIZER,
                       .q_cond = VT_COND_INITIALIZER };
static _Thread_local PaVtM* vt_tls_m;
static PaVtM* vt_this(void) { return vt_tls_m ? vt_tls_m : &vt_m0; }
#define VTM vt_this()
#define vt_current (VTM->current)
#define vt_sched (VTM->sched)
#define vt_rq (VTM->rq)
#define vt_timers (VTM->timers)

static int vt_nm = 1;
static int vt_m_started;
static vt_cond_t vt_ready = VT_COND_INITIALIZER;
static vt_mutex_t vt_ready_lock = VT_MUTEX_INITIALIZER;
static _Atomic int vt_stop;
static int vt_ready_n;
static vt_thread_t vt_worker_tid[8];
static PaVtM vt_worker_m[8];
static int vt_worker_n;
static PaVtM* vt_m_of(int id) { return id <= 0 ? &vt_m0 : &vt_worker_m[id - 1]; }
static void vt_sched_ensure(void);
static void vt_sched_loop(void);
static int vt_spin_budget_us(void);

/* Per-M run queues; each vthread stays on its home M. All queues are registered as GC roots. */
static PyAdamasList* vt_m_rq[8];
static vt_mutex_t vt_q_lock = VT_MUTEX_INITIALIZER;
static void* vt_mn_roots[8];
static int vt_trace;
static _Atomic int vt_busy;   /* Count of Ms executing user code or VT death cleanup. */
/* Prevents M0 from reading worker timer state while a worker is sleeping. */
static _Atomic int vt_sleeping;
/* VTs popped from rq but not yet counted in vt_busy (closes drain gap). */
static _Atomic int vt_inflight;
/* Shutdown quiescence handshake so workers park before M0 tears down heaps. */
static _Atomic int vt_quiet_req;
static _Atomic int vt_quiet_acked;
/* M>1 always uses per-M heaps; M=1 stays lock-free. */
static int vt_mt_concurrent;
/* Fast-path mirror read directly by rt_net.c; updated alongside vt_mt_concurrent. */
int pa_mt_concurrent_flag;
/* Retain rq entries only under M>1 to prevent recycled VT pointers on wake/dead races. */
static int vt_rq_refs;

int pa_mt_concurrent_mode(void) { return vt_mt_concurrent; }

int pa_vt_only_root_alive(void);

/* Cooperative stop-the-world GC for M>1: workers park at safepoints after
   saving registers with setjmp. If any worker stays in pure compute past the
   timeout, the collection request is aborted to avoid deadlock. */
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
    if (mid <= 0 || vt_gc_parked_self) return;   /* M0 must not park itself; allow reentry. */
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

/* Main M attempts to park all workers (~100ms timeout). Returns 1 if stopped, 0 if aborted. */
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

void pa_vt_gc_scan_parked_regs(void) {
    for (int m = 1; m < vt_nm && m < 8; ++m)
        if (atomic_load_explicit(&vt_gc_park_valid[m], memory_order_acquire))
            pa_gc_scan_regs_range(&vt_gc_park_regs[m], (int64_t)sizeof(jmp_buf));
}

int pa_vt_gc_may_collect(void) {
    if (!vt_mt_concurrent) return 1;
    if (!pa_vt_gc_preempt_enabled())
        return (int)(pa_cur_m == 0 && vt_busy == 0 && pa_vt_only_root_alive());
    if (pa_cur_m != 0 && !pa_gc_remote_collect_active()) { if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gcpreempt] not-main m=%lld\n", (long long)pa_cur_m); return 0; }   /* Only the main M collects. */
    if (vt_gc_stop_depth > 0) { if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gcpreempt] reentry\n"); return 1; }
    if (vt_busy == 0 && pa_vt_only_root_alive()) { if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gcpreempt] static\n"); return 1; }   /* Quiescent path: no preemption needed. */
    if (vt_gc_stop_workers()) { vt_gc_stop_depth = 1; if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gcpreempt] ok workers=%d\n", vt_worker_n); return 1; }
    if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gcpreempt] skip parked=%d/%d\n", (int)atomic_load_explicit(&vt_gc_parked, memory_order_acquire), vt_worker_n);
    return 0;
}
void pa_vt_gc_leave(void) {
    if (vt_gc_stop_depth > 0) { vt_gc_stop_depth = 0; vt_gc_release_workers(); }
}
static PaVt* vt_root_vt;        /* M0 root vthread; executes only on M0. */
static PaVt* vt_all;
int pa_vt_only_root_alive(void) {
    /* Wait until non-root VTs are unlinked from vt_all (after stack retirement/dec),
   not merely state==DEAD. Skip per-M scheduler VTs (is_sched): they live for the
   process lifetime and hold no user objects, so including them would block GC forever. */
    for (PaVt* v = vt_all; v; v = v->all_next)
        if (v != vt_root_vt && !v->is_sched) return 0;
    return 1;
}
static _Atomic int64_t vt_next_id;
static int64_t vt_next_home;
static int vt_roots_registered;
static void* vt_roots[3];
static size_t vt_stack_bytes = 256 * 1024;
static int vt_nopool;   /* PYADAMAS_VT_NOPOOL=1 disables stack pool reuse for diagnostics. */

#define VT_STACK_POOL_MAX 256
typedef struct StackBlock { struct StackBlock* next; void* map; size_t size; } StackBlock;
static StackBlock* vt_stack_pool;
static int vt_stack_pool_count;
/* Guards vt_stack_pool under M>1 when spawn and worker teardown race. */
static vt_mutex_t vt_pool_lock = VT_MUTEX_INITIALIZER;


void pa_vt_swap(PaVtCtx* from, PaVtCtx* to);
#if defined(__SANITIZE_ADDRESS__)
/* ASan fiber switch annotations keep stack poisoning and longjmp/_Unwind tracking accurate. */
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
    /* Stack is discontinuous across context switch; stop unwinding here. */
    "\t.cfi_undefined %rip\n"
    "\tmovq %rsp, 0(%rdi)\n"
    "\tmovq %rbx, 8(%rdi)\n"
    "\tmovq %rbp, 16(%rdi)\n"
    "\tmovq %r12, 24(%rdi)\n"
    "\tmovq %r13, 32(%rdi)\n"
    "\tmovq %r14, 40(%rdi)\n"
    "\tmovq %r15, 48(%rdi)\n"
    /* Save post-pop sp (rsp+8) because resume uses jmp rather than ret. */
    "\tleaq 8(%rsp), %rax\n"
    "\tmovq %rax, 0(%rdi)\n"
    "\tmovq (%rsp), %rax\n"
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

/* Trampoline wrapper providing a catch-all _Unwind landing pad for zero-cost
   exceptions (setjmp path is handled inside pa_vt_invoke_inner). Must emit both
   .cfi_personality (indirect 0x9b DW.ref) and .cfi_lsda so libgcc matches here. */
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
    /* Local indirect slot for 0x9b personality encoding to avoid collisions with TU DW.ref symbols. */
    ".section .data.rel.local,\"aw\",@progbits\n"
    ".align 8\n"
    ".Lvt_dwref:\n"
    "\t.quad pa_personality\n"
    ".text\n");
#endif


static void vt_unwind_handlers(PyAdamasHandler* stop) {
    while (handler_top && handler_top != stop) {
        PyAdamasHandler* d = handler_top;
        handler_top = d->prev;
        pa_handler_discard_record(d);
    }
    handler_top = stop;
}

/* Append to tail for FIFO wakeup semantics on channel queues. */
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
    /* Guard return address: trampoline must never ret. */
    *(uintptr_t*)(top - 8) = (uintptr_t)vt_stack_underflow;
    vt->ctx.sp = top - 8;               /* Entry ABI requires rsp % 16 == 8. */
    vt->ctx.rip = (uintptr_t)pa_vt_body_invoke;
#if defined(_WIN32)
    vt->ctx.rcx = (uintptr_t)vt;
#else
    vt->ctx.rdi = (uintptr_t)vt;
#endif
}

/* Push retired stack onto freelist instead of unmapping immediately. */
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

/* Wrap pa_vt_swap with ASan fiber switch hooks; save stays valid on the frozen source stack. */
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


void vt_destroy(void* p);

static void* vt_worker_main(void* arg) {
    PaVtM* m = (PaVtM*)arg;
    vt_tls_m = m;
    pa_cur_m = m->id;
    vt_sched_ensure();
    vt_mutex_lock(&vt_ready_lock);
    vt_ready_n++;
    vt_cond_signal(&vt_ready);
    vt_mutex_unlock(&vt_ready_lock);
    vt_sched_loop();
    return NULL;
}

/* Start N-1 worker Ms and wait until their scheduler contexts are initialized. */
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
        // Register root slot addresses before allocating so GC sees subsequent writes.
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
        /* Root vthread uses the OS main stack (stack_map == NULL). */
        PaVt* root = (PaVt*)rc_alloc((int64_t)sizeof(PaVt), vt_destroy, NULL, PYADAMAS_RC_OBJ_VT);
        root->magic = PA_VT_MAGIC;
        root->state = VT_RUNNING;
        root->scheduler_ref = 1;
#if defined(__linux__)
        /* Capture OS main stack bounds for ASan fiber switch annotations. */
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
        /* ASan fiber switch annotations only cover M0 entry; force M=1 under ASan. */
        if (vt_nm > 1) vt_nm = 1;
#endif
        /* M>1 requires per-M heaps; reject PYADAMAS_HEAP_PER_M=0 explicitly rather than allowing UB. */
        if (vt_nm > 1 && !pa_heap_per_m_mode())
            panic_c("PYADAMAS_VT_M>1 requires per-M heap (PYADAMAS_HEAP_PER_M=0 is incompatible)");
        vt_mt_concurrent = (vt_nm > 1 && pa_heap_per_m_mode()) ? 1 : 0;
        pa_mt_concurrent_flag = vt_mt_concurrent;
        if (vt_mt_concurrent) pa_rc_atomic_enabled = 1;   /* Enable atomic RC for shared objects. */
        if (vt_mt_concurrent) pa_rc_mode_refresh();       /* Refresh combined RC fast-path flags. */
        /* Keep disabled when ASan forces M=1. */
        vt_rq_refs = vt_mt_concurrent;
        if (vt_nm > 1) (void)vt_spin_budget_us();   /* Read env var on M0 before workers start to avoid lazy-init races. */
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

/* Under M>1, hold an RC ref for each queued rq entry so a wake/dead race cannot
   leave a stale pointer that gets recycled by a later spawn. Released right before
   resume (scheduler_ref keeps it alive thereafter) or on discard. */
static inline void rq_entry_inc(PaVt* v) { if (vt_rq_refs) pa_rc_inc(v); }
static inline void rq_entry_dec(PaVt* v) { if (vt_rq_refs) pa_rc_dec(v); }

static int64_t rq_len(void) {
    if (vt_nm <= 1) return vt_rq ? vt_rq->len : 0;
    int64_t n = 0;
    /* Lock one M at a time to avoid nested lock ordering. */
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
            /* Deduplicate rq entries to prevent double-resume across Ms. */
            if (getenv("PYADAMAS_VT_RQCHECK"))
                fprintf(stderr, "[rq-dup] line=%d vt=%lld state=%lld\n", line, (long long)v->id, (long long)v->state);
            vt_mutex_unlock(&hm->q_lock);
            return;
        }
    }
    rq_entry_inc(v);
    pa_list_append(q, (int64_t)v, 1);
    /* Wake only the home M that consumes this queue. */
    vt_cond_signal(&hm->q_cond);
    vt_mutex_unlock(&hm->q_lock);
}
static PaVt* rq_pop(void) {
    if (vt_nm <= 1) {
        if (!vt_rq || vt_rq->len == 0) return NULL;
        return (PaVt*)(uintptr_t)list_take_at(vt_rq, 0);
    }
    /* Pop from this M's queue; under M>1 the caller inherits the rq entry ref. */
    PyAdamasList* q = vt_m_rq[VTM->id];
    vt_mutex_lock(&VTM->q_lock);
    PaVt* v = (q && q->len > 0) ? (PaVt*)(uintptr_t)list_take_at(q, 0) : NULL;
    if (v) atomic_fetch_add_explicit(&vt_inflight, 1, memory_order_seq_cst);
    vt_mutex_unlock(&VTM->q_lock);
    return v;
}
/* Remove self from rq when returning via vt_woken() to prevent resuming a running VT. */
static void rq_discard(PaVt* v) {
    PyAdamasList* q = vt_nm <= 1 ? vt_rq : vt_m_rq[v->home_m < vt_nm ? v->home_m : 0];
    if (!q) return;
    PaVtM* hm = vt_m_of(v->home_m < vt_nm ? v->home_m : 0);
    if (vt_nm > 1) vt_mutex_lock(&hm->q_lock);
    int found = 0;
    for (int64_t i = 0; i < q->len; ++i)
        if (q->data[i] == (int64_t)v) { list_take_at(q, i); found = 1; break; }
    if (vt_nm > 1) vt_mutex_unlock(&hm->q_lock);
    /* Release the rq entry ref outside the lock in case it destroys the VT. */
    if (found) rq_entry_dec(v);
}

/* Per-M fd wait set (zero locks; owned exclusively by that M's scheduler thread). */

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

static int vt_poll_ready(int wait_ms) {
    PaVtM* m = VTM;
    if (m->poll_n == 0) return 0;
    int64_t t0 = (vt_nm > 1 && wait_ms != 0) ? vt_now_ns() : 0;
    int rc = vt_poll(m->poll_fds, m->poll_n, wait_ms);
    if (t0 && rc > 0) {
        /* Count only short waits (<200us) as wakeup overhead for spin heuristics. */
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

static inline int64_t vt_poll_mask(short revents, short ev) {
    int64_t m = 0;
    if ((revents & (POLLIN | POLLHUP | POLLERR | POLLNVAL)) && (ev & POLLIN)) m |= 1;
    if ((revents & POLLOUT) && (ev & POLLOUT)) m |= 2;
    return m;
}

/* Block in scheduler waiting for fd readiness; precheck=0 skips poll(0) after EAGAIN. */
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
        /* Wait set full: fall back to 1ms polling. */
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
        /* No vthread or finite timeout: poll directly. */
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

/* Register fd directly without poll(0) precheck when caller just observed EAGAIN. */
int64_t pa_vt_wait_fd_nowait(int64_t fd, int64_t events) {
    short ev = 0;
    if (events & 1) ev |= POLLIN;
    if (events & 2) ev |= POLLOUT;
    if (ev == 0) return 0;
    if (!vt_current) {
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

/* Allow rt_net.c to fold EAGAIN+poll+recv into one SO_RCVTIMEO blocking recv only
   when M>1, no timers, no other fd waiters (poll_n==0), no queued work, no GC/quiet
   requests, short waits dominate, and not in timeout backoff. */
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

/* Back off blocking recv folding for 5ms on timeout and record a long wait. */
void pa_vt_block_recv_timeout(void) {
    PaVtM* m = VTM;
    m->block_recv_next_ns = vt_now_ns() + 5000000;
    m->wake_long++;
}

/* Idle spin for M>1 fd waits (PYADAMAS_VT_SPIN=0 disables; N sets base us 0..10000).
   Polls briefly when recently active to avoid kernel wakeup latency, with exponential
   backoff up to 1ms on misses. M=1 never takes this path. */
#define VT_SPIN_WINDOW_NS 400000LL
#define VT_SPIN_BACKOFF_MAX_NS 1000000LL
/* Skip spinning when measured wakeup latency is already cheap. */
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

/* Post-hit spin keep window in ns (PYADAMAS_VT_SPIN_HIT=0 disables). */
static int vt_spin_hit_keep_ns(void) {
    static int v = -1;
    if (v < 0) {
        const char* e = getenv("PYADAMAS_VT_SPIN_HIT");
        v = (e && e[0] == '0' && e[1] == 0) ? 0 : 200000;
    }
    return v;
}

/* Adaptive idle-spin budget (PYADAMAS_VT_SPIN_ADAPT=0 disables): doubles on hits
   up to 200us and halves back down to base on misses. M>1 only. */
#define VT_SPIN_ADAPT_CAP_NS 200000LL
static int vt_spin_adapt_on(void) {
    static int v = -1;
    if (v < 0) {
        const char* e = getenv("PYADAMAS_VT_SPIN_ADAPT");
        v = !(e && e[0] == '0' && e[1] == 0);
    }
    return v;
}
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

/* Optional spin prefill (PYADAMAS_NET_SPINREAD=0 disables): when all waiters on
   this M are eligible POLLIN wait-first net fds, read directly with MSG_DONTWAIT
   to skip poll(0). Returns >0 hit, 0 fall back to poll(0), -1 all EAGAIN. */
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
    /* Skip per-fd prefill when >2 waiters; a single poll(0) is cheaper. */
    if (m->poll_n == 0 || m->poll_n > 2) return 0;
    /* Preflight eligibility without syscalls so mixed sets fall back cleanly to poll(0). */
    for (int i = 0; i < m->poll_n; ++i) {
        if (!(m->poll_fds[i].events & POLLIN)) return 0;
        if (!pa_net_spin_prefillable((int64_t)m->poll_fds[i].fd,
                                     (int64_t)(uintptr_t)m->poll_vts[i]))
            return 0;
    }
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

static int vt_spin_idle(void) {
    PaVtM* m = VTM;
    int us = vt_spin_budget_us();
    if (us <= 0) return 0;
    const int64_t spin_base_ns = (int64_t)us * 1000;
    const int64_t spin_budget_ns = vt_spin_budget_ns(m);
    int64_t now = vt_now_ns();
    if (m->spin_next_ns > now) return 0;
    if (m->wake_ns < VT_SPIN_MIN_WAKE_NS) return 0;
    if (m->poll_n == 0) return 0;
    /* Within the post-hit window, keep spinning even if long waits temporarily lead. */
    if (m->wake_short <= m->wake_long &&
        !(vt_spin_hit_keep_ns() && m->spin_hit_ns &&
          now - m->spin_hit_ns < vt_spin_hit_keep_ns()))
        return 0;
    if (m->last_run_ns == 0 || now - m->last_run_ns > VT_SPIN_WINDOW_NS) return 0;
    int64_t deadline = now + spin_budget_ns;
    do {
        int hit = 0;
        if (__builtin_expect(vt_net_spinread_on(), 1)) {
            int r = vt_spin_prefill();
            if (r > 0) hit = 1;
            else if (r == 0) hit = vt_poll_ready(0) > 0;
        } else {
            hit = vt_poll_ready(0) > 0;
        }
        if (hit) {
            m->spin_backoff_ns = 0;
            m->spin_hit_ns = vt_now_ns();
            if (vt_spin_adapt_on()) {
                int64_t nb = spin_budget_ns * 2;
                if (nb > VT_SPIN_ADAPT_CAP_NS) nb = VT_SPIN_ADAPT_CAP_NS;
                if (nb < spin_base_ns) nb = spin_base_ns;
                m->spin_budget_ns = nb;
            }
            return 1;
        }
        /* Pause briefly between probes to cut redundant syscalls while keeping latency low. */
        for (int i = 0; i < 24; ++i) VT_CPU_RELAX();
    } while (vt_now_ns() < deadline);
    if (vt_spin_adapt_on()) {
        int64_t nb = spin_budget_ns / 2;
        if (nb < spin_base_ns) nb = spin_base_ns;
        m->spin_budget_ns = nb;
    }
    /* Exponential backoff on a missed spin window to avoid burning CPU. */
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

/* Validate rq entry before resume: 0 ok, 1 dead (discard), -1 corrupted (skip). */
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

/* Dedicated scheduler loop on its own mmap stack (libco-style). All vthreads
   switch back here on block/exit so no dead stack stays on a return chain. */
static void vt_sched_loop(void) {
#if defined(__SANITIZE_ADDRESS__)
    __sanitizer_finish_switch_fiber(NULL, NULL, NULL);   /* First entry on a newly allocated stack. */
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
            /* Must call vt_thread_exit(); returning would hit the stack underflow sentinel. */
            vt_thread_exit();
        }
        PaVt* next = rq_pop();
        int was_popped = (next != NULL);   /* Track inflight only for entries actually popped from rq. */
        int have_entry_ref = (vt_rq_refs && was_popped);
        if (!next && vt_nm > 1) {
            /* Skip spinning while timers are pending to avoid delaying wakeups. */
            if (!vt_timers && vt_spin_idle()) continue;
            if (vt_timers) {
                int64_t now = vt_now_ms(), earliest = INT64_MAX;
                for (PaVt* t = vt_timers; t; t = t->wait_next)
                    if (t->wake_ms < earliest) earliest = t->wake_ms;
                int64_t w = earliest > now ? earliest - now : 0;
                /* Wait on q_cond with deadline so cross-M enqueues wake this M before the timer expires. */
                if (w > 0) {
                    vt_mutex_lock(&VTM->q_lock);
                    PyAdamasList* own = (VTM->id >= 0 && VTM->id < vt_nm) ? vt_m_rq[VTM->id] : NULL;
                    if (!vt_stop && (!own || own->len == 0))
                        vt_cond_timedwait_ms(&VTM->q_cond, &VTM->q_lock, w);
                    vt_mutex_unlock(&VTM->q_lock);
                }
            } else if (VTM->poll_n > 0) {
                /* Each M polls only its own private fd wait set. */
                vt_poll_ready(2);
            } else {
                /* Wait on q_cond with 2ms timeout so rq_push wakes this M immediately. */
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
                /* Resume root directly without pushing it back onto rq. */
                next = vt_drain_vt;
                vt_drain_vt = NULL;
                was_popped = 0;
                have_entry_ref = 0;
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
                /* Resume drain waiter directly without enqueueing. */
                next = vt_drain_vt;
                vt_drain_vt = NULL;
                was_popped = 0;
            } else {
                panic_c("deadlock: all vthreads are blocked");
            }
        }
        // Discard dead or corrupted stale rq entries and release their entry ref.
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
        /* Entry ref ends here; scheduler_ref keeps the VT alive during execution. */
        if (have_entry_ref) { pa_rc_dec(next); have_entry_ref = 0; }
        if (vt_trace) fprintf(stderr, "[vt] M%d run vt%lld home=%d\n", VTM->id, (long long)next->id, next->home_m);
        next->state = VT_RUNNING;
        vt_current = next;
        vt_save_globals(vt_sched);
        vt_load_globals(next);
        /* Increment vt_busy before decrementing vt_inflight so drain never sees both at 0. */
        int busy = vt_nm > 1 && next != vt_root_vt;
        if (busy) atomic_fetch_add_explicit(&vt_busy, 1, memory_order_seq_cst);
        if (vt_nm > 1 && was_popped) atomic_fetch_sub_explicit(&vt_inflight, 1, memory_order_seq_cst);
        vt_do_swap(&vt_sched->ctx, &next->ctx, next);
        if (vt_nm > 1) VTM->last_run_ns = vt_now_ns();
        /* Globals were already restored to sched's state by the switching VT. */
        if (next->state == VT_DEAD) {
            /* Retire stack and drop scheduler_ref on the scheduler stack, never on the dying stack. */
            vt_stack_retire(next);
            next->scheduler_ref = 0;
            /* Signal finished only after retirement/cleanup so join observes a fully finished VT. */
            atomic_store_explicit(&next->finished, 1, memory_order_seq_cst);
            /* Pop waiters under lock, then enqueue outside to avoid nested locking. */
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
    s->ctx.rip = (uintptr_t)vt_sched_loop;   /* Override trampoline entry to start directly in vt_sched_loop. */
    /* Lock vt_all insertion because workers initialize scheduler VTs concurrently. */
    vt_mutex_lock(&vt_q_lock);
    s->all_next = vt_all;
    vt_all = s;
    vt_mutex_unlock(&vt_q_lock);
    vt_sched = s;
    pa_gc_unpin(s);
}

static void vt_block(int reason) {
    if (vt_mt_concurrent) pa_vt_gc_safepoint();
    /* Best-effort non-blocking flush of buffered net sends before suspending. */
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
        /* Globals were already restored by the scheduler resume path. */
    }
}


/* Final cleanup on the dying VT's stack before switching permanently to sched. */
static void vt_finish(PaVt* self, PyAdamasException* esc) {
    self->exc = esc;
    self->state = VT_DEAD;
    /* Join waiters are woken by the scheduler after retirement sets finished=1. */
    if (temp_len != 0) pa_rc_cleanup(0);
    /* Clear frame/handler pointers so GC skips the dying stack; defer stack retirement to sched. */
    self->frame_top = NULL;
    self->handler_top = NULL;
    vt_save_globals(self);
    vt_load_globals(vt_sched);
    vt_current = vt_sched;
    vt_do_swap(&self->ctx, &vt_sched->ctx, vt_sched);
    panic_c("vt_finish: dead vthread resumed");
}

/* Invoke VT body with setjmp fallback; zero-cost _Unwind passes through to pa_vt_body_invoke. */
void pa_vt_invoke_inner(PaVt* vt) {
#if defined(__SANITIZE_ADDRESS__)
    __sanitizer_finish_switch_fiber(NULL, NULL, NULL);   /* First entry on a newly allocated stack. */
#endif
    PyAdamasHandler h;
    h.prev = handler_top;
    h.mark = pa_rc_mark();
    h.eh_depth_at_push = 0;   /* Fresh stack does not inherit scheduler's EH depth. */
    h.frame = pa_frame_top;
    h.suspend_owner = NULL;
    h.heap_alloc = 0;
    handler_top = &h;
    int64_t exc_depth0 = pa_exc_depth();
    int saved_eh = pa_eh_depth;
    pa_eh_depth = 0;
    PyAdamasException* esc = NULL;
    if (PA_SETJMP(h.env) != 0) {
        /* exc_longjmp already released body frames up to h.frame; discard handler record. */
        vt_unwind_handlers(h.prev);
        esc = pending_exc;
        pending_exc = NULL;
        pa_rc_cleanup(h.mark);
        pa_exc_unwind(exc_depth0);
    } else {
        pa_call1((void*)(uintptr_t)vt->fn, 0);
        /* Flush any buffered net sends synchronously before exiting so join sees send errors. */
        pa_net_sbuf_on_vt_exit();
        handler_top = h.prev;
        pa_exc_unwind(exc_depth0);
        pa_rc_cleanup(h.mark);
    }
    pa_eh_depth = saved_eh;
    vt_finish(vt, esc);
}

/* Catch-all landing pad for zero-cost _Unwind (frame records already released by personality). */
void pa_vt_exc_landing(void* unwound) {
    PaVt* vt = vt_current;
    /* _Unwind already popped pa_vt_invoke_inner; its stack handler h is invalid. */
    handler_top = NULL;
    pa_eh_depth = 0;
    (void)pa_eh_landing(unwound);
    pa_eh_done();
    pa_rc_cleanup(0);
    pa_exc_unwind(0);
    if (current_exc_inst) { pa_rc_dec(current_exc_inst); current_exc_inst = NULL; }
    if (pending_exc_args) { pa_rc_dec(pending_exc_args); pending_exc_args = NULL; }
    /* Flush buffered net sends on unwind, suppressing errors since no handler remains. */
    pa_net_sbuf_on_vt_exit_noraise();
    PyAdamasException* esc = pending_exc;
    pending_exc = NULL;
    vt_finish(vt, esc);
}


/* Runtime isolation check (PYADAMAS_VT_ISOLATE): reject closure captures holding
   heap values other than channel or vthread handles. Closure layout: [code, n_caps, cell0..]. */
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
    if (ncap < 0 || ncap > 64) return; /* Unexpected layout: leave validation to other runtime checks. */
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
    vt->fn = fn;                 /* Takes ownership of caller's closure reference. */
    pa_gc_pin(vt);
    vt_stack_alloc(vt);
    vt->scheduler_ref = 1;
    pa_rc_inc(vt);               /* Scheduler ref held from spawn until death/abandon. */
    vt_mutex_lock(&vt_q_lock);
    vt->all_next = vt_all;
    vt_all = vt;
    vt_mutex_unlock(&vt_q_lock);
    rq_push(vt);
    pa_gc_unpin(vt);
    return vt;                   /* Returns caller's handle ref (rc=1). */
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
        pa_rc_inc(vt);           /* Keep target alive while blocked in join. */
        self->join_target = (int64_t)vt;
        /* Check finished and enqueue under vt_q_lock so we cannot miss the wakeup loop. */
        vt_mutex_lock(&vt_q_lock);
        int done = atomic_load_explicit(&vt->finished, memory_order_acquire) != 0;
        if (!done) q_link(&vt->joinq, self);
        vt_mutex_unlock(&vt_q_lock);
        if (done) {
            pa_rc_dec(vt);
        } else {
            vt_block(VT_WAIT_JOIN);
            self->join_target = 0;
            blocked = 1;
        }
    }
    /* Clone exc before releasing wait ref, which may free vt and vt->exc. */
    PyAdamasException* e = vt->exc ? exc_clone(vt->exc) : NULL;
    if (blocked) pa_rc_dec(vt);
    if (e) {
        exc_free(pending_exc);
        pending_exc = e;
        exc_longjmp();
    }
}

int64_t pa_vt_active(void) { return vt_current ? 1 : 0; }

/* Identity token for rt_net.c wait-first spin prefill ownership checks (0 if no VT). */
int64_t pa_vt_current_token(void) { return (int64_t)(uintptr_t)vt_current; }

/* Per-VT net send buffer slot for rt_net.c (NULL if no VT). */
void** pa_vt_net_sbuf_slot(void) {
    return vt_current ? &vt_current->net_sbuf : NULL;
}

void pa_vt_sleep(int64_t ms) {
    if (ms < 0) pa_raise_c("ValueError", "sleep length must be non-negative");
    if (!vt_current) {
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


void chan_destroy(void* p) {
    PaChan* c = (PaChan*)p;
    if (vt_mt_concurrent) vt_mutex_lock(&c->lock);
    /* Release stashed send values for permanently blocked senders when channel is destroyed. */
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
    /* Back buffer with PyAdamasList for exact GC scanning and ownership handling. */
    c->buf = pa_list_new(cap > 0 && cap < 8 ? cap : 8, kind == 0 ? 0 : 2);
    pa_gc_unpin(c);
    return c;
}

static int chan_heap_hint(PaChan* c) { return (int)c->elem_kind; }

/* Takes ownership of caller's heap value ref. */
void pa_chan_send(void* cp, int64_t v) {
    if (vt_mt_concurrent) pa_vt_gc_safepoint();
    pa_gc_insert_barrier(v);   /* Insert barrier: shade buffered/stashed channel value gray. */
    PaChan* c = chan_check(cp, "send() expects a channel");
    CHAN_LOCK(c);
    if (c->recvq) {
        /* Handoff directly to first waiting receiver; transfers ownership without blocking. */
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
    /* Buffer full/unbuffered with no receiver: stash in VT payload (scanned conservatively). */
    PaVt* self = vt_current;
    self->chan_value = v;
    self->chan_kind = c->elem_kind;
    self->chan_done = 0;
    q_link(&c->sendq, self);
    CHAN_UNLOCK(c);
    vt_block(VT_WAIT_SEND);
}

/* Returns an owned ref for heap kinds, or a raw scalar word. */
int64_t pa_chan_recv(void* cp) {
    if (vt_mt_concurrent) pa_vt_gc_safepoint();
    PaChan* c = chan_check(cp, "recv() expects a channel");
    CHAN_LOCK(c);
    if (c->buf->len > 0) {
        int64_t v = list_take_at(c->buf, 0);
        if (c->sendq) {
            /* Move first waiting sender's stashed value into the newly freed buffer slot. */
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


/* Scan suspended VT stacks during GC root phase: exact frame_top scan plus temp
   stack; VT payloads cover callee-saved registers, fn, and stashed chan values. */
void pa_vt_gc_scan(void) {
    for (PaVt* vt = vt_all; vt; vt = vt->all_next) {
        if (vt == vt_current || vt->state == VT_DEAD) continue;
        if (vt->frame_top) pa_gc_scan_frames_from(vt->frame_top);
        for (int64_t i = 0; i < vt->temp_len; ++i)
            pa_gc_mark_word((uintptr_t)vt->temp_stack[i]);
    }
}


/* Abandon a permanently blocked VT on the root stack and release all owned state. */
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
    /* Temporarily load vt's exception context to unwind it to 0, then restore root's. */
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
    /* Best-effort flush and free any remaining net send buffer before retiring. */
    pa_net_sbuf_vt_dispose(&vt->net_sbuf);
    vt->state = VT_DEAD;
    vt_stack_retire(vt);
    vt->scheduler_ref = 0;
    atomic_store_explicit(&vt->finished, 1, memory_order_seq_cst);
    pa_rc_dec(vt);
}

/* Drain remaining VTs on exit, report unjoined uncaught exceptions, and abandon blocked VTs. */
/* Wake every M's private condition variable for quiescence/shutdown handshakes. */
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
    if (vt_worker_n <= 0) return;
    atomic_store_explicit(&vt_quiet_acked, 0, memory_order_seq_cst);
    atomic_store_explicit(&vt_quiet_req, 1, memory_order_seq_cst);
    vt_wake_all_ms();
    /* Wait up to 2s for all workers to park at loop top. */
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
    /* Park workers before tearing down heaps, indices, or VTs. */
    vt_quiet_begin();
    /* Flush buffered stdout/stderr before heap teardown. */
    fflush(NULL);
    pa_heap_drain_all();  /* Drain cross-M deferred free queues now that workers are stopped. */
    pa_mstat_dump();  /* Print heap ownership stats when PYADAMAS_VT_STATS is enabled. */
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
    /* Save next before vt_abandon(): its pa_rc_dec(vt) may destroy and unlink vt from vt_all. */
    for (PaVt* vt = vt_all; vt; ) {
        PaVt* next = vt->all_next;
        if (vt != root && vt->state == VT_BLOCKED) vt_abandon(vt);
        vt = next;
    }
    /* Move process-global temp_stack into root and null the globals so vt_destroy(root)
   frees it once and pa_rc_shutdown's free(NULL) does not double-free. */
    root->temp_stack = temp_stack;
    root->temp_len = temp_len;
    root->temp_cap = temp_cap;
    pa_rc_cleanup(0);
    temp_stack = NULL;
    temp_len = 0;
    temp_cap = 0;
    if (vt_sched) {
        PaVt* s = vt_sched;
        vt_sched = NULL;
        vt_stack_retire(s);
        s->scheduler_ref = 0;
        pa_rc_dec(s);
    }
    vt_current = NULL;
    root->scheduler_ref = 0;
    pa_rc_dec(root);
    /* Release parked workers and let them exit after heap teardown finishes. */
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
    /* Defensive: normal exit already flushes and clears net_sbuf. */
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
