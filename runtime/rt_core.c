#define PA_RC_NO_INLINE   /* Provides external pa_rc_inc/pa_rc_dec symbols. */
#include "rt_internal.h"
#include "rt_rc_internal.h"
#include "rt_gc_internal.h"
#if !defined(_WIN32)
#include <pthread.h>
#endif
#include <stdatomic.h>
#include <stddef.h>

/* Per-kind (dtor, release) table; unused slots are zero-initialized.
   OBJ entries are no-op thunks; INSTANCE entries dispatch via class metadata (meta[8]/[9]). */
void pa_rc_dtor_indirect(void* p) {
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    (void)h;
}
/* Instance dtor/release live in class metadata (payload[0] -> vt -> meta[8]/[9]). */
void pa_rc_dtor_instance(void* p) {
    const int64_t* vt = p ? *(const int64_t**)p : NULL;
    if (!vt) return;
    void (*f)(void*) = (void (*)(void*))(uintptr_t)(vt - 10)[8];
    if (f) f(p);
}
void pa_rc_release_instance(void* p) {
    const int64_t* vt = p ? *(const int64_t**)p : NULL;
    if (!vt) return;
    void (*f)(void*) = (void (*)(void*))(uintptr_t)(vt - 10)[9];
    if (f) f(p);
}
void pa_rc_release_indirect(void* p) {
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    (void)h;
}
void pa_weakref_dtor_forward(void* p);

const PaRcOps pa_rc_ops[64] = {
    /* STR      */ {NULL, NULL},
    /* LIST     */ {list_destroy, list_gc_release},
    /* OBJ      */ {pa_rc_dtor_indirect, pa_rc_release_indirect},
    /* CLOSURE  */ {closure_destroy, closure_gc_release},
    /* DICT     */ {dict_destroy, dict_gc_release},
    /* INSTANCE */ {pa_rc_dtor_instance, pa_rc_release_instance},
    /* RANGE    */ {NULL, NULL},
    /* STRUCT   */ {NULL, NULL},
    /* CPYFLOAT */ {NULL, NULL},
    /* BIGINT   */ {NULL, NULL},
    /* JSONNULL */ {NULL, NULL},
    /* JSONBOOL */ {NULL, NULL},
    /* BUFFER   */ {buffer_destroy, NULL},
    /* GEN      */ {gen_destroy, pa_gen_release_indirect},
    /* OBJ_DATETIME */ {dt_destroy, NULL},
    /* OBJ_TIMEDELTA */ {td_destroy, NULL},
    /* OBJ_PATH */ {path_destroy, NULL},
    /* OBJ_DEQUE */ {dq_destroy, NULL},
    /* OBJ_FILE */ {file_destroy, NULL},
    /* OBJ_AWAIT */ {await_destroy, await_gc_release},
    /* OBJ_TIMEOUT */ {timeout_destroy, NULL},
    /* OBJ_CLASS */ {class_destroy, class_gc_release},
    /* OBJ_COMPLEX */ {NULL, NULL},
    /* OBJ_EXCVALUE */ {exc_value_destroy, exc_value_gc_release},
    /* OBJ_TB */ {tb_destroy, NULL},
    /* OBJ_RANDOM */ {NULL, NULL},
    /* OBJ_MATCH */ {match_dtor, NULL},
    /* OBJ_REGEX */ {regex_dtor, NULL},
    /* OBJ_PROC */ {proc_destroy, NULL},
    /* OBJ_POPEN */ {popen_destroy, NULL},
    /* OBJ_EVENT */ {event_destroy, NULL},
    /* OBJ_LOCK */ {lock_destroy, NULL},
    /* OBJ_QUEUE */ {queue_destroy, NULL},
    /* OBJ_TASKGROUP */ {taskgroup_destroy, NULL},
    /* OBJ_TEMPLATE */ {template_destroy, NULL},
    /* OBJ_INTERP */ {interp_destroy, NULL},
    /* OBJ_VT */ {vt_destroy, NULL},
    /* OBJ_CHAN */ {chan_destroy, NULL},
    /* OBJ_SEM */ {sem_destroy, NULL},
    /* WEAKREF */ {pa_weakref_dtor_forward, NULL},
    /* ANYINT */ {NULL, NULL},
};  /* Remaining entries default to NULL. */

/* Allocator debug mode (compiled only into rt_allocdbg.o via -DPYADAMAS_ALLOC_DEBUG=1).
   Default rt.o expands PA_DBG_MALLOC/PA_DBG_FREE directly to malloc/free.
     PYADAMAS_CANARY=1   16-byte 0xC5 tail canary checked on free.
     PYADAMAS_CANARY=2   Same plus expected size/kind header check.
     PYADAMAS_GUARD=1    Per-object mmap followed by a PROT_NONE guard page.
   Does not cover secondary container buffers, stack slots, or static literals. */
#ifdef PYADAMAS_ALLOC_DEBUG
#if !defined(_WIN32)
#include <sys/mman.h>
#include <unistd.h>
#endif
/* Debug builds bypass freelists so pool_get helpers stay unused. */
#define PA_DBG_UNUSED __attribute__((unused))

#define PA_DBG_CANARY 16
#define PA_DBG_CANARY_TOTAL 32 /* 16-byte canary + 16-byte expected size/kind */
#define PA_DBG_FILL 0xC5

enum {
    PA_DBG_MODE_OFF = 0,
    PA_DBG_MODE_CANARY = 1,
    PA_DBG_MODE_CANARY_HEAD = 2,
    PA_DBG_MODE_GUARD = 3,
};

static __thread int pa_dbg_mode_cache = -1;

static int pa_dbg_mode(void) {
    int m = pa_dbg_mode_cache;
    if (__builtin_expect(m >= 0, 1)) return m;
#if defined(_WIN32)
    m = PA_DBG_MODE_CANARY; /* Windows supports canary mode only (no mmap guard page). */
#else
    const char* g = getenv("PYADAMAS_GUARD");
    if (g && g[0] != '\0' && strcmp(g, "0") != 0) {
        m = PA_DBG_MODE_GUARD;
    } else {
        const char* c = getenv("PYADAMAS_CANARY");
        if (!c || c[0] == '\0' || strcmp(c, "0") == 0) m = PA_DBG_MODE_OFF;
        else m = (strcmp(c, "2") == 0) ? PA_DBG_MODE_CANARY_HEAD : PA_DBG_MODE_CANARY;
    }
#endif
    pa_dbg_mode_cache = m;
    return m;
}

#if !defined(_WIN32)
static size_t pa_dbg_page(void) {
    static size_t p;
    if (!p) p = (size_t)sysconf(_SC_PAGESIZE);
    if (!p) p = 4096;
    return p;
}
#endif

static void pa_dbg_panic_canary(PyAdamasRc* h, int i, unsigned char want,
                               unsigned char got) {
    char msg[320];
    snprintf(msg, sizeof msg,
             "canary 被踩：对象 kind=%lld size=%lld 偏移=%d 期望=0x%02x 实际=0x%02x",
             (long long)h->kind, (long long)h->size, i, (unsigned)want, (unsigned)got);
    panic_c(msg);
}

static PyAdamasRc* pa_dbg_alloc(int64_t alloc_size) {
    int mode = pa_dbg_mode();
    if (mode == PA_DBG_MODE_GUARD) {
#if defined(_WIN32)
        panic_c("PYADAMAS_GUARD 只支持 POSIX（Windows 用 PYADAMAS_CANARY）");
#else
        size_t page = pa_dbg_page();
        size_t total = (size_t)PYADAMAS_RC_HDR + (size_t)alloc_size;
        /* Keep payload 16-byte aligned; up to 15 bytes of tail slack before the guard page. */
        total = (total + 15) & ~(size_t)15;
        size_t data_pages = (total + page - 1) / page;
        if (data_pages == 0) data_pages = 1;
        size_t maplen = (data_pages + 1) * page;
        char* base = (char*)mmap(NULL, maplen, PROT_READ | PROT_WRITE,
                                 MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (base == MAP_FAILED) panic_c("out of memory (guard mmap)");
        char* data_end = base + data_pages * page;
        if (mprotect(data_end, page, PROT_NONE) != 0)
            panic_c("guard: mprotect(PROT_NONE) failed");
        return (PyAdamasRc*)(data_end - total);
#endif
    }
    size_t total = (size_t)PYADAMAS_RC_HDR + (size_t)alloc_size + PA_DBG_CANARY_TOTAL;
    PyAdamasRc* h = (PyAdamasRc*)malloc(total);
    if (!h) panic_c("out of memory");
    memset((char*)h + PYADAMAS_RC_HDR + alloc_size, PA_DBG_FILL,
           PA_DBG_CANARY_TOTAL);
    return h;
}

/* Called after size/kind are initialized; stores expected header values for canary mode 2. */
static void pa_dbg_head_init(PyAdamasRc* h) {
    if (pa_dbg_mode() != PA_DBG_MODE_CANARY_HEAD) return;
    char* c = (char*)h + PYADAMAS_RC_HDR + (size_t)h->size + PA_DBG_CANARY;
    memcpy(c, &h->size, sizeof h->size);
    memcpy(c + sizeof h->size, &h->kind, sizeof h->kind);
}

void pa_dbg_free(PyAdamasRc* h) {
    int mode = pa_dbg_mode();
    if (mode == PA_DBG_MODE_GUARD) {
#if !defined(_WIN32)
        size_t page = pa_dbg_page();
        size_t total = (size_t)PYADAMAS_RC_HDR + (size_t)h->size;
        total = (total + 15) & ~(size_t)15;
        char* data_end = (char*)h + total;
        if (((uintptr_t)data_end & (page - 1)) != 0) {
            char msg[192];
            snprintf(msg, sizeof msg,
                     "guard: 对象尾部未对齐到页边界（头字被踩？kind=%lld size=%lld）",
                     (long long)h->kind, (long long)h->size);
            panic_c(msg);
        }
        size_t data_pages = (total + page - 1) / page;
        char* base = data_end - data_pages * page;
        if (munmap(base, (data_pages + 1) * page) != 0)
            panic_c("guard: munmap failed");
        return;
#endif
    }
    unsigned char* c = (unsigned char*)h + PYADAMAS_RC_HDR + (size_t)h->size;
    for (int i = 0; i < PA_DBG_CANARY; ++i)
        if (c[i] != PA_DBG_FILL) pa_dbg_panic_canary(h, i, PA_DBG_FILL, c[i]);
    if (mode == PA_DBG_MODE_CANARY_HEAD) {
        int64_t exp_size = 0, exp_kind = 0;
        memcpy(&exp_size, c + PA_DBG_CANARY, sizeof exp_size);
        memcpy(&exp_kind, c + PA_DBG_CANARY + sizeof exp_size, sizeof exp_kind);
        /* rc is uint32_t; reject the immortal sentinel on free. */
        if (exp_size != (int64_t)h->size || exp_kind != (int64_t)h->kind ||
            h->rc == PYADAMAS_RC_IMMORTAL) {
            char msg[320];
            snprintf(msg, sizeof msg,
                     "canary: 头字被踩：kind=%lld/%lld size=%lld/%lld rc=%lld",
                     (long long)h->kind, (long long)exp_kind, (long long)h->size,
                     (long long)exp_size, (long long)h->rc);
            panic_c(msg);
        }
    }
    free(h);
}

#define PA_DBG_MALLOC(alloc_size) pa_dbg_alloc(alloc_size)
#define PA_DBG_FREE(h) pa_dbg_free(h)
#define PA_DBG_HEAD_INIT(h) pa_dbg_head_init(h)
#else  /* !PYADAMAS_ALLOC_DEBUG */
#define PA_DBG_UNUSED
#define PA_DBG_MALLOC(alloc_size) malloc(sizeof(PyAdamasRc) + (size_t)(alloc_size))
#define PA_DBG_FREE(h) free(h)
#define PA_DBG_HEAD_INIT(h) ((void)0)
#endif


/* Hidden RC header precedes payload; payload pointers stay unchanged.
   Static literals have rc == PYADAMAS_RC_IMMORTAL and are skipped by inc/dec.
   dtor runs on RC drop to 0; release only drops child references during GC;
   size/kind bound conservative payload scanning. */

int gc_ready;
/* Worker Ms do not collect directly; they flag main M to collect their heap. */
static _Atomic int gc_remote_req[16];
static __thread int gc_remote_collect_tls;
int pa_gc_remote_collect_active(void) { return gc_remote_collect_tls; }
/* Allocation fast-path flag: 0 skips GC checks. */
int gc_need_check;
int gc_sweeping;
/* Number of tracked objects on the heap chain (excludes leaves). */
size_t gc_tracked_count;
/* Tracked objects needing conservative payload scanning (OBJ/INSTANCE). */
size_t gc_conservative_count;

#define PYADAMAS_RC_MARK 1
#define PYADAMAS_RC_YOUNG 4
/* Diagnostic-only bit: object was first reached via conservative roots. */
#define PYADAMAS_RC_CONS 8
/* Index leaf: excluded from GC chain/young_buf/accounting but retained in the
   RC index so unknown-value probes still recognize heap pointers.
   Unlike UNTRACKED (used when the index is off), LEAF keeps index membership. */
/* PYADAMAS_RC_LEAF is shared with the string layout helpers. */
/* Deferred-free bit during incremental mark: keeps object alive in gc_pend
   and prevents duplicate enqueuing. Cleared with marked at cycle finish. */
#define PYADAMAS_RC_DEFER 32
/* Set once __del__ has run so resurrection cannot invoke it twice.
   GC mark clears must preserve this bit; next allocation resets marked. */
#define PYADAMAS_RC_DEL_CALLED 128

/* Generational state: young_buf holds unpromoted objects with O(1) removal
   via h->young_idx; old_bytes tracks promoted bytes for major GC triggering. */
__thread int64_t pa_cur_m;       /* Current OS thread M id (root = 0). */
/* Optional per-M allocation/free/cross-M statistics (PYADAMAS_VT_STATS).
   Owner M id is encoded in h->pad. */
int mstat_on = -1;
int64_t mstat_alloc_n[16], mstat_free_n[16], mstat_cross_n[16];
int mstat_slot(void) {
    int64_t m = pa_cur_m;
    if (m < 0 || m > 15) m = 0;
    return (int)m;
}

void pa_mstat_dump(void) {
    if (mstat_on <= 0) return;
    int64_t tot_a = 0, tot_f = 0, tot_c = 0;
    for (int i = 0; i < 16; ++i) {
        tot_a += mstat_alloc_n[i];
        tot_f += mstat_free_n[i];
        tot_c += mstat_cross_n[i];
    }
    if (!tot_a && !tot_f) return;
    fprintf(stderr, "[vt-stats] M     alloc      free   crossM\n");
    for (int i = 0; i < 16; ++i) {
        if (!mstat_alloc_n[i] && !mstat_free_n[i]) continue;
        fprintf(stderr, "[vt-stats] %d  %8lld  %8lld  %7lld\n", i,
                (long long)mstat_alloc_n[i], (long long)mstat_free_n[i],
                (long long)mstat_cross_n[i]);
    }
    fprintf(stderr, "[vt-stats] all %8lld  %8lld  %7lld\n", (long long)tot_a,
            (long long)tot_f, (long long)tot_c);
}

#define LEAF_PAGE_SHIFT 12
#define LEAF_PAGE_BYTES ((uintptr_t)1 << LEAF_PAGE_SHIFT)
#define LEAF_PAGE_MASK (LEAF_PAGE_BYTES - 1)
#define LEAF_PAGE_SLOTS (LEAF_PAGE_BYTES / 16)        /* 256 16-byte slots */
#define LEAF_PAGE_WORDS (LEAF_PAGE_SLOTS / 64)        /* 4 64-bit words */
#define LEAF_BUCKET_BITS 11
#define LEAF_BUCKETS ((size_t)1 << LEAF_BUCKET_BITS)
#define LEAF_BUCKET_MASK (LEAF_BUCKETS - 1)

struct PyAdamasLeafPage;
struct RcPageEnt;


/* Keep g_heaps zero-initialized in .bss to avoid bloating executables with zeros.
   pa_heap() lazily populates default thresholds on first access (valid thresholds are > 0). */

PaHeap g_heaps[16];

/* Cached per-M mode flag (cross-M routing is active only when set). */
int pa_heap_per_m_fast;

static inline PaHeap* pa_heap_at(int m) {
    if (m < 0 || m >= 16) m = 0;
    return &g_heaps[m];
}

/* h->pad encodes owner M; shared objects set PA_PAD_SHARED_BASE | (owner_m & 0xF).
   Heap chains, young_buf, and per-M indices are separated by owner M, so even
   shared objects must route final release back to their owner M. */
#define PA_PAD_SHARED_BASE 0xF000u
static inline int pa_rc_is_shared(const PyAdamasRc* h) {
    return h->pad >= PA_PAD_SHARED_BASE;
}
int pa_rc_owner_m(const PyAdamasRc* h) {
    return (h->pad >= PA_PAD_SHARED_BASE) ? (int)(h->pad & 0x000Fu) : (int)h->pad;
}

int pa_heap_per_m_mode(void) {
    if (pa_heap_per_m_fast) return 1;
    /* vt_ensure may run before gc_init; compute from env if not yet cached. */
    const char* pm = getenv("PYADAMAS_HEAP_PER_M");
    if (pm && pm[0] == '0') return 0;
    if (pm && pm[0] == '1') return 1;
    int vt_m = 1;
    const char* ms = getenv("PYADAMAS_VT_M");
    if (ms) { vt_m = atoi(ms); if (vt_m < 1) vt_m = 1; }
    return vt_m > 1;
}

/* The atomic head is only an empty-queue hint outside the lock. Producers
   may append to a published block; only a detached chain can be consumed. */
PaPendingBatch* pending_head(PaHeap* hp) {
    return __atomic_load_n(&hp->pend_head, __ATOMIC_ACQUIRE);
}

void pending_lock(PaHeap* hp) {
#if !defined(_WIN32)
    pthread_mutex_lock(&hp->pend_lock);
#else
    while (__atomic_exchange_n(&hp->pend_lock, 1, __ATOMIC_ACQUIRE) != 0) {
        __builtin_ia32_pause();
    }
#endif
}

void pending_unlock(PaHeap* hp) {
#if !defined(_WIN32)
    pthread_mutex_unlock(&hp->pend_lock);
#else
    __atomic_store_n(&hp->pend_lock, 0, __ATOMIC_RELEASE);
#endif
}

void pa_heap_route_free(PyAdamasRc* h) {
    PaHeap* hp = pa_heap_at(pa_rc_owner_m(h));
    if (getenv("PYADAMAS_DEBUG_ROUTE"))
        fprintf(stderr, "[route] obj owner=%lld cur=%lld\n", (long long)h->pad, (long long)pa_cur_m);
    pending_lock(hp);
    PaPendingBatch* b = hp->pend_tail;
    if (!b || b->len == PA_PENDING_SLOTS) {
        PaPendingBatch* next = malloc(sizeof(*next));
        if (!next) {
            pending_unlock(hp);
            panic_c("out of memory routing a cross-M release");
            return;
        }
        next->len = 0;
        next->next = NULL;
        if (b) b->next = next;
        hp->pend_tail = b = next;
    }
    b->items[b->len++] = h;
    if (!pending_head(hp)) __atomic_store_n(&hp->pend_head, b, __ATOMIC_RELEASE);
    pending_unlock(hp);
}

/* Single consumer on the owner M. Never call a destructor under pend_lock:
   it can allocate or publish more releases, including to an earlier M. */
static int pa_heap_drain_pending(PaHeap* hp) {
    if (hp->pend_draining) return 0;
    pending_lock(hp);
    PaPendingBatch* b = pending_head(hp);
    __atomic_store_n(&hp->pend_head, NULL, __ATOMIC_RELEASE);
    hp->pend_tail = NULL;
    pending_unlock(hp);
    if (!b) return 0;
    hp->pend_draining = 1;
    size_t count = 0;
    while (b) {
        PaPendingBatch* next = b->next;
        for (size_t i = 0; i < b->len; ++i) pa_rc_dec(b->items[i] + 1);
        count += b->len;
        free(b);
        b = next;
    }
    hp->pend_draining = 0;
    if (getenv("PYADAMAS_DEBUG_ROUTE"))
        fprintf(stderr, "[route] drain M=%lld n=%zu\n", (long long)pa_cur_m, count);
    return 1;
}

/* Shutdown only, with all workers quiescent. Cascading destruction can
   route work back to an owner already visited in the current pass. */
void pa_heap_drain_all(void) {
    if (!pa_heap_per_m_fast) return;
    int64_t saved = pa_cur_m;
    int progress;
    do {
        progress = 0;
        for (int m = 0; m < 16; ++m) {
            PaHeap* hp = pa_heap_at(m);
            if (!pending_head(hp)) continue;
            pa_cur_m = m;
            progress |= pa_heap_drain_pending(hp);
        }
    } while (progress);
    pa_cur_m = saved;
}

/* Shared index tables for cross-M objects (chan/vt handles).
   Lookups check the current M table first, then the shared table. */
static struct PyAdamasLeafPage* g_shared_leaf_page_tab[LEAF_BUCKETS];
static struct RcPageEnt* g_shared_rc_page_tab;
static size_t g_shared_rc_page_cap;
static size_t g_shared_rc_page_fill;
static size_t g_shared_rc_page_live;
/* Temporary index table selector: 0 = current M, 1 = shared. */
/* Must be TLS under M>1 concurrent index access. */
PA_MT_TLS int idx_ctx_shared;

/* Guards only the shared index tables under M>1; per-M tables are owner-only. */
#if defined(_WIN32)
static SRWLOCK g_shared_idx_lock = SRWLOCK_INIT;
#else
#include <pthread.h>
static pthread_mutex_t g_shared_idx_lock = PTHREAD_MUTEX_INITIALIZER;
#endif
static inline void shared_idx_lock(void) {
#if defined(_WIN32)
    if (pa_mt_concurrent_mode()) AcquireSRWLockExclusive(&g_shared_idx_lock);
#else
    if (pa_mt_concurrent_mode()) pthread_mutex_lock(&g_shared_idx_lock);
#endif
}
static inline void shared_idx_unlock(void) {
#if defined(_WIN32)
    if (pa_mt_concurrent_mode()) ReleaseSRWLockExclusive(&g_shared_idx_lock);
#else
    if (pa_mt_concurrent_mode()) pthread_mutex_unlock(&g_shared_idx_lock);
#endif
}

#define leaf_page_tab (*(idx_ctx_shared ? &g_shared_leaf_page_tab : &pa_heap()->leaf_page_tab))
#define rc_page_tab (*(idx_ctx_shared ? &g_shared_rc_page_tab : &pa_heap()->rc_page_tab))
#define rc_page_cap (*(idx_ctx_shared ? &g_shared_rc_page_cap : &pa_heap()->rc_page_cap))
#define rc_page_fill (*(idx_ctx_shared ? &g_shared_rc_page_fill : &pa_heap()->rc_page_fill))
#define rc_page_live (*(idx_ctx_shared ? &g_shared_rc_page_live : &pa_heap()->rc_page_live))

/* Non-zero during GC phases so pa_rc_dec adjusts counts instead of freeing. */
#define GC_PHASE_NONE 0
#define GC_PHASE_TRIAL 1
#define GC_PHASE_RESTORE 2
#define GC_PHASE_SWEEP 3
/* During incremental mark, defer zero-RC frees to gc_pend instead of freeing immediately. */
#define GC_PHASE_INCR_MARK 4
int pa_gc_phase_fast;   /* Exported alias of gc_phase for inline inc/dec. */
#define gc_phase pa_gc_phase_fast
/* Major GC uses mark-sweep; minor GC uses trial-deletion. */

/* Minor triggers on young allocations; major triggers on allocations since the last major. */
/* Consecutive zero-free major cycles for trigger backoff. */

/* Allocation-site step budgets measured in object counts. */
#define GC_MARK_BUDGET 64
/* Larger than mark budget to amortize per-step call overhead at allocation sites. */
#define GC_SWEEP_BUDGET 512
/* Allocations between incremental GC steps to amortize gc_incr_step calls. */
#define GC_INCR_STRIDE 16
/* Sets smaller than this sweep synchronously. */
#define GC_INCR_MIN_SET 20000

/* Incremental state: 0 = idle, 1 = marking, 2 = sweeping. */
/* Default: sync mark + incremental sweep for large sets; incr mark uses sync sweep. */
int gc_incr_mark_on;
int pa_gc_incr_mark_fast;
/* Accumulates only actual step durations, excluding mutator time between allocations. */
PA_MT_TLS double gc_incr_ms, gc_major_ms;
PA_MT_TLS size_t gc_major_size;
PA_MT_TLS int64_t gc_major_freed;
PA_MT_TLS int64_t gc_incr_calls, gc_incr_objs;
double gc_now_ms(void);
/* Defer frees of secondary buffers during marking (no lock). */
#define GC_DEFER_CAP 4096
static __thread void* gc_defer_buf[GC_DEFER_CAP];
static __thread size_t gc_defer_len;

int pa_gc_mark_active(void) { return gc_incr_state == 1; }

void pa_gc_defer_free(void* q) {
    if (!q) return;
    if (gc_defer_len < GC_DEFER_CAP) { gc_defer_buf[gc_defer_len++] = q; return; }
    free(q);
}

void gc_defer_flush(void) {
    for (size_t i = 0; i < gc_defer_len; ++i) free(gc_defer_buf[i]);
    gc_defer_len = 0;
}

void gc_incr_step(void);
void gc_free_body(PyAdamasRc* h);
void gc_alloc_black(PyAdamasRc* h);
static void rc_leaf_free(PyAdamasRc* h, void* p);

void gc_collect(int major);
void gc_pend_add(int64_t v);
void gc_mark(uintptr_t v);   /* Used by the deletion barrier. */

static void young_add(PyAdamasRc* h) {
    if (young_len == young_cap) {
        size_t ncap = young_cap ? young_cap * 2 : 1024;
        PyAdamasRc** ns = (PyAdamasRc**)realloc(young_buf, sizeof(PyAdamasRc*) * ncap);
        if (!ns) panic_c("out of memory");
        young_buf = ns;
        young_cap = ncap;
    }
    h->young_idx = (uint32_t)young_len;
    h->marked = (uint8_t)PYADAMAS_RC_YOUNG;
    young_buf[young_len++] = h;
}

static void young_del(PyAdamasRc* h) {
    size_t i = (size_t)h->young_idx;
    if (i >= young_len || young_buf[i] != h) return;
    size_t last = --young_len;
    if (i != last) {
        PyAdamasRc* m = young_buf[last];
        young_buf[i] = m;
        m->young_idx = (uint32_t)i;
    }
    h->marked = 0;
}

/* Child-reference handling during GC:
   - trial: decrement young members;
   - restore: increment young members for surviving edges;
   - sweep: skip young members (already decremented), defer old edges to pending. */
/* Forward declaration: string release clears its codepoint index and returns to pool. */
void str_pool_put(PyAdamasRc* h);

void gc_phase_dec(PyAdamasRc* h, void* p) {
    if (gc_phase == GC_PHASE_TRIAL) {
        if (h->marked & PYADAMAS_RC_YOUNG) h->rc--;
        return;
    }
    if (gc_phase == GC_PHASE_RESTORE) {
        if (h->marked & PYADAMAS_RC_YOUNG) h->rc++;
        return;
    }
    if (gc_phase == GC_PHASE_INCR_MARK) {
        if (gc_incr_mark_on) {
            /* Yuasa deletion barrier (shade-on-delete) during incremental mark:
   - rc > 1: decrement normally;
   - rc == 1: shade into gc_work, set DEFER to prevent duplicate enqueue,
     record in gc_pend, and keep rc at 1 until gc_incr_finish runs. */
            if (h->rc > 1) { h->rc--; return; }
            if (!(h->marked & PYADAMAS_RC_DEFER)) {
                h->marked |= PYADAMAS_RC_DEFER;
                gc_mark((uintptr_t)p);
                gc_pend_add((int64_t)(uintptr_t)p);
            }
            return;   /* Keep rc at 1 until cycle finish. */
        }
        /* Without incremental mark, enqueue all zero-RC drops for gc_incr_finish. */
        gc_pend_add((int64_t)(uintptr_t)p);
        return;
    }
    if (h->marked & PYADAMAS_RC_UNTRACKED) {
        if (h->rc > 0 && --h->rc == 0) {
            if (__builtin_expect(pa_weak_hook != NULL, 0)) pa_weak_hook(p);
            rc_index_del(h);
            if (h->kind == PYADAMAS_RC_STR) str_pool_put(h);
            else PA_DBG_FREE(h);
        }
        return;
    }
    /* Index leaves are outside the GC set; free them immediately on sweep release. */
    if (h->marked & PYADAMAS_RC_LEAF) {
        if (h->rc > 0 && --h->rc == 0) rc_leaf_free(h, p);
        return;
    }
    if (gc_mark_sweep) {
        if ((h->marked & PYADAMAS_RC_MARK) && h->rc > 0) h->rc--;
        return;
    }
    if (h->marked & PYADAMAS_RC_YOUNG) return;
    gc_pend_add((int64_t)(uintptr_t)p);
}

/* Non-zero when the unknown-value RC index is disabled (exact-RC mode).
   Exported so rt_internal.h inline probes can check it directly. */
int rc_index_off;

/* Optional weakref destruction hook; NULL when weakrefs are unused. */
void (*pa_weak_hook)(void*);
/* Readonly mode skips container index updates while keeping lookups working.
   Used only when the compiler proves no container unknown-pointer probes occur. */
int rc_index_readonly;

/* In exact-RC mode (index off), acyclic leaves bypass the GC chain and use marked=UNTRACKED. */
int gc_untracked_leaves;

/* Sticky flag set once any non-immortal untracked/leaf object is created.
   When 0, pa_gc_shutdown can skip the release pass over tracked edges. */
int gc_untracked_seen;

/* Toggle (PYADAMAS_RC_FASTPATH, default 1) for the same-page put cache,
   non-atomic single-threaded GC counters, and shutdown release-pass skip. */
int rc_fastpath_on = 1;

/* When set (disabled by PYADAMAS_GC_CONSERVATIVE=1), str/float/anyint leaves
   skip GC tracking while retaining index membership. */
int gc_leaf_mode;

/* RC/GC statistics toggle (PYADAMAS_RC_STATS=1). */
int pa_rc_stats_on_fast;   /* Exported alias of rc_stats_on for inline fast paths. */
#define rc_stats_on pa_rc_stats_on_fast
PA_MT_TLS int64_t stat_rc_inc;
PA_MT_TLS int64_t stat_rc_inc_unknown;
PA_MT_TLS int64_t stat_rc_dec;
PA_MT_TLS int64_t stat_rc_dec_unknown;
PA_MT_TLS int64_t stat_rc_temp;
PA_MT_TLS int64_t stat_rc_cleanup;
PA_MT_TLS int64_t stat_rc_free;
PA_MT_TLS int64_t stat_gc_runs;
PA_MT_TLS int64_t stat_gc_minor;
PA_MT_TLS int64_t stat_gc_major;
PA_MT_TLS int64_t stat_gc_freed;
PA_MT_TLS int64_t stat_gc_live;
PA_MT_TLS int64_t stat_take_calls;
PA_MT_TLS int64_t stat_take_steps;

/* Diagnostic switches (PYADAMAS_GC_STATS, PYADAMAS_GC_CONSERVATIVE), read once in pa_gc_init. */
int gc_stats_on;
int gc_conservative;
/* GC strategy selector (PYADAMAS_GC_STRATEGY); individual env vars take precedence. */
const char* gc_strategy_name = "rc+gen";
int gc_off_req;
int gc_thread_req;
/* Non-zero during conservative root scanning so newly reached objects record CONS. */
PA_MT_TLS int gc_cons_phase;
PA_MT_TLS int gc_cons_src;  /* 0 = temp area, 1 = unknown slots, 2 = registers */
PA_MT_TLS int64_t gc_cons_objs[3];
PA_MT_TLS int64_t gc_cons_bytes[3];
static __thread int64_t gc_stat_frames;
static __thread int64_t gc_stat_slots;
static __thread int64_t gc_stat_temp_words_full;
static __thread int64_t gc_stat_temp_words_scanned;
static __thread int64_t gc_stat_reg_words;
static __thread int64_t gc_stat_runs;
static __thread int64_t gc_stat_minor;
static __thread int64_t gc_stat_major;
static __thread double gc_stat_total_ms;
static __thread double gc_stat_max_ms;
static __thread int64_t gc_stat_cons_objs_total[3];
static __thread int64_t gc_stat_cons_bytes_total[3];

/* Record an object discovered only via conservative roots (once via CONS bit). */
void gc_cons_note(PyAdamasRc* h) {
    if (h->marked & PYADAMAS_RC_CONS) return;
    h->marked |= PYADAMAS_RC_CONS;
    gc_cons_objs[gc_cons_src] += 1;
    gc_cons_bytes[gc_cons_src] += h->size + PYADAMAS_RC_HDR;
}

void gc_stats_roots(int with_regs) {
    gc_stat_frames = 0;
    gc_stat_slots = 0;
    gc_stat_temp_words_full = 0;
    gc_stat_temp_words_scanned = 0;
    for (PyAdamasFrame* f = pa_frame_top; f; f = f->prev) {
        gc_stat_frames++;
        gc_stat_slots += f->n;
        if (f->scan_words <= 0 || !f->scan_base) continue;
        gc_stat_temp_words_full += f->scan_words;
        if (f->scan_mask && !gc_conservative) {
            int64_t n = 0;
            for (int64_t w = 0; w < f->scan_words; ++w)
                n += (int64_t)((f->scan_mask[w >> 6] >> (w & 63)) & 1);
            gc_stat_temp_words_scanned += n;
        } else {
            gc_stat_temp_words_scanned += f->scan_words;
        }
    }
    /* jmp_buf is scanned as machine words; divide by 8 to avoid array-sizeof warnings. */
    gc_stat_reg_words = with_regs ? (int64_t)(sizeof(jmp_buf) / 8) : 0;
}

void gc_stats_report(int major, size_t n_set, int64_t freed, double ms) {
    gc_stat_runs++;
    if (major) gc_stat_major++;
    else gc_stat_minor++;
    gc_stat_total_ms += ms;
    if (ms > gc_stat_max_ms) gc_stat_max_ms = ms;
    int64_t cons_objs = 0, cons_bytes = 0;
    for (int i = 0; i < 3; ++i) {
        cons_objs += gc_cons_objs[i];
        cons_bytes += gc_cons_bytes[i];
        gc_stat_cons_objs_total[i] += gc_cons_objs[i];
        gc_stat_cons_bytes_total[i] += gc_cons_bytes[i];
    }
    fprintf(stderr,
            "[gcstats] #%lld %s %.3fms set=%zu freed=%lld live_objs=%zu "
            "live_bytes=%lld\n",
            (long long)gc_stat_runs, major ? "major" : "minor", ms, n_set,
            (long long)freed, gc_tracked_count, (long long)old_bytes);
    fprintf(stderr,
            "[gcstats]   roots frames=%lld slots=%lld temp_words=%lld/%lld "
            "reg_words=%lld mask=%s\n",
            (long long)gc_stat_frames, (long long)gc_stat_slots,
            (long long)gc_stat_temp_words_scanned,
            (long long)gc_stat_temp_words_full, (long long)gc_stat_reg_words,
            gc_conservative ? "off(conservative)"
                            : ((gc_stat_temp_words_full > gc_stat_temp_words_scanned)
                                   ? "on" : "none"));
    fprintf(stderr,
            "[gcstats]   cons_kept %lld objs / %lld bytes "
            "(temp=%lld/%lld slot=%lld/%lld reg=%lld/%lld)\n",
            (long long)cons_objs, (long long)cons_bytes,
            (long long)gc_cons_objs[0], (long long)gc_cons_bytes[0],
            (long long)gc_cons_objs[1], (long long)gc_cons_bytes[1],
            (long long)gc_cons_objs[2], (long long)gc_cons_bytes[2]);
}

void gc_stats_dump(void) {
    fprintf(stderr,
            "[gcstats] strategy=%s total runs=%lld minor=%lld major=%lld total_ms=%.3f "
            "avg_ms=%.3f max_ms=%.3f\n",
            gc_strategy_name, (long long)gc_stat_runs, (long long)gc_stat_minor,
            (long long)gc_stat_major, gc_stat_total_ms,
            gc_stat_runs ? gc_stat_total_ms / (double)gc_stat_runs : 0.0,
            gc_stat_max_ms);
    fprintf(stderr,
            "[gcstats] cons_kept total=%lld objs / %lld bytes "
            "(temp=%lld/%lld slot=%lld/%lld reg=%lld/%lld)\n",
            (long long)(gc_stat_cons_objs_total[0] + gc_stat_cons_objs_total[1] +
                        gc_stat_cons_objs_total[2]),
            (long long)(gc_stat_cons_bytes_total[0] + gc_stat_cons_bytes_total[1] +
                        gc_stat_cons_bytes_total[2]),
            (long long)gc_stat_cons_objs_total[0],
            (long long)gc_stat_cons_bytes_total[0],
            (long long)gc_stat_cons_objs_total[1],
            (long long)gc_stat_cons_bytes_total[1],
            (long long)gc_stat_cons_objs_total[2],
            (long long)gc_stat_cons_bytes_total[2]);
    /* Subset of total_ms spent in allocation-driven incremental steps. */
    fprintf(stderr, "[gcstats] incremental_ms=%.3f calls=%lld objs=%lld\n",
            gc_incr_ms, (long long)gc_incr_calls, (long long)gc_incr_objs);
}

void rc_stats_dump(void) {
    fprintf(stderr,
            "[rc] inc=%lld inc_unknown=%lld dec=%lld dec_unknown=%lld temp=%lld "
            "cleanup=%lld free=%lld gc_runs=%lld gc_minor=%lld gc_major=%lld "
            "gc_freed=%lld gc_live=%lld take=%lld take_steps=%lld\n",
            (long long)stat_rc_inc, (long long)stat_rc_inc_unknown,
            (long long)stat_rc_dec,
            (long long)stat_rc_dec_unknown, (long long)stat_rc_temp,
            (long long)stat_rc_cleanup, (long long)stat_rc_free,
            (long long)stat_gc_runs, (long long)stat_gc_minor,
            (long long)stat_gc_major, (long long)stat_gc_freed,
            (long long)stat_gc_live, (long long)stat_take_calls,
            (long long)stat_take_steps);
}

/* Short-string freelist: 8-byte size classes up to STR_POOL_MAX_SIZE. */
#define STR_POOL_MAX_SIZE 128
#define STR_POOL_CLASSES (STR_POOL_MAX_SIZE / 8)
/* Give small classes (<= STR_POOL_SMALL_LIMIT) higher capacity to absorb short-string churn. */
#define STR_POOL_MAX_PER_CLASS 64
#define STR_POOL_MAX_SMALL 512
#define STR_POOL_SMALL_LIMIT 40
PA_MT_TLS PyAdamasRc* str_pool[STR_POOL_CLASSES];
PA_MT_TLS int str_pool_count[STR_POOL_CLASSES];

static int str_pool_class(int64_t size) {
    if (size <= 0 || size > STR_POOL_MAX_SIZE) return -1;
    return (int)((size + 7) / 8) - 1;
}

static PA_DBG_UNUSED PyAdamasRc* str_pool_get(int64_t size) {
    int c = str_pool_class(size);
    if (c < 0 || !str_pool[c]) return NULL;
    PyAdamasRc* h = str_pool[c];
    str_pool[c] = h->next;
    str_pool_count[c]--;
    return h;
}

/* Leaf slots keep the public pointer and all codegen offsets intact.
   [characters incl. NUL, rounded to 16][RC suffix:16][str:32].
   The last 16 character bytes are the inactive next/prev union, never
   shared with a neighbour. young_idx is free because leaves never age. */
#define STR_SLAB_BYTES 32768u
/* One geometry per 16-byte class; 255-byte payloads still leave over
   a hundred independently reclaimable slots per 32 KiB page. */
#define STR_SLAB_CLASSES 16u
#define STR_SLOT_FIXED (sizeof(PyAdamasStr) + sizeof(PyAdamasRc) - offsetof(PyAdamasRc, rc))
_Static_assert(STR_SLOT_FIXED == 48, "compact string metadata");
typedef struct StrSlab {
    struct StrSlab *next, *prev;
    PyAdamasRc* recycled;
    void** indices;
    uint32_t used, live, slots, stride;
} StrSlab;
_Static_assert(sizeof(StrSlab) % 16 == 0, "slot alignment");
static __thread StrSlab* str_partial[STR_SLAB_CLASSES];
static int str_slab_on, str_views_on;
int pa_strvec_enabled;

#if defined(__SANITIZE_ADDRESS__)
#include <sanitizer/asan_interface.h>
#define SLAB_POISON(p,n) __asan_poison_memory_region((p),(n))
#define SLAB_RESTORE(p,n) __asan_unpoison_memory_region((p),(n))
#else
#define SLAB_POISON(p,n) ((void)0)
#define SLAB_RESTORE(p,n) ((void)0)
#endif

static inline StrSlab* str_slab_of(PyAdamasRc* h) {
    return (StrSlab*)((char*)h - h->young_idx);
}

/* Do not charge ASCII strings for an index pointer. Allocate the page
   side table only on a real Unicode index request, never on release. */
void** pa_str_slab_index(PyAdamasRc* h, int create) {
    StrSlab* page = str_slab_of(h);
    if (!page->indices && create) page->indices = calloc(page->slots, sizeof(void*));
    if (!page->indices) return NULL;
    return &page->indices[(h->young_idx - sizeof(*page)) / page->stride];
}

static inline void str_unlist(StrSlab** first, StrSlab* page) {
    if (page->prev) page->prev->next = page->next;
    else *first = page->next;
    if (page->next) page->next->prev = page->prev;
}

static inline void str_discard_page(StrSlab* page) {
    free(page->indices);
    SLAB_RESTORE(page, STR_SLAB_BYTES);
    free(page);
}

static inline __attribute__((always_inline)) PyAdamasRc* str_take_slot(unsigned c) {
    StrSlab** first = &str_partial[c];
    StrSlab* page = *first;
    if (__builtin_expect(!page, 0)) {
#if defined(__SANITIZE_ADDRESS__)
        page = calloc(1, STR_SLAB_BYTES);
#else
        page = malloc(STR_SLAB_BYTES);
#endif
        if (!page) panic_c("out of memory");
        unsigned stride = STR_SLOT_FIXED + 16 * (c+1);
        *page = (StrSlab){.stride=stride, .slots=(STR_SLAB_BYTES-sizeof(*page))/stride};
        SLAB_POISON(page+1, STR_SLAB_BYTES - sizeof(*page));
        *first = page;
    }
    PyAdamasRc* h = page->recycled;
    if (h) {
        SLAB_RESTORE((char*)h - c*16, page->stride);
        page->recycled = h->next;
    } else {
        unsigned off = sizeof(*page) + page->used++ * page->stride;
        SLAB_RESTORE((char*)page + off, page->stride);
        h = (PyAdamasRc*)((char*)page + off + 16*c);
        h->young_idx = off + 16*c;
        h->size = page->stride - sizeof(PyAdamasRc);
        h->kind = PYADAMAS_RC_STR;
    }
    if (++page->live == page->slots) str_unlist(first, page);
    return h;
}

void str_return_slot(PyAdamasRc* h) {
    StrSlab* page = str_slab_of(h);
    unsigned c = (page->stride - STR_SLOT_FIXED)/16 - 1;
    StrSlab** first = &str_partial[c];
    if (__builtin_expect(page->live-- == page->slots, 0)) {
        page->prev = NULL;
        page->next = *first;
        if (*first) (*first)->prev = page;
        *first = page;
    }
    /* Drop empty pages immediately except the sole partially available page. */
    if (__builtin_expect(!page->live && (page->prev || page->next), 0)) {
        str_unlist(first, page);
        str_discard_page(page);
        return;
    }
    h->next = page->recycled;
    page->recycled = h;
    SLAB_POISON((char*)h - 16*c, page->stride);
}

void str_slab_shutdown(void) {
    for (unsigned i=0; i<STR_SLAB_CLASSES; ++i) {
        StrSlab* page = str_partial[i];
        if (page && !page->live) {
            str_unlist(&str_partial[i], page);
            str_discard_page(page);
        }
    }
}

/* Only the storage selected at construction owns an optional index. */
void str_cp_index_free(PyAdamasStr* s) {
    void** slot = pa_str_index_slot(s, 0);
    if (slot && *slot) {
        free(*slot);
        *slot = NULL;
    }
}

void str_pool_put(PyAdamasRc* h) {
    /* Both index builders bypass byte-addressable strings. */
    PyAdamasStr* s = (PyAdamasStr*)(h + 1);
    if (s->pub != s->len) str_cp_index_free(s);
    if (h->marked & PYADAMAS_STR_SPECIAL) {
        if (!pa_str_is_view(h)) {
            str_return_slot(h);
            return;
        }
        PyAdamasStr* owner = *(PyAdamasStr**)(s + 1);
        pa_rc_dec(owner);
    }
    /* Debug builds free directly so canary/guard checks run. */
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    int c = str_pool_class(h->size);
    int64_t cap = ((c + 1) * 8 <= STR_POOL_SMALL_LIMIT) ? STR_POOL_MAX_SMALL
                                                       : STR_POOL_MAX_PER_CLASS;
    if (c < 0 || str_pool_count[c] >= cap) {

        free(h);
        return;
    }
    h->next = str_pool[c];
    h->prev = NULL;
    str_pool[c] = h;
    str_pool_count[c]++;
}

/* Fast path for SSO leaf strings in single-M exact-RC mode with diagnostics off.
   Falls back to rc_alloc_core whenever any precondition is false. */
#define STR_SSO_OBJ_SIZE ((int64_t)sizeof(PyAdamasStr))
#define STR_SSO_CLASS ((int)((STR_SSO_OBJ_SIZE + 7) / 8) - 1)

/* Cached SSO fast-path flag, initialized once in pa_static_strs_init; 0 uses generic path. */
int pa_str_sso_fast;

/* Small-object pooled fast-path switch (also gated by PYADAMAS_STR_ALLOC_FAST=0). */
int pa_alloc_fast;

static inline int str_sso_fast_ok(void) {
#ifdef PYADAMAS_ALLOC_DEBUG
    /* Debug layout is incompatible with freelists. */
    return 0;
#else
    return pa_str_sso_fast;
#endif
}

/* Compute fast-path flags once in pa_static_strs_init. */
void pa_str_fast_mode_init(void) {
#ifdef PYADAMAS_ALLOC_DEBUG
    pa_str_sso_fast = 0;
#else
    /* Resolve mstat_on here so the fast path does not depend on a prior generic alloc. */
    if (mstat_on < 0) mstat_on = getenv("PYADAMAS_VT_STATS") ? 1 : 0;
    const int diag_on = pa_diag_rc_init();
    pa_str_sso_fast = (gc_untracked_leaves && rc_index_off && !pa_heap_per_m_fast &&
                       mstat_on == 0 && diag_on == 0 && rc_stats_on == 0)
                          ? 1
                          : 0;
    pa_alloc_fast = pa_str_sso_fast;
    if (pa_alloc_fast) {
        const char* e = getenv("PYADAMAS_STR_ALLOC_FAST");
        if (e != NULL && e[0] == '0' && e[1] == '\0') pa_alloc_fast = 0;
    }
    const char* slabs = getenv("PYADAMAS_STR_SLAB");
    const char* views = getenv("PYADAMAS_STR_VIEWS");
    const char* fast = getenv("PYADAMAS_STR_ALLOC_FAST");
    int compact = gc_leaf_mode && !pa_heap_per_m_fast && !pa_rc_atomic_enabled &&
                  !mstat_on && !diag_on && !rc_stats_on && (!fast || strcmp(fast,"0"));
    str_slab_on = compact && (!slabs || strcmp(slabs,"0"));
    str_views_on = compact && (!views || strcmp(views,"0"));
    const char* packed = getenv("PYADAMAS_STR_VECTOR");
    pa_strvec_enabled = compact && pa_str_sso_fast && (!packed || strcmp(packed,"0"));
    const char* spans = getenv("PYADAMAS_TEXT_SPAN");
    const char* region = getenv("PYADAMAS_TEXT_REGION");
    const char* reuse = getenv("PYADAMAS_DICT_REUSE");
    pa_text_span_on = pa_strvec_enabled && (!spans || strcmp(spans,"0"));
    pa_region_on = pa_strvec_enabled && (!region || strcmp(region,"0"));
    pa_probe_reuse_on = pa_strvec_enabled && (!reuse || strcmp(reuse,"0"));
#endif
}

/* A bounded first tier amortizes very short lifetimes without pinning
   sparsely populated slabs in the ordinary free list. Once exhausted,
   misses go to compact pages; only standalone blocks enter str_pool. */
PA_MT_TLS unsigned str_sso_budget = STR_POOL_MAX_SMALL;
static inline PyAdamasStr* str_sso_alloc_fast(void) {
    PyAdamasRc* h = str_pool_get(STR_SSO_OBJ_SIZE);
    if (__builtin_expect(!h, 0)) {
        if (str_slab_on) {
            if (!str_sso_budget) return NULL;
            str_sso_budget--;
        }
        h = (PyAdamasRc*)PA_DBG_MALLOC(STR_SSO_OBJ_SIZE);
        if (!h) panic_c("out of memory");
        h->size = (uint32_t)STR_SSO_OBJ_SIZE;
        h->kind = (uint8_t)PYADAMAS_RC_STR;
    }
    h->rc = 1;
    h->pad = (uint16_t)pa_cur_m;
    /* Unlinked: str_allocate fills str_inline, not a list of GC links. */
    h->marked = PYADAMAS_RC_UNTRACKED;
    gc_untracked_seen = 1;
    return (PyAdamasStr*)((char*)h + PYADAMAS_RC_HDR);
}

/* SSO leaf: fixed pool class; the first link becomes available again on release. */
void str_sso_free_fast(PyAdamasRc* h) {
    if (__builtin_expect(str_pool_count[STR_SSO_CLASS] >= STR_POOL_MAX_SMALL, 0)) {
        PA_DBG_FREE(h);
        return;
    }
    h->next = str_pool[STR_SSO_CLASS];
    h->prev = NULL;
    str_pool[STR_SSO_CLASS] = h;
    str_pool_count[STR_SSO_CLASS]++;
}

/* Pooled fast path for non-SSO short strings; returns NULL to fall back to rc_alloc. */
PyAdamasStr* pa_str_alloc_pool_fast(int64_t total) {
    if (!pa_alloc_fast || total <= 0) return NULL;
    int64_t alloc_size = (total + 7) & ~(int64_t)7;
    if (alloc_size > STR_POOL_MAX_SIZE) return NULL;
    PyAdamasRc* h = str_pool_get(alloc_size);
    if (__builtin_expect(!h, 0)) {
        h = (PyAdamasRc*)PA_DBG_MALLOC(alloc_size);
        if (!h) panic_c("out of memory");
        h->size = (uint32_t)alloc_size;
        h->kind = (uint8_t)PYADAMAS_RC_STR;
    }
    h->rc = 1;
    h->pad = (uint16_t)pa_cur_m;
    /* The caller initializes the live str_index member. */
    h->marked = PYADAMAS_RC_UNTRACKED;
    gc_untracked_seen = 1;
    return (PyAdamasStr*)((char*)h + PYADAMAS_RC_HDR);
}

/* Freelist for PyAdamasList structs without inline buffers. */
#define LIST_POOL_MAX 64
PA_MT_TLS PyAdamasRc* list_pool;
PA_MT_TLS int list_pool_count;

/* Freelist for PyAdamasDict headers. */
#define DICT_POOL_MAX 256
/* Retain small dict buffers (cap<=64, icap<=128) in the pool node
   so rc_alloc_core can restore them after header initialization. */
PA_MT_TLS DictPoolNode dict_pool[DICT_POOL_MAX];
PA_MT_TLS int dict_pool_count;
static __thread DictPoolNode dict_last_got;

static PA_DBG_UNUSED PyAdamasRc* dict_pool_get(void) {
    if (!dict_pool_count) return NULL;
    DictPoolNode n = dict_pool[--dict_pool_count];
    dict_last_got = n;
    return n.h;
}

void dict_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    /* Debug build releases secondary buffers here before validating header canary. */
    PyAdamasDict* dd = (PyAdamasDict*)(h + 1);
    free(dd->entries);
    free(dd->order);
    free(dd->index);
    PA_DBG_FREE(h);
    return;
#endif
    PyAdamasDict* d = (PyAdamasDict*)(h + 1);
    DictPoolNode n;
    n.h = h;
    if (d->entries && d->order && d->cap <= 64 && d->icap <= 128) {
        n.entries = d->entries;
        n.order = d->order;
        n.index = d->index;
        n.cap = (int32_t)d->cap;
        n.icap = (int32_t)d->icap;
    } else {
        free(d->entries);
        free(d->order);
        free(d->index);
        n.entries = NULL;
        n.order = NULL;
        n.index = NULL;
        n.cap = 0;
        n.icap = 0;
    }
    if (dict_pool_count >= DICT_POOL_MAX) {
        free(n.entries);
        free(n.order);
        free(n.index);
        free(h);
        return;
    }
    dict_pool[dict_pool_count++] = n;
}

static PA_DBG_UNUSED PyAdamasRc* list_pool_get(void) {
    PyAdamasRc* h = list_pool;
    if (h) {
        list_pool = h->next;
        list_pool_count--;
    }
    return h;
}

/* Freelist for 8-byte CPYFLOAT boxes. */
#define FLOAT_BOX_POOL_MAX 1024
PA_MT_TLS PyAdamasRc* float_box_pool;
PA_MT_TLS int float_box_pool_count;

static PA_DBG_UNUSED PyAdamasRc* float_box_pool_get(void) {
    PyAdamasRc* h = float_box_pool;
    if (h) {
        float_box_pool = h->next;
        float_box_pool_count--;
    }
    return h;
}

void float_box_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    if (float_box_pool_count >= FLOAT_BOX_POOL_MAX) {
        free(h);
        return;
    }
    h->next = float_box_pool;
    h->prev = NULL;
    float_box_pool = h;
    float_box_pool_count++;
}

void list_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    if (list_pool_count >= LIST_POOL_MAX) {
        free(h);
        return;
    }
    h->next = list_pool;
    h->prev = NULL;
    list_pool = h;
    list_pool_count++;
}

/* Freelist for combined RC header + PyAdamasList + 8-slot inline buffer.
   Grown lists still return their header block here and revert to inline on reuse. */
#define LIST_INLINE_POOL_MAX 512
/* Exported for codegen tuple inline allocation; pool blocks keep fixed kind/size. */
PA_MT_TLS PyAdamasRc* pa_list_inline_pool;
PA_MT_TLS int pa_list_inline_pool_count;

static PA_DBG_UNUSED PyAdamasRc* list_inline_pool_get(void) {
    PyAdamasRc* h = pa_list_inline_pool;
    if (h) {
        pa_list_inline_pool = h->next;
        pa_list_inline_pool_count--;
    }
    return h;
}

void list_inline_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    if (pa_list_inline_pool_count >= LIST_INLINE_POOL_MAX) {
        free(h);
        return;
    }
    h->next = pa_list_inline_pool;
    h->prev = NULL;
    pa_list_inline_pool = h;
    pa_list_inline_pool_count++;
}

/* Fast path for 8-slot inline untracked lists (kind 0/4); payload fields filled by caller. */
PyAdamasList* pa_list_inline8_alloc_fast(void) {
    PyAdamasRc* h = pa_list_inline_pool;
    if (h) {
        pa_list_inline_pool = h->next;
        pa_list_inline_pool_count--;
    } else {
        h = (PyAdamasRc*)PA_DBG_MALLOC((int64_t)sizeof(PyAdamasList) +
                                       PYADAMAS_LIST_INLINE_BYTES);
        if (!h) panic_c("out of memory");
        h->size = (uint32_t)((int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE_BYTES);
        h->kind = (uint8_t)PYADAMAS_RC_LIST;
    }
    h->rc = 1;
    h->pad = (uint16_t)pa_cur_m;
    h->prev = NULL;
    h->next = NULL;
    h->marked = PYADAMAS_RC_UNTRACKED;
    gc_untracked_seen = 1;
    PyAdamasList* l = (PyAdamasList*)((char*)h + PYADAMAS_RC_HDR);
    l->cap = PYADAMAS_LIST_INLINE_CAP;
    l->data = list_inline_at(l);
    return l;
}

/* Dedicated freelist for clean inline integer tuples (PYADAMAS_RC_ITUPLE).
   Kept separate from pa_list_inline_pool so popped blocks preserve clean payload invariants. */
#define TUPLE_ITUP_POOL_MAX PA_TUPLE_ITUP_POOL_MAX
PA_MT_TLS PyAdamasRc* pa_tuple_itup_pool;
PA_MT_TLS int pa_tuple_itup_pool_count;

void tuple_itup_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    if (pa_tuple_itup_pool_count >= TUPLE_ITUP_POOL_MAX) {
        free(h);
        return;
    }
    h->next = pa_tuple_itup_pool;
    /* Consumers only read h->next on this pool; skip writing prev. */
    pa_tuple_itup_pool = h;
    pa_tuple_itup_pool_count++;
}

/* 4-slot inline list pool (separate from 8-slot because pool hits do not rewrite h->size). */
PA_MT_TLS PyAdamasRc* pa_list_inline4_pool;
PA_MT_TLS int pa_list_inline4_pool_count;

static PA_DBG_UNUSED PyAdamasRc* list_inline4_pool_get(void) {
    PyAdamasRc* h = pa_list_inline4_pool;
    if (h) {
        pa_list_inline4_pool = h->next;
        pa_list_inline4_pool_count--;
    }
    return h;
}

void list_inline4_pool_put(PyAdamasRc* h) {
#ifdef PYADAMAS_ALLOC_DEBUG
    PA_DBG_FREE(h);
    return;
#endif
    if (pa_list_inline4_pool_count >= LIST_INLINE_POOL_MAX) {
        free(h);
        return;
    }
    h->next = pa_list_inline4_pool;
    h->prev = NULL;
    pa_list_inline4_pool = h;
    pa_list_inline4_pool_count++;
}

/* Slab allocator for small class instances (8..128 bytes, 8-byte classes).
   Constraints:
   1. Strides are rounded up to 16 bytes for rc_index page-bitmap alignment.
   2. Payload sizes must be multiples of 8 (otherwise fall back to malloc).
   3. Disabled under PYADAMAS_ALLOC_DEBUG and ASan to preserve per-object checks.
   Disable at runtime with PYADAMAS_INST_POOL=0. */
#if defined(PYADAMAS_ALLOC_DEBUG) || defined(__SANITIZE_ADDRESS__)
#define PA_INST_POOL_OFF 1
#else
#define PA_INST_POOL_OFF 0
#endif

#if !PA_INST_POOL_OFF
#define INST_POOL_MAX_SIZE 128
#define INST_POOL_CLASSES (INST_POOL_MAX_SIZE / 8)
#define INST_SLAB_BLOCKS 64

static __thread PyAdamasRc* inst_pool[INST_POOL_CLASSES];
/* -1 = uninitialized, 0 = disabled, 1 = enabled. Lazy getenv on first refill
   avoids startup cost for programs that allocate no instances. */
static int pa_inst_pool_on = -1;

static inline size_t inst_pool_stride(int c) {
    return ((size_t)(c + 1) * 8 + (size_t)PYADAMAS_RC_HDR + 15) & ~(size_t)15;
}

static PyAdamasRc* inst_pool_refill(int c) {
    int on = pa_inst_pool_on;
    if (__builtin_expect(on < 0, 0)) {
        const char* e = getenv("PYADAMAS_INST_POOL");
        on = (e && e[0] == '0') ? 0 : 1;
        pa_inst_pool_on = on;
    }
    /* Recheck local `on` (not the global): under M>1 another thread may flip
   pa_inst_pool_on to 0 concurrently; returning slab memory would be invalidly freed. */
    if (!on) return NULL;
    size_t stride = inst_pool_stride(c);
    char* slab = (char*)malloc(stride * INST_SLAB_BLOCKS);
    if (!slab) panic_c("out of memory");
    for (int i = 0; i < INST_SLAB_BLOCKS; ++i) {
        PyAdamasRc* b = (PyAdamasRc*)(slab + (size_t)i * stride);
        b->size = (uint32_t)((c + 1) * 8);
        b->kind = (uint8_t)PYADAMAS_RC_INSTANCE;
        b->next = inst_pool[c];
        inst_pool[c] = b;
    }
    PyAdamasRc* h = inst_pool[c];
    inst_pool[c] = h->next;
    return h;
}

static inline PyAdamasRc* inst_pool_get(int64_t size) {
    int c = (int)(size >> 3) - 1;
    PyAdamasRc* h = inst_pool[c];
    if (__builtin_expect(h == NULL, 0)) return inst_pool_refill(c);
    inst_pool[c] = h->next;
    return h;
}

/* Returns 0 if block does not belong to the instance pool (caller calls free). */
int inst_pool_put(PyAdamasRc* h) {
    int64_t size = (int64_t)h->size;
    if (__builtin_expect(pa_inst_pool_on != 1 || size < 8 ||
                             size > INST_POOL_MAX_SIZE || (size & 7) != 0,
                         0))
        return 0;
    int c = (int)(size >> 3) - 1;
    h->next = inst_pool[c];
    h->prev = NULL;
    inst_pool[c] = h;
    return 1;
}
#endif /* !PA_INST_POOL_OFF */

static void rc_index_put_ctx(PyAdamasRc* h);
static void rc_index_del_ctx(PyAdamasRc* h);
static int rc_index_has_ctx(PyAdamasRc* h);

/* put/del route by h->pad (shared vs current M). has checks current M then shared
   because its argument may not be a valid pointer and must not be dereferenced. */
void rc_index_put(PyAdamasRc* h) {
    if (!pa_heap_per_m_fast) { rc_index_put_ctx(h); return; }
    int saved = idx_ctx_shared;
    idx_ctx_shared = pa_rc_is_shared(h);
    if (idx_ctx_shared) shared_idx_lock();
    rc_index_put_ctx(h);
    if (idx_ctx_shared) shared_idx_unlock();
    idx_ctx_shared = saved;
}

void rc_index_del(PyAdamasRc* h) {
    if (!pa_heap_per_m_fast) { rc_index_del_ctx(h); return; }
    int saved = idx_ctx_shared;
    idx_ctx_shared = pa_rc_is_shared(h);
    if (idx_ctx_shared) shared_idx_lock();
    rc_index_del_ctx(h);
    if (idx_ctx_shared) shared_idx_unlock();
    idx_ctx_shared = saved;
}

/* Readonly mode still registers leaves in the page bitmap so pa_unknown_is_heap
   does not misclassify untracked leaves (strings, kind-0 tuples) as non-heap. */
void rc_index_put_leaf(PyAdamasRc* h) {
    if (rc_index_off) return;
    int saved_ro = rc_index_readonly;
    rc_index_readonly = 0;
    rc_index_put(h);
    rc_index_readonly = saved_ro;
}

void rc_index_del_leaf(PyAdamasRc* h) {
    if (rc_index_off) return;
    int saved_ro = rc_index_readonly;
    rc_index_readonly = 0;
    rc_index_del(h);
    rc_index_readonly = saved_ro;
}

int rc_index_has(PyAdamasRc* h) {
    if (!pa_heap_per_m_fast) return rc_index_has_ctx(h);
    int saved = idx_ctx_shared;
    idx_ctx_shared = 0;
    int r = rc_index_has_ctx(h);
    if (!r) { idx_ctx_shared = 1; shared_idx_lock(); r = rc_index_has_ctx(h); shared_idx_unlock(); }
    idx_ctx_shared = saved;
    return r;
}

/* Zero-RC release path for index leaves during GC sweep. */
static void rc_leaf_free(PyAdamasRc* h, void* p) {
    if (__builtin_expect(pa_weak_hook != NULL, 0)) pa_weak_hook(p);
    if (mstat_on > 0) {
        int msl = mstat_slot();
        mstat_free_n[msl]++;
        if ((int)h->pad != msl) mstat_cross_n[msl]++;
    }
    if (rc_stats_on) stat_rc_free++;
    if (__builtin_expect(pa_diag_rc_on != 0, 0)) pa_diag_rc_free(p, (int32_t)h->kind);
    /* __del__ must run before rc_unlink because inst_vtable checks rc_index_has. */
    if (pa_has_del_classes && h->kind == PYADAMAS_RC_INSTANCE) pa_instance_call_del(p);
    rc_unlink(h);
    if (pa_rc_dtor_of(h)) pa_rc_dtor_of(h)(p);
    if (h->kind == PYADAMAS_RC_STR) str_pool_put(h);
    else if (h->kind == PYADAMAS_RC_CPYFLOAT) float_box_pool_put(h);
    else PA_DBG_FREE(h);
}

/* Objects with no outgoing heap edges can bypass GC completely in exact-RC mode. */
static int rc_leaf_untracked(const PyAdamasRc* h) {
    if (!gc_untracked_leaves) return 0;
    if (h->kind == PYADAMAS_RC_STR) return 1;
    if (h->kind == PYADAMAS_RC_CPYFLOAT) return 1;
    if (h->kind == PYADAMAS_RC_ANYINT) return 1;
    if (h->kind == PYADAMAS_RC_RANGE) return 1;
    if (h->kind == PYADAMAS_RC_STRUCT) return 1;
    if (h->kind == PYADAMAS_RC_INSTANCE && !pa_rc_dtor_of(h) && !pa_rc_release_of(h)) return 1;
    return 0;
}

void panic_c(const char* msg);

/* Optional RC index diagnostics (PYADAMAS_RC_INDEX_STATS=1). */
static int rc_istats_on;
static __thread int64_t ist_has, ist_hash_hit, ist_leaf_hit, ist_miss;
static __thread int64_t ist_has_al16, ist_has_unal16, ist_has_leafmode;
static __thread int64_t ist_page_hit, ist_page_peak, ist_page_cap_peak;
/* Non-16-byte-aligned puts must only be immortal literals; heap objects must stay 0. */
static __thread int64_t ist_put_page, ist_put_lit, ist_put_unaligned_heap;
static __thread int64_t ist_miss_al, ist_miss_unal;
static __thread int64_t ist_probes;   /* Main table slot reads (including terminating empty slot). */
static __thread int64_t ist_probes_hit, ist_probes_miss;
static __thread int64_t ist_probe_hist[9];   /* Probe length histogram: 1..8+ steps. */
static __thread int64_t ist_put, ist_del;
static __thread int64_t ist_peak_cap, ist_peak_live, ist_peak_fill;
static __thread int64_t ist_leaf_pages, ist_leaf_pages_peak;
static __thread uintptr_t ist_min_page = (uintptr_t)-1, ist_max_page;

static void rc_istats_dump(void) {
    fprintf(stderr,
            "[rcidx] has=%lld al16=%lld unal16=%lld hash_hit=%lld "
            "leaf_queries=%lld leaf_hit=%lld miss=%lld\n",
            (long long)ist_has, (long long)ist_has_al16,
            (long long)ist_has_unal16, (long long)ist_hash_hit,
            (long long)ist_has_leafmode, (long long)ist_leaf_hit,
            (long long)ist_miss);
    double avg = ist_has ? (double)ist_probes / (double)ist_has : 0.0;
    fprintf(stderr, "[rcidx] main probes=%lld avg=%.3f hist=",
            (long long)ist_probes, avg);
    for (int i = 0; i < 8; ++i)
        fprintf(stderr, "%s%d:%lld", i ? " " : "", i + 1,
                (long long)ist_probe_hist[i]);
    fprintf(stderr, " 9+:%lld\n", (long long)ist_probe_hist[8]);
    fprintf(stderr,
            "[rcidx] hash: hit=%lld (%lld probes)  hash_miss_probes=%lld "
            "page_hit=%lld  leaf_hit=%lld  miss al/unal=%lld/%lld\n",
            (long long)ist_hash_hit, (long long)ist_probes_hit,
            (long long)ist_probes_miss, (long long)ist_page_hit,
            (long long)ist_leaf_hit, (long long)ist_miss_al,
            (long long)ist_miss_unal);
    fprintf(stderr,
            "[rcidx] put=%lld del=%lld peak cap=%lld live=%lld fill=%lld "
            "(load=%s)\n",
            (long long)ist_put, (long long)ist_del, (long long)ist_peak_cap,
            (long long)ist_peak_live, (long long)ist_peak_fill,
            ist_peak_cap ? "" : "-");
    if (ist_peak_cap)
        fprintf(stderr, "[rcidx] peak fill/cap=%.1f%%  live/cap=%.1f%%\n",
                100.0 * (double)ist_peak_fill / (double)ist_peak_cap,
                100.0 * (double)ist_peak_live / (double)ist_peak_cap);
    fprintf(stderr, "[rcidx] page_map: peak_live_pages=%lld peak_cap=%lld "
            "put(page/literal)=%lld/%lld unaligned_heap_put=%lld\n",
            (long long)ist_page_peak, (long long)ist_page_cap_peak,
            (long long)ist_put_page, (long long)ist_put_lit,
            (long long)ist_put_unaligned_heap);
    fprintf(stderr, "[rcidx] leaf pages live=%lld peak=%lld  "
            "page_span=%llu pages (min=%llu max=%llu)\n",
            (long long)ist_leaf_pages, (long long)ist_leaf_pages_peak,
            (unsigned long long)(ist_min_page == (uintptr_t)-1
                                     ? 0
                                     : ist_max_page - ist_min_page + 1),
            (unsigned long long)(ist_min_page == (uintptr_t)-1 ? 0 : ist_min_page),
            (unsigned long long)ist_max_page);
}

static void __attribute__((constructor(102))) rc_istats_init(void) {
    if (!getenv("PYADAMAS_RC_INDEX_STATS")) return;
    rc_istats_on = 1;
    atexit(rc_istats_dump);
}

/* Paged bitmap index for leaf objects (hash-index fallback mode).
   Tracks 16-byte-aligned headers via 4KB pages (256 slots, 4 x uint64 bits).
   8-byte-aligned static strings stay in the main hash table. */

#define LEAF_PAGE_CACHE_MAX 64

typedef struct PyAdamasLeafPage {
    struct PyAdamasLeafPage* next;
    uintptr_t base;
    int32_t live;
    uint64_t bits[LEAF_PAGE_WORDS];
} PyAdamasLeafPage;

static __thread PyAdamasLeafPage* leaf_page_cache;
static __thread int leaf_page_cache_count;

static inline size_t leaf_bucket(uintptr_t base) {
    uint64_t x = (uint64_t)(base >> LEAF_PAGE_SHIFT);
    x *= 0x9e3779b97f4a7c15ull;
    x ^= x >> 32;
    return (size_t)x & LEAF_BUCKET_MASK;
}

static PyAdamasLeafPage* leaf_page_new(void) {
    PyAdamasLeafPage* p = leaf_page_cache;
    if (p) {
        leaf_page_cache = p->next;
        leaf_page_cache_count--;
        return p;
    }
    p = (PyAdamasLeafPage*)malloc(sizeof(PyAdamasLeafPage));
    if (!p) panic_c("out of memory");
    return p;
}

static void leaf_page_release(PyAdamasLeafPage* p) {
    if (leaf_page_cache_count >= LEAF_PAGE_CACHE_MAX) {
        free(p);
        return;
    }
    p->next = leaf_page_cache;
    leaf_page_cache = p;
    leaf_page_cache_count++;
}

static inline int leaf_slot_ok(uintptr_t h) { return (h & 15) == 0; }

static void leaf_index_put(PyAdamasRc* h) {
    uintptr_t a = (uintptr_t)h;
    uintptr_t base = a & ~LEAF_PAGE_MASK;
    size_t b = leaf_bucket(base);
    PyAdamasLeafPage* pg = leaf_page_tab[b];
    while (pg && pg->base != base) pg = pg->next;
    if (!pg) {
        pg = leaf_page_new();
        pg->base = base;
        pg->live = 0;
        memset(pg->bits, 0, sizeof pg->bits);
        pg->next = leaf_page_tab[b];
        leaf_page_tab[b] = pg;
        if (rc_istats_on && ++ist_leaf_pages > ist_leaf_pages_peak)
            ist_leaf_pages_peak = ist_leaf_pages;
    }
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    uint64_t bit = (uint64_t)1 << (slot & 63);
    if (!(pg->bits[slot >> 6] & bit)) {
        pg->bits[slot >> 6] |= bit;
        pg->live++;
    }
}

static void leaf_index_del(PyAdamasRc* h) {
    uintptr_t a = (uintptr_t)h;
    uintptr_t base = a & ~LEAF_PAGE_MASK;
    size_t b = leaf_bucket(base);
    PyAdamasLeafPage** pp = &leaf_page_tab[b];
    PyAdamasLeafPage* pg = *pp;
    while (pg && pg->base != base) {
        pp = &pg->next;
        pg = pg->next;
    }
    if (!pg) return;
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    uint64_t bit = (uint64_t)1 << (slot & 63);
    if (!(pg->bits[slot >> 6] & bit)) return;
    pg->bits[slot >> 6] &= ~bit;
    if (--pg->live == 0) {
        *pp = pg->next;
        leaf_page_release(pg);
        if (rc_istats_on) ist_leaf_pages--;
    }
}

/* h may be an arbitrary integer offset; never dereference it. */
static int leaf_index_has(const PyAdamasRc* h) {
    uintptr_t a = (uintptr_t)h;
    uintptr_t base = a & ~LEAF_PAGE_MASK;
    PyAdamasLeafPage* pg = leaf_page_tab[leaf_bucket(base)];
    while (pg && pg->base != base) pg = pg->next;
    if (!pg) return 0;
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    return (int)((pg->bits[slot >> 6] >> (slot & 63)) & 1);
}

/* Run via atexit so the table outlives pa_rc_shutdown (which may call leaf_index_del). */
void leaf_index_shutdown(void) {
    /* Hoist table pointer outside the loop to avoid repeated TLS/pa_heap() lookups. */
    PyAdamasLeafPage** tab = leaf_page_tab;
    for (size_t i = 0; i < LEAF_BUCKETS; ++i) {
        PyAdamasLeafPage* pg = tab[i];
        while (pg) {
            PyAdamasLeafPage* nx = pg->next;
            free(pg);
            pg = nx;
        }
        tab[i] = NULL;
    }
    while (leaf_page_cache) {
        PyAdamasLeafPage* p = leaf_page_cache;
        leaf_page_cache = p->next;
        free(p);
    }
    leaf_page_cache_count = 0;
}

/* Unified page-bitmap RC index (default; PYADAMAS_RC_INDEX=hash selects legacy mode).
   16-byte-aligned heap headers are indexed in 4KB pages (256 slots = 4 uint64 words)
   stored in an open-addressed table (load <= 50%). Non-16-byte-aligned immortal literals
   fall back to the main hash table. put/del/has route identically by (addr & 15). */

#define RC_PAGE_EMPTY ((uintptr_t)0)   /* Empty slot (page base is never 0). */
#define RC_PAGE_TOMB ((uintptr_t)1)    /* Tombstone: page has no live objects. */

typedef struct RcPageEnt {
    uintptr_t base;                  /* Page base; 0 empty / 1 tombstone. */
    int32_t live;
    uint32_t pad_;
    uint64_t bits[LEAF_PAGE_WORDS];  /* 16-byte slot bitmap (256 bits). */
} RcPageEnt;

/* TLS last-page cache for consecutive rc_page_put calls on the same page.
   Invalidation rules:
   1. rc_page_rehash increments rc_page_gen_g to invalidate cached pointers.
   2. rc_page_del clears the cache when turning a page into a tombstone.
   3. Enabled only in single-heap non-atomic mode (M>1 falls back to rc_index_put). */
static __thread uintptr_t rc_put_cache_base;   /* 0 = empty cache (valid page bases are non-zero). */
static __thread RcPageEnt* rc_put_cache_ent;
static __thread uint32_t rc_put_cache_gen;
static uint32_t rc_page_gen_g = 1;             /* Incremented on each rehash (0 reserved for invalid). */


/* Resolves current-M vs shared table pointers once per index operation.
   Stores addresses of tab/cap/fill/live so pointers stay valid across rehash. */
typedef struct RcPageView {
    RcPageEnt** tab;
    size_t* cap;
    size_t* fill;
    size_t* live;
} RcPageView;

/* Temporarily undefine selection macros to access PaHeap fields directly. */
#undef rc_page_tab
#undef rc_page_cap
#undef rc_page_fill
#undef rc_page_live

static inline __attribute__((always_inline)) RcPageView rc_page_view(void) {
    RcPageView v;
    if (idx_ctx_shared) {
        v.tab = &g_shared_rc_page_tab;
        v.cap = &g_shared_rc_page_cap;
        v.fill = &g_shared_rc_page_fill;
        v.live = &g_shared_rc_page_live;
    } else {
        PaHeap* hp = pa_heap();
        v.tab = &hp->rc_page_tab;
        v.cap = &hp->rc_page_cap;
        v.fill = &hp->rc_page_fill;
        v.live = &hp->rc_page_live;
    }
    return v;
}

#define rc_page_tab (*(idx_ctx_shared ? &g_shared_rc_page_tab : &pa_heap()->rc_page_tab))
#define rc_page_cap (*(idx_ctx_shared ? &g_shared_rc_page_cap : &pa_heap()->rc_page_cap))
#define rc_page_fill (*(idx_ctx_shared ? &g_shared_rc_page_fill : &pa_heap()->rc_page_fill))
#define rc_page_live (*(idx_ctx_shared ? &g_shared_rc_page_live : &pa_heap()->rc_page_live))

static inline size_t rc_page_slot(uintptr_t base, size_t cap) {
    uint64_t x = (uint64_t)(base >> LEAF_PAGE_SHIFT);
    x *= 0x9e3779b97f4a7c15ull;
    x ^= x >> 32;
    return (size_t)x & (cap - 1);
}

static void rc_page_rehash(RcPageView* v, size_t ncap) {
    rc_page_gen_g++;   /* Invalidate cached page-entry pointers across rehash. */
    RcPageEnt* old = *v->tab;
    size_t ocap = *v->cap;
    RcPageEnt* nt = (RcPageEnt*)calloc(ncap, sizeof(RcPageEnt));
    if (!nt) panic_c("out of memory");
    *v->tab = nt;
    *v->cap = ncap;
    *v->fill = 0;
    if (rc_istats_on && (size_t)ist_page_cap_peak < ncap)
        ist_page_cap_peak = (int64_t)ncap;
    for (size_t i = 0; i < ocap; ++i) {
        if (old[i].base == RC_PAGE_EMPTY || old[i].base == RC_PAGE_TOMB) continue;
        size_t s = rc_page_slot(old[i].base, ncap);
        while (nt[s].base != RC_PAGE_EMPTY)
            s = (s + 1) & (ncap - 1);
        nt[s] = old[i];
        (*v->fill)++;
    }
    free(old);
}

/* Returns NULL if the page is not present. */
/* Force inline to keep page probing in hot put/has/del paths. */
static inline __attribute__((always_inline)) RcPageEnt* rc_page_find(const RcPageView* v,
                                                                     uintptr_t base) {
    const size_t cap = *v->cap;
    RcPageEnt* tab = *v->tab;
    size_t s = rc_page_slot(base, cap);
    for (;;) {
        RcPageEnt* e = &tab[s];
        if (e->base == base) return e;
        if (e->base == RC_PAGE_EMPTY) return NULL;
        s = (s + 1) & (cap - 1);
    }
}

static inline RcPageEnt* rc_page_obtain(const RcPageView* v, uintptr_t base) {
    const size_t cap = *v->cap;
    RcPageEnt* tab = *v->tab;
    size_t s = rc_page_slot(base, cap);
    size_t tomb = (size_t)-1;
    for (;;) {
        RcPageEnt* e = &tab[s];
        if (e->base == base) return e;
        if (e->base == RC_PAGE_EMPTY) break;
        if (e->base == RC_PAGE_TOMB && tomb == (size_t)-1) tomb = s;
        s = (s + 1) & (cap - 1);
    }
    if (tomb != (size_t)-1) s = tomb;   /* Reuse tombstone without increasing fill. */
    else (*v->fill)++;
    RcPageEnt* e = &tab[s];
    e->base = base;
    e->live = 0;
    memset(e->bits, 0, sizeof e->bits);
    (*v->live)++;
    return e;
}

static void rc_page_put(PyAdamasRc* h) {
    RcPageView v = rc_page_view();
    uintptr_t a = (uintptr_t)h;
    uintptr_t base = a & ~LEAF_PAGE_MASK;
    if (*v.cap == 0) {
        rc_page_rehash(&v, 64);
    } else if ((*v.fill + 1) * 2 >= *v.cap) {
        /* Compact in place when tombstones dominate; otherwise double capacity. */
        size_t ncap = (*v.live + 1) * 4 >= *v.cap ? *v.cap * 2 : *v.cap;
        rc_page_rehash(&v, ncap);
    }
    RcPageEnt* e = rc_page_obtain(&v, base);
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    uint64_t bit = (uint64_t)1 << (slot & 63);
    if (!(e->bits[slot >> 6] & bit)) {
        e->bits[slot >> 6] |= bit;
        e->live++;
    }
    /* Cache this page entry for consecutive same-page puts. */
    if (__builtin_expect(rc_fastpath_on, 1)) {
        rc_put_cache_base = base;
        rc_put_cache_ent = e;
        rc_put_cache_gen = rc_page_gen_g;
    }
    if (rc_istats_on && (size_t)ist_page_peak < *v.live)
        ist_page_peak = (int64_t)*v.live;
}

static void rc_page_del(PyAdamasRc* h) {
    RcPageView v = rc_page_view();
    if (*v.cap == 0) return;
    uintptr_t a = (uintptr_t)h;
    RcPageEnt* e = rc_page_find(&v, a & ~LEAF_PAGE_MASK);
    if (!e) return;
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    uint64_t bit = (uint64_t)1 << (slot & 63);
    if (!(e->bits[slot >> 6] & bit)) return;
    e->bits[slot >> 6] &= ~bit;
    if (--e->live == 0) {
        /* Zero bits defensively before marking the slot as a tombstone. */
        memset(e->bits, 0, sizeof e->bits);
        e->base = RC_PAGE_TOMB;
        (*v.live)--;
        /* Invalidate same-page cache so future allocations cannot write into a tombstone. */
        if (rc_put_cache_base == ((uintptr_t)h & ~LEAF_PAGE_MASK))
            rc_put_cache_base = 0;
    }
}

static int rc_index_bitmap;   /* Forward declaration; defined below (defaults to 1). */

/* Inline index removal for untracked objects on release. */
void untracked_index_del(PyAdamasRc* h) {
    if (rc_index_off || rc_index_readonly) return;
    if (rc_index_bitmap && ((uintptr_t)h & 15) == 0) {
        rc_page_del(h);
        return;
    }
    rc_index_del(h);
}

/* Fast-path index insertion using the TLS same-page cache (single-threaded bitmap mode). */
static inline __attribute__((always_inline)) void rc_index_put_hot(PyAdamasRc* h) {
    if (__builtin_expect(!rc_fastpath_on, 0)) {
        rc_index_put(h);
        return;
    }
    if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0 &&
                             rc_index_bitmap && !pa_heap_per_m_fast &&
                             !pa_rc_atomic_enabled && !rc_istats_on &&
                             (((uintptr_t)h & 15) == 0), 1)) {
        uintptr_t a = (uintptr_t)h;
        uintptr_t base = a & ~LEAF_PAGE_MASK;
        if (__builtin_expect(base == rc_put_cache_base &&
                                 rc_put_cache_gen == rc_page_gen_g, 1)) {
            RcPageEnt* e = rc_put_cache_ent;
            size_t slot = (a & LEAF_PAGE_MASK) >> 4;
            uint64_t bit = (uint64_t)1 << (slot & 63);
            if (!(e->bits[slot >> 6] & bit)) {
                e->bits[slot >> 6] |= bit;
                e->live++;
            }
            return;
        }
    }
    rc_index_put(h);
}

/* h may be an arbitrary integer offset; never dereference it. */
static inline int rc_page_has(const PyAdamasRc* h) {
    RcPageView v = rc_page_view();
    if (*v.cap == 0) return 0;
    uintptr_t a = (uintptr_t)h;
    const RcPageEnt* e = rc_page_find(&v, a & ~LEAF_PAGE_MASK);
    if (!e) return 0;
    size_t slot = (a & LEAF_PAGE_MASK) >> 4;
    return (int)((e->bits[slot >> 6] >> (slot & 63)) & 1);
}

/* Free via atexit so the table outlives pa_rc_shutdown. */
void rc_page_shutdown(void) {
    free(rc_page_tab);
    rc_page_tab = NULL;
    rc_page_cap = rc_page_fill = rc_page_live = 0;
}

/* Default to page bitmap; PYADAMAS_RC_INDEX=hash selects the legacy hash table. */
static int rc_index_bitmap = 1;

static void __attribute__((constructor(101))) rc_index_mode_init(void) {
    const char* m = getenv("PYADAMAS_RC_INDEX");
    if (m && m[0] && (m[0] == 'h' || m[0] == '0')) rc_index_bitmap = 0;
    /* Must outlive pa_rc_shutdown, which may trigger rc_index_del. */
    if (rc_index_bitmap) atexit(rc_page_shutdown);
}

/* Startup self-test (PYADAMAS_RC_INDEX_SELFTEST=1) verifying no false negatives,
   no stale hits after delete, and balanced live counts for synthetic and real objects. */
static void rc_selftest_dtor(void* p) { (void)p; }

static size_t rc_page_live_entries(void) {
    size_t n = 0;
    for (size_t i = 0; i < rc_page_cap; ++i) {
        uintptr_t b = rc_page_tab[i].base;
        if (b != RC_PAGE_EMPTY && b != RC_PAGE_TOMB) n++;
    }
    return n;
}

/* verbose=0 panics on failure only; >=1 prints a summary line. */
void rc_index_selftest(int verbose) {
    if (rc_index_off || rc_index_readonly) {
        if (verbose) fprintf(stderr, "[rcidx-selftest] skipped (index off)\n");
        return;
    }
    const size_t pages0 = rc_page_live;
    const size_t objs0 = rc_index_live;
    /* Synthetic addresses (bitmap mode only; hash mode dereferences kind). */
    enum { NSYNTH = 2048 };
    uintptr_t synth = (uintptr_t)0x6a6a00000000ull;
    int miss = 0, stale = 0;
    if (rc_index_bitmap) {
        for (int i = 0; i < NSYNTH; ++i)
            rc_index_put((PyAdamasRc*)(synth + (uintptr_t)i * 16));
        for (int i = 0; i < NSYNTH; ++i)
            if (!rc_index_has((PyAdamasRc*)(synth + (uintptr_t)i * 16))) miss++;
        for (int i = 0; i < NSYNTH; ++i)
            rc_index_del((PyAdamasRc*)(synth + (uintptr_t)i * 16));
        for (int i = 0; i < NSYNTH; ++i)
            if (rc_index_has((PyAdamasRc*)(synth + (uintptr_t)i * 16))) stale++;
    }
    /* Real objects across full alloc/link/unlink/free path. */
    enum { NREAL = 512 };
    PyAdamasRc* objs[NREAL];
    for (int i = 0; i < NREAL; ++i)
        objs[i] = (PyAdamasRc*)rc_alloc(8, rc_selftest_dtor, NULL,
                                        PYADAMAS_RC_OBJ) - 1;
    int rmiss = 0;
    for (int i = 0; i < NREAL; ++i)
        if (!rc_index_has(objs[i])) rmiss++;
    for (int i = 0; i < NREAL; ++i)
        pa_rc_dec((char*)objs[i] + PYADAMAS_RC_HDR);
    int rstale = 0;
    for (int i = 0; i < NREAL; ++i)
        if (rc_index_has(objs[i])) rstale++;
    const size_t pages1 = rc_page_live;
    const size_t objs1 = rc_index_live;
    const int ok = (miss == 0 && stale == 0 && rmiss == 0 && rstale == 0 &&
                    pages1 == pages0 && objs1 == objs0);
    if (verbose >= 1)
    fprintf(stderr,
            "[rcidx-selftest] %s mode=%s synth(%d) miss=%d stale=%d  real(%d) "
            "miss=%d stale=%d  live_pages %zu->%zu  live_objs %zu->%zu  "
            "entries=%zu\n",
            ok ? "PASS" : "FAIL", rc_index_bitmap ? "bitmap" : "hash", NSYNTH,
            miss, stale, NREAL, rmiss, rstale, pages0, pages1, objs0, objs1,
            rc_page_live_entries());
    if (!ok) panic_c("rc_index self-test failed");
}

/* Legacy open-addressed heap-object hash table (used for literals or hash mode). */
PyAdamasRc** rc_index;
size_t rc_index_cap;
size_t rc_index_fill;  /* Occupied slots (live + tombstones). */
size_t rc_index_live;  /* Live objects. */
PyAdamasRc* const RC_TOMB = (PyAdamasRc*)(intptr_t)-1;

size_t rc_index_slot(PyAdamasRc* h) {
    uint64_t x = (uint64_t)(uintptr_t)h >> 4;
    x *= 0x9e3779b97f4a7c15ull;
    x ^= x >> 29;
    return (size_t)x & (rc_index_cap - 1);
}

void rc_index_rehash(size_t ncap) {
    PyAdamasRc** old = rc_index;
    size_t ocap = rc_index_cap;
    rc_index = (PyAdamasRc**)calloc(ncap, sizeof(PyAdamasRc*));
    if (!rc_index) panic_c("out of memory");
    rc_index_cap = ncap;
    rc_index_fill = 0;
    for (size_t i = 0; i < ocap; ++i) {
        PyAdamasRc* h = old[i];
        if (!h || h == RC_TOMB) continue;
        size_t s = rc_index_slot(h);
        while (rc_index[s]) s = (s + 1) & (ncap - 1);
        rc_index[s] = h;
        rc_index_fill++;
    }
    free(old);
}

/* Legacy mode routing: 16-byte-aligned leaves go to leaf bitmap; others to main hash. */
static inline int rc_index_is_leaf_obj(const PyAdamasRc* h) {
    return gc_leaf_mode &&
           (h->kind == PYADAMAS_RC_STR || h->kind == PYADAMAS_RC_CPYFLOAT ||
            h->kind == PYADAMAS_RC_ANYINT) &&
           leaf_slot_ok((uintptr_t)h);
}

static void rc_hash_put(PyAdamasRc* h) {
    if (rc_index_cap == 0) {
        rc_index_rehash(64);
    } else if ((rc_index_fill + 1) * 10 >= rc_index_cap * 7) {
        /* Compact in place when tombstones dominate; otherwise double capacity. */
        size_t ncap = (rc_index_live + 1) * 10 >= rc_index_cap * 4
                          ? rc_index_cap * 2
                          : rc_index_cap;
        rc_index_rehash(ncap);
    }
    size_t s = rc_index_slot(h);
    size_t tomb = (size_t)-1;
    while (rc_index[s]) {
        if (rc_index[s] == RC_TOMB && tomb == (size_t)-1) tomb = s;
        s = (s + 1) & (rc_index_cap - 1);
    }
    if (tomb != (size_t)-1) {
        rc_index[tomb] = h;  /* Reuse tombstone without increasing fill. */
    } else {
        rc_index[s] = h;
        rc_index_fill++;
    }
    rc_index_live++;
    if (rc_istats_on) {
        if (rc_index_cap > (size_t)ist_peak_cap) ist_peak_cap = rc_index_cap;
        if (rc_index_live > (size_t)ist_peak_live) ist_peak_live = rc_index_live;
        if (rc_index_fill > (size_t)ist_peak_fill) ist_peak_fill = rc_index_fill;
    }
}

static void rc_index_put_ctx(PyAdamasRc* h) {
    if (rc_index_off || rc_index_readonly) return;
    if (rc_istats_on) {
        ist_put++;
        uintptr_t pg = (uintptr_t)h >> 12;
        if (pg < ist_min_page) ist_min_page = pg;
        if (pg > ist_max_page) ist_max_page = pg;
    }
    /* Bitmap mode routes strictly by 16-byte alignment; only literals fall back to hash. */
    if (rc_index_bitmap) {
        if (((uintptr_t)h & 15) == 0) {
            if (rc_istats_on) ist_put_page++;
            rc_page_put(h);
        } else {
            if (rc_istats_on && h->rc == PYADAMAS_RC_IMMORTAL) ist_put_lit++;
            /* Non-16-byte-aligned entries must be immortal literals; heap headers would be missed by the bitmap. */
            if (h->rc != PYADAMAS_RC_IMMORTAL) {
                if (rc_istats_on) ist_put_unaligned_heap++;
                panic_c("rc_index: 非 16 字节对齐的堆对象进入页位图索引");
            }
            rc_hash_put(h);
        }
        return;
    }
    /* Legacy mode: leaves go to leaf bitmap, others to main hash. */
    if (rc_index_is_leaf_obj(h)) {
        leaf_index_put(h);
        return;
    }
    rc_hash_put(h);
}

static void rc_hash_del(PyAdamasRc* h) {
    if (rc_index_cap == 0) return;
    size_t s = rc_index_slot(h);
    while (rc_index[s]) {
        if (rc_index[s] == h) {
            rc_index[s] = RC_TOMB;
            rc_index_live--;
            return;
        }
        s = (s + 1) & (rc_index_cap - 1);
    }
}

static void rc_index_del_ctx(PyAdamasRc* h) {
    if (rc_index_off || rc_index_readonly) return;
    if (rc_istats_on) ist_del++;
    if (rc_index_bitmap) {
        if (((uintptr_t)h & 15) == 0) rc_page_del(h);
        else rc_hash_del(h);
        return;
    }
    if (rc_index_is_leaf_obj(h)) {
        leaf_index_del(h);
        return;
    }
    rc_hash_del(h);
}

/* Main hash lookup (literals only in bitmap mode). */
static int rc_hash_has(PyAdamasRc* h) {
    if (rc_index_cap == 0) return 0;
    size_t s = rc_index_slot(h);
    size_t n = 0;
    while (rc_index[s]) {
        n++;
        if (rc_index[s] == h) {
            if (rc_istats_on) {
                ist_hash_hit++;
                ist_probes += n;
                ist_probes_hit += n;
                ist_probe_hist[n < 9 ? n - 1 : 8]++;
            }
            return 1;
        }
        s = (s + 1) & (rc_index_cap - 1);
    }
    if (rc_istats_on) {
        ist_probes += n + 1;
        ist_probes_miss += n + 1;
        ist_probe_hist[n < 8 ? n : 8]++;
    }
    return 0;
}

static int rc_index_has_ctx(PyAdamasRc* h) {
    if (rc_index_off) return 0;
    /* Reject RC_TOMB ((PyAdamasRc*)-1) so an unknown integer (v == 31) never matches a tombstone. */
    if (h == RC_TOMB) return 0;
    const int al16 = ((uintptr_t)h & 15) == 0;
    if (rc_istats_on) {
        ist_has++;
        if (al16) ist_has_al16++;
        else ist_has_unal16++;
    }
    int r;
    if (rc_index_bitmap) {
        /* Match put/del alignment routing exactly. */
        r = al16 ? rc_page_has(h) : rc_hash_has(h);
        if (rc_istats_on && r && al16) ist_page_hit++;
    } else {
        r = rc_hash_has(h);
        /* Legacy mode fallback: check leaf bitmap. */
        if (!r && gc_leaf_mode) {
            if (rc_istats_on) ist_has_leafmode++;
            r = leaf_index_has(h);
            if (rc_istats_on && r) ist_leaf_hit++;
        }
    }
    if (rc_istats_on && !r) {
        ist_miss++;
        if (al16) ist_miss_al++;
        else ist_miss_unal++;
    }
    return r;
}

/* Register static string literals (immortal, untracked) in the RC index for unknown probes. */
/* Register fast-path inline-pool tuples in the RC index when the module maintains an index. */
int64_t pa_tuple_inline_finish(int64_t base) {
    rc_index_put((PyAdamasRc*)(uintptr_t)base);
    return base + PYADAMAS_RC_HDR;
}

void pa_register_literals(void** objs, int64_t n) {
    for (int64_t i = 0; i < n; ++i) {
        if (!objs[i]) continue;
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)objs[i] - 1;
        if (rc_index_has(h)) continue;
        if (rc_index_readonly) rc_index_put_leaf(h);
        else rc_index_put(h);
    }
}

/* Conservative retain for unknown values; no-op for non-heap or immortal values. */
int64_t pa_rc_inc_unknown(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    if (!v) return 0;
    /* Reject low integer values before probing the RC index. */
    if ((uint64_t)v < 65536) return 0;
    if (rc_stats_on) stat_rc_inc_unknown++;
    /* Must match pa_rc_dec_unknown via pa_unknown_is_heap (including exact-RC fallback). */
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->rc == PYADAMAS_RC_IMMORTAL) return 1;
    if (gc_sweeping) {
        /* Mask out non-GC DEL_CALLED bit when checking sweep liveness. */
        if (h->marked & (uint8_t)~PYADAMAS_RC_DEL_CALLED) h->rc++;
        return 1;
    }
    if (h->rc <= 0) return 1;
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        __atomic_add_fetch(&h->rc, 1, __ATOMIC_SEQ_CST);
        return 1;
    }
    h->rc++;
    return 1;
}

void pa_rc_dec(void* p);

/* Conservative release for unknown values. */
/* Exact-RC fallback when rc_index is off: require 16-byte alignment, reject < 64KB,
   accept UNTRACKED leaves directly, and otherwise walk heap_head to avoid misidentifying ints. */
/* Keep inlined across dec_unknown and pa_unknown_is_heap_slow. */
static inline __attribute__((always_inline))
int unknown_is_heap(PyAdamasRc* h) {
    if (rc_index_has(h)) return 1;
    if (!rc_index_off) return 0;
    /* Reject small integers before alignment check (e.g. 336 is 16-byte aligned). */
    if ((uintptr_t)h < 65536) return 0;
    if (((uintptr_t)h & 15) != 0) return 0;
    /* In exact-RC mode, untracked leaves have marked == UNTRACKED (ignoring ITUPLE). */
    if ((h->marked & (uint8_t)~PYADAMAS_RC_ITUPLE) == PYADAMAS_RC_UNTRACKED) return 1;
    /* Walk heap_head for tracked objects. */
    for (PyAdamasRc* p = heap_head; p; p = p->next)
        if (p == h) return 1;
    return 0;
}

/* Out-of-line slow probe shared by pa_unknown_is_heap and dict saw_heap checks. */
int pa_unknown_is_heap_slow(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return unknown_is_heap(h);
}

void pa_rc_dec_unknown(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    if (!v) return;
    /* Reject low integer values before probing the RC index. */
    if ((uint64_t)v < 65536) return;
    if (rc_stats_on) stat_rc_dec_unknown++;
    if (!pa_unknown_is_heap(v)) return;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->rc == PYADAMAS_RC_IMMORTAL) return;
    pa_rc_dec((void*)(uintptr_t)v);
}

void pa_gc_collect(void);
void pa_gc_shutdown(void);
void pa_gc_unref_child(void* p);
void pa_gc_add_roots(void** roots, int64_t n_roots);
void dict_gc_release(void* p);

PyAdamasList* pa_list_new(int64_t cap, int64_t elem_kind);
void pa_list_buf_pool_shutdown(void);
void pa_sys_argv_shutdown(void);
void pa_exc_shutdown(void);
void pa_list_append(PyAdamasList* l, int64_t v, int64_t heap);

void panic_c(const char* msg) {
    fprintf(stderr, "pyadamas: runtime error: %s\n", msg);
    exit(1);
}

/* Allocate an acyclic object outside the GC chain and young_buf (managed by RC only). */
static void* rc_alloc_core(int64_t size, void (*dtor)(void*), void (*release)(void*),
                           int64_t kind, int64_t extra, int untracked, int leaf);

void* rc_alloc_untracked_ex(int64_t size, void (*dtor)(void*), void (*release)(void*),
                            int64_t kind, int64_t extra) {
    return rc_alloc_core(size, dtor, release, kind, extra, 1, 0);
}

/* Leaf-shaped object that still needs RC index membership (e.g. dict[str, scalar]). */
void* rc_alloc_leaf(int64_t size, void (*dtor)(void*), void (*release)(void*),
                    int64_t kind) {
    return rc_alloc_core(size, dtor, release, kind, 0, 0, 1);
}

void* rc_alloc_untracked(int64_t size, void (*dtor)(void*), void (*release)(void*),
                         int64_t kind) {
    return rc_alloc_untracked_ex(size, dtor, release, kind, 0);
}

void rc_link(PyAdamasRc* h) {
    if (rc_leaf_untracked(h)) {
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_UNTRACKED;
        gc_untracked_seen = 1;
        /* Keep index membership when the index is on so unknown probes still recognize it. */
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
        else if (rc_index_off == 0)
            rc_index_put_leaf(h);
        return;
    }
    /* Index leaf: excluded from GC chain/young_buf, retained in RC index. */
    if (gc_leaf_mode &&
        (h->kind == PYADAMAS_RC_STR || h->kind == PYADAMAS_RC_CPYFLOAT ||
         h->kind == PYADAMAS_RC_ANYINT)) {
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_LEAF;
        gc_untracked_seen = 1;
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
        else if (rc_index_off == 0)
            rc_index_put_leaf(h);
        return;
    }
    h->prev = NULL;
    h->next = heap_head;
    if (heap_head) heap_head->prev = h;
    heap_head = h;
    /* Single-threaded mode uses plain increments; M>1 or per-M heaps stay atomic. */
    if (__builtin_expect(!rc_fastpath_on || pa_rc_atomic_enabled || pa_heap_per_m_fast, 0)) {
        __atomic_add_fetch(&gc_tracked_count, 1, __ATOMIC_RELAXED);
        if (pa_rc_kind_is_obj_payload(h->kind) || h->kind == PYADAMAS_RC_INSTANCE)
            __atomic_add_fetch(&gc_conservative_count, 1, __ATOMIC_RELAXED);
    } else {
        gc_tracked_count++;
        if (pa_rc_kind_is_obj_payload(h->kind) || h->kind == PYADAMAS_RC_INSTANCE)
            gc_conservative_count++;
    }
    /* Guard rc_index_put_hot inline to avoid call overhead when the index is off. */
    if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
        rc_index_put_hot(h);
    young_add(h);
    gc_alloc_black(h);
}

void rc_unlink(PyAdamasRc* h) {
    if (h->marked & PYADAMAS_RC_UNTRACKED) {
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_del(h);
        else if (rc_index_off == 0)
            rc_index_del_leaf(h);
        return;
    }
    /* Index leaves only need index removal. */
    if (h->marked & PYADAMAS_RC_LEAF) {
        if (rc_index_readonly && rc_index_off == 0) rc_index_del_leaf(h);
        else rc_index_del(h);
        return;
    }
    /* Remove from young_buf outside GC; GC handles removal during collection. */
    if (!gc_phase) {
        if (h->marked & PYADAMAS_RC_YOUNG) young_del(h);
        else old_bytes -= h->size + PYADAMAS_RC_HDR;
    }
    if (h->prev) h->prev->next = h->next;
    else heap_head = h->next;
    if (h->next) h->next->prev = h->prev;
    /* Non-atomic accounting in single-threaded mode; atomic otherwise. */
    if (__builtin_expect(!rc_fastpath_on || pa_rc_atomic_enabled || pa_heap_per_m_fast, 0)) {
        __atomic_sub_fetch(&gc_tracked_count, 1, __ATOMIC_RELAXED);
        if (pa_rc_kind_is_obj_payload(h->kind) || h->kind == PYADAMAS_RC_INSTANCE)
            __atomic_sub_fetch(&gc_conservative_count, 1, __ATOMIC_RELAXED);
    } else {
        gc_tracked_count--;
        if (pa_rc_kind_is_obj_payload(h->kind) || h->kind == PYADAMAS_RC_INSTANCE)
            gc_conservative_count--;
    }
    /* Inline guard avoids call overhead when the index is off. */
    if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
        rc_index_del(h);
}

/* Promote an untracked/leaf object onto the GC heap chain (e.g. after gaining heap edges).
   No-op if already tracked. Does not alter rc. */
void pa_rc_track(void* p) {
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->marked & PYADAMAS_RC_LEAF) {
        /* Remove existing leaf entry before re-registering as tracked. */
        rc_index_del(h);
        h->marked = 0;
        rc_link(h);
        return;
    }
    if (!(h->marked & PYADAMAS_RC_UNTRACKED)) return;
    /* Remove prior index entry first: hash-index put is not deduplicated. */
    rc_index_del(h);
    h->marked = 0;
    rc_link(h);
}

void* rc_alloc(int64_t size, void (*dtor)(void*), void (*release)(void*),
                      int64_t kind) {
    return rc_alloc_core(size, dtor, release, kind, 0, 0, 0);
}

void* rc_alloc_ex(int64_t size, void (*dtor)(void*), void (*release)(void*),
                      int64_t kind, int64_t extra) {
    return rc_alloc_core(size, dtor, release, kind, extra, 0, 0);
}

static void* rc_alloc_core(int64_t size, void (*dtor)(void*), void (*release)(void*),
                           int64_t kind, int64_t extra, int untracked, int leaf) {
    /* Drain any cross-M deferred frees queued for this owner M. */
    if (__builtin_expect(pa_heap_per_m_fast && pending_head(pa_heap()), 0))
        pa_heap_drain_pending(pa_heap());
    if (size < 0) panic_c("negative allocation size");
    /* gc_need_check collapses GC readiness/threshold checks into a single load on the hot path. */
    if (__builtin_expect(__atomic_load_n(&gc_need_check, __ATOMIC_RELAXED), 0) && gc_ready && heap_head) {
        /* Mark assist: advance incremental GC work using a stride counter. */
        if (gc_incr_remaining > 0) {
            if (--gc_incr_remaining == 0) gc_incr_step();
        } else if (!gc_phase) {
            int need = (alloc_since_major >= major_threshold) ? 1
                     : (alloc_since_gc >= young_threshold ? 2 : 0);
            if (!pa_vt_gc_preempt_enabled()) {
                /* Default: only main M collects. */
                if (need == 1) gc_collect(1);
                else if (need == 2) gc_collect(0);
                else __atomic_store_n(&gc_need_check, 0, __ATOMIC_RELAXED);
            } else if (pa_cur_m != 0) {
                /* GC preempt mode: workers post remote collection requests for main M. */
                int m = (int)pa_cur_m;
                if (need && m > 0 && m < 16)
                    atomic_store_explicit(&gc_remote_req[m], 1, memory_order_release);
                __atomic_store_n(&gc_need_check, 0, __ATOMIC_RELAXED);
            } else {
                /* Main M collects requested worker heaps with pa_cur_m switched to the target M. */
                for (int m = 1; m < 16; ++m) {
                    if (!atomic_exchange_explicit(&gc_remote_req[m], 0, memory_order_acq_rel)) continue;
                    int64_t saved = pa_cur_m;
                    gc_remote_collect_tls = 1;
                    pa_cur_m = m;
                    gc_collect(1);
                    pa_cur_m = saved;
                    gc_remote_collect_tls = 0;
                }
                if (need == 1) gc_collect(1);
                else if (need == 2) gc_collect(0);
                else __atomic_store_n(&gc_need_check, 0, __ATOMIC_RELAXED);
            }
            /* Clear flag when no collection is needed; allocation accounting re-arms it at 7/8 threshold. */
        }
    }
    /* extra reserves trailing inline buffer bytes and counts toward GC accounting. */
    int64_t alloc_size = size + extra;
    PyAdamasRc* h = NULL;
#ifndef PYADAMAS_ALLOC_DEBUG
    /* Debug builds skip all freelists so canary/guard layout stays uniform. */
    if (kind == PYADAMAS_RC_LIST && size == (int64_t)sizeof(PyAdamasList))
        /* Check 8-slot pool first (hot path for empty/append-built lists). */
        h = extra == PYADAMAS_LIST_INLINE_BYTES ? list_inline_pool_get()
            : extra == PYADAMAS_LIST_INLINE4_BYTES ? list_inline4_pool_get()
            : list_pool_get();
    else if (kind == PYADAMAS_RC_STR) {
        if (size > 0 && size <= STR_POOL_MAX_SIZE) alloc_size = (size + 7) & ~(int64_t)7;
        h = str_pool_get(alloc_size);
    }
    else if (kind == PYADAMAS_RC_CPYFLOAT && size == (int64_t)sizeof(int64_t))
        h = float_box_pool_get();
    else if (kind == PYADAMAS_RC_DICT && size == (int64_t)sizeof(PyAdamasDict))
        h = dict_pool_get();
#if !PA_INST_POOL_OFF
    else if (kind == PYADAMAS_RC_INSTANCE && pa_inst_pool_on != 0 && size >= 8 &&
             size <= INST_POOL_MAX_SIZE && (size & 7) == 0)
        h = inst_pool_get(size);
#endif
#endif
    const int pooled = h != NULL;
    if (!h) {
        h = (PyAdamasRc*)PA_DBG_MALLOC(alloc_size);
        if (!h) panic_c("out of memory");
        h->size = (uint32_t)alloc_size;
        (void)dtor; (void)release;
        h->kind = (uint8_t)kind;
        PA_DBG_HEAD_INIT(h);
    }
    /* Pool hits reuse fixed kind/size without rewriting them;
   every pooled allocation site must keep kind/size constant per pool. */
    h->rc = 1;
    /* Always record owner M; mark shared cross-M objects with PA_PAD_SHARED_BASE | owner_m
   so final releases from another M still route back to the owning heap. */
    h->pad = (kind == PYADAMAS_RC_OBJ_CHAN || kind == PYADAMAS_RC_OBJ_VT)
                  ? (uint16_t)(PA_PAD_SHARED_BASE | (uint16_t)(pa_cur_m & 0xF))
                  : (uint16_t)pa_cur_m;
    if (mstat_on < 0) mstat_on = getenv("PYADAMAS_VT_STATS") ? 1 : 0;
    if (mstat_on) mstat_alloc_n[mstat_slot()]++;
    if (untracked) {
        /* Acyclic untracked allocation: skip heap chain and young_buf. */
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_UNTRACKED;
        gc_untracked_seen = 1;
        /* Retain index membership when index is active so unknown probes recognize it. */
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
        else if (rc_index_off == 0)
            rc_index_put_leaf(h);
    } else if (kind == PYADAMAS_RC_STR && gc_untracked_leaves) {
        /* Inline the exact-RC string leaf case to skip rc_link. */
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_UNTRACKED;
        gc_untracked_seen = 1;
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
        else if (rc_index_off == 0)
            rc_index_put_leaf(h);
    } else if (leaf && gc_leaf_mode) {
        /* Caller guarantees only leaf/scalar edges; upgrade via pa_rc_track if mutated. */
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_LEAF;
        gc_untracked_seen = 1;
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
    } else {
        h->marked = 0;
        rc_link(h);
    }
    /* Skip GC allocation counters when GC is off or object is untracked/leaf
   (acyclic leaves never trigger useful collections). */
    if (gc_ready && !untracked &&
        !(h->marked & (PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_LEAF))) {
        alloc_since_gc += alloc_size + PYADAMAS_RC_HDR;
        alloc_since_major += alloc_size + PYADAMAS_RC_HDR;
        /* Arm gc_need_check at 7/8 of either threshold. */
        if (alloc_since_major >= (major_threshold - major_threshold / 8) ||
            alloc_since_gc >= (young_threshold - young_threshold / 8))
            __atomic_store_n(&gc_need_check, 1, __ATOMIC_RELAXED);
    }
    void* p = (char*)h + sizeof(PyAdamasRc);
    /* LIST/STR/DICT constructors explicitly initialize all fields; skip memset. */
    if (kind != PYADAMAS_RC_LIST && kind != PYADAMAS_RC_STR &&
        kind != PYADAMAS_RC_DICT)
        memset(p, 0, (size_t)alloc_size);
    /* Restore pooled dict buffers (pa_dict_new checks entries != NULL). */
    if (kind == PYADAMAS_RC_DICT && pooled && dict_last_got.entries) {
        PyAdamasDict* d = (PyAdamasDict*)p;
        d->entries = dict_last_got.entries;
        d->order = dict_last_got.order;
        d->index = dict_last_got.index;
        d->cap = dict_last_got.cap;
        d->icap = dict_last_got.icap;
    } else if (kind == PYADAMAS_RC_DICT) {
        ((PyAdamasDict*)p)->entries = NULL;
    }
    /* Pass requested payload size (excluding header) to match ASan reporting. */
    /* Inline pa_diag_rc_on check to avoid function call when diagnostics are off. */
    if (__builtin_expect(pa_diag_rc_on != 0, 0)) pa_diag_rc_alloc(p, size, (int32_t)kind);
    return p;
}

void pa_print_cpy_value(int64_t v) {
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind == PYADAMAS_RC_CPYFLOAT) {
        double d;
        memcpy(&d, (void*)(uintptr_t)v, sizeof d);
        pa_print_f64(d);
        return;
    }
    PyAdamasStr* s = pa_repr_any(v);
    pa_print_str(s);
    pa_rc_dec(s);
}
/* Recursive print mutex under M>1 so multi-segment prints and nested error output do not interleave. */
#if defined(_WIN32)
static CRITICAL_SECTION pa_out_cs;
static INIT_ONCE pa_out_once = INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK pa_out_init_cb(PINIT_ONCE once, PVOID param, PVOID* ctx) {
    (void)once; (void)param; (void)ctx;
    InitializeCriticalSection(&pa_out_cs);
    return TRUE;
}
#else
static pthread_mutex_t pa_out_mutex;
static pthread_once_t pa_out_once = PTHREAD_ONCE_INIT;
static void pa_out_init(void) {
    pthread_mutexattr_t a;
    pthread_mutexattr_init(&a);
    pthread_mutexattr_settype(&a, PTHREAD_MUTEX_RECURSIVE);
    pthread_mutex_init(&pa_out_mutex, &a);
    pthread_mutexattr_destroy(&a);
}
#endif
void pa_print_lock(void) {
#if defined(_WIN32)
    if (pa_mt_concurrent_mode()) { InitOnceExecuteOnce(&pa_out_once, pa_out_init_cb, NULL, NULL); EnterCriticalSection(&pa_out_cs); }
#else
    if (pa_mt_concurrent_mode()) { pthread_once(&pa_out_once, pa_out_init); pthread_mutex_lock(&pa_out_mutex); }
#endif
}
void pa_print_unlock(void) {
#if defined(_WIN32)
    if (pa_mt_concurrent_mode()) LeaveCriticalSection(&pa_out_cs);
#else
    if (pa_mt_concurrent_mode()) pthread_mutex_unlock(&pa_out_mutex);
#endif
}

void pa_print_any(int64_t v) {
    if (pa_nanbox_on) {
        v = pa_nanbox_print_prep(v);
        if (!v) return;
    }
    if (pa_any_is_none(v)) {
        fputs("None", stdout);
        return;
    }
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)((uintptr_t)v - (uintptr_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_STR) {
            pa_print_str((PyAdamasStr*)(uintptr_t)v);
            return;
        }
        if (h->kind == PYADAMAS_RC_OBJ_PATH) {
            PyAdamasStr* ps = pa_path_str((PyAdamasPath*)(uintptr_t)v);
            pa_print_str(ps);
            pa_rc_dec(ps);
            return;
        }
        if (h->kind == PYADAMAS_RC_BIGINT) {
            PyAdamasStr* s = pa_big_str((PyAdamasBig*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
        if (h->kind == PYADAMAS_RC_CPYFLOAT || h->kind == PYADAMAS_RC_LIST ||
            h->kind == PYADAMAS_RC_DICT) {
            pa_print_cpy_value(v);
            return;
        }
        if (h->kind == PYADAMAS_RC_JSONNULL) {
            fputs("None", stdout);
            return;
        }
        if (h->kind == PYADAMAS_RC_JSONBOOL) {
            fputs(*(int64_t*)(uintptr_t)v ? "True" : "False", stdout);
            return;
        }
        if (h->kind == PYADAMAS_RC_ANYINT) {
            pa_print_i64(*(int64_t*)(uintptr_t)v);
            return;
        }
        if (pa_is_class_obj((void*)(uintptr_t)v)) {
            PyAdamasStr* s = pa_class_repr((void*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
        if (pa_lang_gaps_rt && h->kind == PYADAMAS_RC_OBJ_EXCVALUE &&
            ((PyAdamasExcValue*)(uintptr_t)v)->magic == PYADAMAS_EXCVAL_MAGIC) {
            PyAdamasStr* s = pa_exc_value_str((PyAdamasExcValue*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
        if (h->kind == PYADAMAS_RC_INSTANCE) {
            PyAdamasStr* s = pa_instance_str((void*)(uintptr_t)v, 0);
            if (!s) s = pa_instance_default_str((void*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
    }
    pa_print_i64(v);
}



PA_MT_TLS int64_t pa_dyn_boxret;  /* Box float return value when indirect caller expects unknown. */


PA_MT_TLS int64_t pa_dyn_argbox;  /* Marks float argument as already boxed for the current indirect call. */
PA_MT_TLS int64_t pa_dyn_ret_f64;  /* Caller expects raw double bit pattern as return value. */



/* A string leaf has no GC edges; its dormant links can hold a small value. */
#define STR_INLINE_MAX PYADAMAS_STR_INLINE_MAX

/* UTF-8 helpers: count non-continuation bytes ((b & 0xC0) != 0x80) so invalid
   byte sequences stay bounded and non-negative. */
/* Fast 8-byte ASCII check before falling back to byte-by-byte scanning. */
int64_t str_count_cp(const char* p, int64_t n) {
    int64_t k = 0;
    int64_t i = 0;
    while (i + 8 <= n) {
        uint64_t w;
        memcpy(&w, p + i, sizeof w);
        if (w & 0x8080808080808080ULL) break;   /* Non-ASCII byte found; fall back to scalar loop. */
        k += 8;
        i += 8;
    }
    for (; i < n; ++i)
        if (((unsigned char)p[i] & 0xC0) != 0x80) ++k;
    return k;
}

/* Return UTF-8 sequence length for lead byte b; invalid lead bytes count as 1. */
int str_seq_len(unsigned char b) {
    if (b < 0x80) return 1;
    if ((b & 0xE0) == 0xC0) return 2;
    if ((b & 0xF0) == 0xE0) return 3;
    if ((b & 0xF8) == 0xF0) return 4;
    return 1;
}

/* Lazy codepoint-to-byte index lives in runtime/rt_str.c; str_cp_index_free stays here for release. */

uint32_t str_cp_at(const PyAdamasStr* s, int64_t off, int* plen) {
    const unsigned char* p = (const unsigned char*)s->data + off;
    unsigned char b = p[0];
    int n = str_seq_len(b);
    int64_t remain = s->len - off;
    if (n > remain) n = (int)(remain > 0 ? remain : 1);
    uint32_t cp;
    switch (n) {
        case 2: cp = ((uint32_t)(b & 0x1F) << 6) | (uint32_t)(p[1] & 0x3F); break;
        case 3:
            cp = ((uint32_t)(b & 0x0F) << 12) | ((uint32_t)(p[1] & 0x3F) << 6) |
                 (uint32_t)(p[2] & 0x3F);
            break;
        case 4:
            cp = ((uint32_t)(b & 0x07) << 18) | ((uint32_t)(p[1] & 0x3F) << 12) |
                 ((uint32_t)(p[2] & 0x3F) << 6) | (uint32_t)(p[3] & 0x3F);
            break;
        default: cp = b; n = 1; break;
    }
    if (plen) *plen = n;
    return cp;
}

/* Step back from byte offset off to the start of the previous codepoint. */
int64_t str_prev_cp(const PyAdamasStr* s, int64_t off) {
    if (off <= 0) return 0;
    int64_t b = off - 1;
    while (b > 0 && ((unsigned char)s->data[b] & 0xC0) == 0x80) --b;
    return b;
}

int str_cp_bytes(uint32_t cp) {
    if (cp < 0x80) return 1;
    if (cp < 0x800) return 2;
    if (cp < 0x10000) return 3;
    return 4;
}

int str_cp_encode(uint32_t cp, char* out) {
    if (cp < 0x80) {
        out[0] = (char)cp;
        return 1;
    }
    if (cp < 0x800) {
        out[0] = (char)(0xC0 | (cp >> 6));
        out[1] = (char)(0x80 | (cp & 0x3F));
        return 2;
    }
    if (cp < 0x10000) {
        out[0] = (char)(0xE0 | (cp >> 12));
        out[1] = (char)(0x80 | ((cp >> 6) & 0x3F));
        out[2] = (char)(0x80 | (cp & 0x3F));
        return 3;
    }
    out[0] = (char)(0xF0 | (cp >> 18));
    out[1] = (char)(0x80 | ((cp >> 12) & 0x3F));
    out[2] = (char)(0x80 | ((cp >> 6) & 0x3F));
    out[3] = (char)(0x80 | (cp & 0x3F));
    return 4;
}

/* str_alloc_raw initializes pub to -1; callers must call str_seal or str_seal_n. */
/* On a leaf the two unused links hold either 15 bytes + NUL or the
   lazy Unicode index. Full GC needs those links: store short bytes in
   the tail, or reserve one pointer before a longer tail instead. */
static inline __attribute__((always_inline)) PyAdamasStr* str_allocate(int64_t len, int64_t cap) {
    if (len < 0) panic_c("negative string length");
    const int leaf = gc_untracked_leaves || gc_leaf_mode;
    const int small = len <= STR_INLINE_MAX;
    PyAdamasStr* s;
    char* bytes;
    if (small && cap == len && str_sso_fast_ok() && (s = str_sso_alloc_fast())) {
        bytes = ((PyAdamasRc*)s - 1)->str_inline;
    } else if (str_slab_on && (uint64_t)cap < STR_SLAB_CLASSES*16 && cap >= len &&
        !pa_rc_atomic_enabled && !__atomic_load_n(&gc_need_check, __ATOMIC_RELAXED)) {
        unsigned c = (unsigned)cap >> 4;
        PyAdamasRc* h = str_take_slot(c);
        h->rc = 1;
        h->pad = (uint16_t)pa_cur_m;
        h->marked = PYADAMAS_STR_SPECIAL | (gc_untracked_leaves ? PYADAMAS_RC_UNTRACKED : PYADAMAS_RC_LEAF);
        gc_untracked_seen = 1;
        if (__builtin_expect(!rc_index_off, 0)) {
            if (rc_index_readonly) rc_index_put_leaf(h);
            else rc_index_put_hot(h);
        }
        s = (PyAdamasStr*)(h + 1);
        bytes = (char*)h - c*16;
    } else if (small && leaf) {
        s = (PyAdamasStr*)rc_alloc(sizeof(*s), NULL, NULL, PYADAMAS_RC_STR);
        bytes = ((PyAdamasRc*)s - 1)->str_inline;
    } else {
        if (small || cap < len) cap = len;
        const int extra = !leaf && !small ? (int)sizeof(void*) : 0;
        if (cap > (int64_t)UINT32_MAX - (int64_t)sizeof(*s) - extra - 1)
            panic_c("string too large");
        const int64_t total = (int64_t)sizeof(*s) + extra + cap + 1;
        s = pa_str_alloc_pool_fast(total);
        if (!s) s = (PyAdamasStr*)rc_alloc(total, NULL, NULL, PYADAMAS_RC_STR);
        bytes = (char*)(s + 1) + extra;
        if (extra) *(void**)(s + 1) = NULL;
        else if (leaf) ((PyAdamasRc*)s - 1)->str_index = NULL;
    }
    s->pub = -1;
    s->len = len;
    s->chash = 0;
    s->data = bytes;
    bytes[len] = '\0';
    return s;
}

PyAdamasStr* str_alloc_raw(int64_t len) {
    return str_allocate(len, len);
}

PyAdamasStr* str_alloc_raw_cap(int64_t len, int64_t cap) {
    return str_allocate(len, cap);
}

/* A view owns a single, flat reference to a root string. The backing bytes
   must end at a real NUL, and the retained allocation must be proportionate
   to the slice. The view uses a normal leaf header with one owner word. */
PyAdamasStr* pa_str_suffix_view(PyAdamasStr* src, int64_t off, int64_t count) {
    int64_t n = src->len - off;
    if (!str_views_on || pa_rc_atomic_enabled || off <= 0 || n < (int64_t)sizeof(PyAdamasStr)) return NULL;
    PyAdamasRc* parent = (PyAdamasRc*)src - 1;
    if (pa_str_is_view(parent)) {
        src = *(PyAdamasStr**)(src + 1);
        parent = (PyAdamasRc*)src - 1;
    }
    if (parent->rc != PYADAMAS_RC_IMMORTAL) {
        if (parent->kind != PYADAMAS_RC_STR || !(parent->marked & (PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_LEAF))) return NULL;
        /* Compare with the original allocation, not the previous view. */
        if ((int64_t)parent->size - (int64_t)sizeof(*src) > 2*n || src->len > 2*n) return NULL;
    }
    if (src->data[src->len] != 0) return NULL;
    pa_rc_inc(src);
    PyAdamasStr* s = rc_alloc(STR_VIEW_SIZE, NULL, NULL, PYADAMAS_RC_STR);
    PyAdamasRc* h = (PyAdamasRc*)s - 1;
    h->marked |= PYADAMAS_STR_SPECIAL;
    h->str_index = NULL;
    *(PyAdamasStr**)(s + 1) = src;
    *s = (PyAdamasStr){.pub=count, .len=n, .data=src->data + (src->len-n)};
    return s;
}

/* In-place `s = s + t` append when *slot is uniquely owned (rc == 1) and fits;
   otherwise allocates with 2x growth headroom, copies, and drops the old value.
   Always consumes *slot and borrows b. */
void pa_str_iadd_slot(PyAdamasStr** slot, PyAdamasStr* b) {
    PyAdamasStr* a = *slot;
    int64_t blen = b ? b->len : 0;
    if (a) {
        PyAdamasRc* h = (PyAdamasRc*)a - 1;
        if (h->rc == 1 && h->kind == PYADAMAS_RC_STR) {
            int64_t cap;
            if (pa_str_is_view(h)) cap = -1;
            else if (h->marked & PYADAMAS_STR_SPECIAL)
                cap = (int64_t)h->size + PYADAMAS_RC_HDR - STR_SLOT_FIXED - 1;
            else if (a->data == h->str_inline) cap = STR_INLINE_MAX;
            else if (a->data == (const char*)(a + 1)) cap = h->size - (int64_t)sizeof(*a) - 1;
            else if (a->data == (const char*)(a + 1) + sizeof(void*))
                cap = h->size - (int64_t)sizeof(*a) - (int64_t)sizeof(void*) - 1;
            else cap = -1;
            if (blen <= cap - a->len) {
                str_cp_index_free(a);
                if (blen) memcpy((char*)a->data + a->len, b->data, (size_t)blen);
                a->len += blen;
                ((char*)a->data)[a->len] = '\0';
                if (a->pub >= 0 && (!b || b->pub == blen)) a->pub += blen;
                else a->pub = (int64_t)str_count_cp(a->data, a->len);
                a->chash = 0;
                return;
            }
        }
    }
    /* Allocate with 2x headroom for subsequent in-place appends. */
    int64_t alen = a ? a->len : 0;
    int64_t nlen = alen + blen;
    int64_t ncap = nlen * 2 + 16;
    PyAdamasStr* s = str_alloc_raw_cap(nlen, ncap);
    if (alen) memcpy((char*)s->data, a->data, (size_t)alen);
    if (blen) memcpy((char*)s->data + alen, b->data, (size_t)blen);
    ((char*)s->data)[nlen] = '\0';
    if ((!a || a->pub == alen) && (!b || b->pub == blen)) s->pub = nlen;
    else s->pub = (int64_t)str_count_cp(s->data, s->len);
    if (a) pa_rc_dec(a);
    *slot = s;
}

PyAdamasStr* str_seal(PyAdamasStr* s) {
    s->pub = str_count_cp(s->data, s->len);
    return s;
}

PyAdamasStr* str_seal_n(PyAdamasStr* s, int64_t pub) {
    if (pub < 0 || pub > s->len) panic_c("string seal: bad codepoint count");
    s->pub = pub;
    return s;
}

PyAdamasStr* str_new(const char* p, int64_t len) {
    PyAdamasStr* s = str_alloc_raw(len);
    memcpy((char*)s->data, p, (size_t)len);
    return str_seal(s);
}

PyAdamasStr* str_new_bytes(const char* p, int64_t len) {
    PyAdamasStr* s = str_alloc_raw(len);
    memcpy((char*)s->data, p, (size_t)len);
    s->pub = len;
    return s;
}

PyAdamasStr* str_new_ascii(const char* p, int64_t len) {
    PyAdamasStr* s = str_alloc_raw(len);
    memcpy((char*)s->data, p, (size_t)len);
    s->pub = len;
    return s;
}

PyAdamasStr* pa_str_from_cstr(const char* p) {
    if (!p) p = "";
    return str_new(p, (int64_t)strlen(p));
}

PyAdamasStr* pa_str_from_cstr_opt(const char* p) {
    if (!p) return NULL;
    return str_new(p, (int64_t)strlen(p));
}

/* Immortal interned single-byte strings and "True"/"False"/"None", registered in RC index. */
typedef struct {
    PyAdamasRc h;
    PyAdamasStr s;
    char c[8];
} PyAdamasStaticStr;

static PyAdamasStaticStr char_tab[256];
static PyAdamasStaticStr kw_true_s, kw_false_s, kw_none_s;
static int static_strs_ready;

/* Payload pointers for 256 single-byte entries, initialized by pa_static_strs_init in main prologue. */
PyAdamasStr* pa_char_tab[256];

/* Lazy immortal intern table for BMP single-codepoint strings (0x80..0xFFFF). */
static PyAdamasStr* cp_str_cache[0x10000];

/* Lazy immortal intern table for astral codepoints (>= 0x10000).
   Required by compiler contract: all single-codepoint lookups return immortal strings. */
typedef struct {
    uint32_t cp1;  /* codepoint + 1; 0 = empty slot */
    PyAdamasStr* s;
} PaAstralStrSlot;
static PaAstralStrSlot* astral_str_tab;
static uint32_t astral_str_cap;  /* Power of two. */
static uint32_t astral_str_cnt;

static uint32_t astral_str_hash(uint32_t cp) {
    cp ^= cp >> 16;
    cp *= 0x7feb352du;
    cp ^= cp >> 15;
    return cp;
}

static PyAdamasStr* astral_str_lookup(uint32_t cp) {
    if (astral_str_cap == 0) return NULL;
    const uint32_t mask = astral_str_cap - 1;
    uint32_t i = astral_str_hash(cp) & mask;
    for (;;) {
        if (astral_str_tab[i].cp1 == 0) return NULL;
        if (astral_str_tab[i].cp1 == cp + 1) return astral_str_tab[i].s;
        i = (i + 1) & mask;
    }
}

static void astral_str_rehash(uint32_t ncap) {
    PaAstralStrSlot* nt = (PaAstralStrSlot*)calloc((size_t)ncap, sizeof *nt);
    if (!nt) panic_c("out of memory");
    const uint32_t mask = ncap - 1;
    for (uint32_t k = 0; k < astral_str_cap; ++k) {
        if (astral_str_tab[k].cp1 == 0) continue;
        uint32_t i = astral_str_hash(astral_str_tab[k].cp1 - 1) & mask;
        while (nt[i].cp1 != 0) i = (i + 1) & mask;
        nt[i] = astral_str_tab[k];
    }
    free(astral_str_tab);
    astral_str_tab = nt;
    astral_str_cap = ncap;
}

static void astral_str_insert(uint32_t cp, PyAdamasStr* s) {
    if (astral_str_cap == 0) astral_str_rehash(64);
    else if ((astral_str_cnt + 1) * 4 >= astral_str_cap * 3) astral_str_rehash(astral_str_cap * 2);
    const uint32_t mask = astral_str_cap - 1;
    uint32_t i = astral_str_hash(cp) & mask;
    while (astral_str_tab[i].cp1 != 0) i = (i + 1) & mask;
    astral_str_tab[i].cp1 = cp + 1;
    astral_str_tab[i].s = s;
    ++astral_str_cnt;
}

/* Lazy immortal decimal-string cache for |v| < PA_INT_STR_CACHE_N (PYADAMAS_STR_INT_CACHE=0 disables). */
#define PA_INT_STR_CACHE_N 1000
static PyAdamasStr* int_str_cache[2 * PA_INT_STR_CACHE_N - 1];
int64_t pa_str_int_cache_limit;
/* Runtime fast-path toggles initialized once in static_strs_init (0 disables). */
int pa_rt_join_flat = 1;    /* PYADAMAS_JOIN_FLAT=0 disables single-pass byte join. */
int pa_rt_list_grow32 = 1;  /* PYADAMAS_LIST_GROW32=0 disables jumping from 8 to 32 slots. */
/* PYADAMAS_LIST_GROW64=0 disables jumping from 8 to 64 slots. */
int pa_rt_list_grow64 = 1;
int pa_rt_dec_imm4 = 1;     /* PYADAMAS_DEC_IMM4=0 disables 4-element immortal fast scan. */

static void static_str_init(PyAdamasStaticStr* e, const char* p, int64_t n, int64_t pub) {
    e->h.next = NULL;
    e->h.prev = NULL;
    e->h.rc = PYADAMAS_RC_IMMORTAL;
    e->h.size = (uint32_t)sizeof(PyAdamasStr);
    e->h.kind = (uint8_t)PYADAMAS_RC_STR;
    e->h.marked = (uint8_t)PYADAMAS_RC_UNTRACKED;
    e->s.len = n;
    e->s.pub = pub;
    memcpy(e->c, p, (size_t)n);
    e->c[n] = '\0';
    e->s.data = e->c;
    /* Static storage is immutable once published; precompute even for malloc-backed entries. */
    e->s.chash = pa_str_hash_bytes(e->s.data, n);
    if (!rc_index_off) {
        /* Register static strings even in readonly mode so unknown probes distinguish str from int. */
        if (rc_index_readonly) rc_index_put_leaf(&e->h);
        else rc_index_put(&e->h);
    }
}

static void static_strs_init(void) {
    /* 0x80..0xFF are initialized as slots for deterministic pa_char_str indexing; valid str codepoints use pa_cp_str. */
    for (int i = 0; i < 256; ++i) {
        char ch = (char)i;
        static_str_init(&char_tab[i], &ch, 1, i < 0x80 ? 1 : 0);
        pa_char_tab[i] = &char_tab[i].s;
    }
    static_str_init(&kw_true_s, "True", 4, 4);
    static_str_init(&kw_false_s, "False", 5, 5);
    static_str_init(&kw_none_s, "None", 4, 4);
    {
        const char* ic = getenv("PYADAMAS_STR_INT_CACHE");
        pa_str_int_cache_limit =
            (ic && ic[0] == '0' && ic[1] == '\0') ? 0 : PA_INT_STR_CACHE_N;
    }
    {
        const char* e = getenv("PYADAMAS_JOIN_FLAT");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_join_flat = 0;
        e = getenv("PYADAMAS_LIST_GROW32");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_list_grow32 = 0;
        e = getenv("PYADAMAS_LIST_GROW64");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_list_grow64 = 0;
        e = getenv("PYADAMAS_DEC_IMM4");
        if (e && e[0] == '0' && e[1] == '\0') pa_rt_dec_imm4 = 0;
    }
    {
        const char* hf = getenv("PYADAMAS_STR_HASH_FUSE");
        pa_env_str_fused = (hf && hf[0] == '1' && hf[1] == '\0');
    }
    /* Must run after pa_disable_unknown_index in the main prologue. */
    pa_str_fast_mode_init();
    static_strs_ready = 1;
}

static void static_strs_ensure(void) {
    if (!static_strs_ready) static_strs_init();
}

void pa_static_strs_init(void) { static_strs_ensure(); }

/* Non-ASCII codepoints must go through pa_cp_str. */
PyAdamasStr* pa_char_str(int64_t c) {
    static_strs_ensure();
    return &char_tab[(int)(c & 0xff)].s;
}

PyAdamasStr* pa_cp_str(uint32_t cp) {
    if (cp < 0x80) return pa_char_str((int64_t)cp);
    if (cp < 0x10000) {
        PyAdamasStr* hit = cp_str_cache[cp];
        if (hit) return hit;
    } else {
        PyAdamasStr* hit = astral_str_lookup(cp);
        if (hit) return hit;
    }
    char buf[4];
    int n = str_cp_encode(cp, buf);
    /* Immortal per compiler contract; registered in RC index for unknown probes. */
    PyAdamasStaticStr* e = (PyAdamasStaticStr*)malloc(sizeof *e);
    if (!e) panic_c("out of memory");
    static_str_init(e, buf, n, 1);
    if (cp < 0x10000) cp_str_cache[cp] = &e->s;
    else astral_str_insert(cp, &e->s);
    return &e->s;
}

PyAdamasStr* pa_str_true(void) {
    static_strs_ensure();
    return &kw_true_s.s;
}

PyAdamasStr* pa_str_false(void) {
    static_strs_ensure();
    return &kw_false_s.s;
}

PyAdamasStr* pa_str_none(void) {
    static_strs_ensure();
    return &kw_none_s.s;
}

/* Returns an immortal string (inc/dec and temp stack skip it). */
PyAdamasStr* pa_small_int_str(int64_t v) {
    int64_t slot = v >= 0 ? v : PA_INT_STR_CACHE_N + (-v - 1);
    PyAdamasStr* hit = int_str_cache[slot];
    if (__builtin_expect(hit != NULL, 1)) return hit;
    char buf[24];
    int64_t n = pa_i64_to_buf(buf, v);
    PyAdamasStaticStr* e = (PyAdamasStaticStr*)malloc(sizeof *e);
    if (!e) panic_c("out of memory");
    static_str_init(e, buf, n, n);
    int_str_cache[slot] = &e->s;
    return &e->s;
}

/* Generational cycle collector:
   - Minor collects young_buf via trial-deletion (old objects act as roots via real rc).
   - Major collects the full heap via mark-sweep.
   Trial-deletion steps: (1) decrement young children via release, (2) mark from rc > 0 roots,
   (3) restore surviving edges and promote, (4) sweep unmarked objects and defer old edges. */

void** gc_globals;
int64_t gc_n_globals;
int64_t gc_globals_cap;
uintptr_t gc_stack_top;
PyAdamasRc** gc_work;
size_t gc_work_len;
/* Work stack, set buffers, and deferred-release queues are reused across cycles. */


/* Set ready before init() so a failing module init does not retry infinitely. */
void pa_import_module(int64_t* ready, void (*init)(void)) {
    if (!ready || !init || *ready) return;
    *ready = 1;
    init();
}


/* Weakref side table (doubly linked list): target is unowned and cleared on target death via pa_weak_hook. */
typedef struct PaWeakRefObj {
    int64_t target;              /* Target payload; 0 = cleared. */
    struct PaWeakRefObj* next;
    struct PaWeakRefObj* prev;
    int shared;                  /* 1 = shared plain weakref node; 0 = dedicated entry. */
} PaWeakRefObj;

static PaWeakRefObj* pa_weakref_head;

/* Deferred release may keep zero-RC nodes alive before their dtor unlinks them. */
static int pa_weakref_matches(PaWeakRefObj* w, int64_t payload) {
    return w->target == payload && ((PyAdamasRc*)w - 1)->rc > 0;
}

static void pa_weakref_dtor(void* p) {
    PaWeakRefObj* w = (PaWeakRefObj*)p;
    if (w->prev) w->prev->next = w->next;
    else pa_weakref_head = w->next;
    if (w->next) w->next->prev = w->prev;
}

static void pa_weakref_target_dying(void* payload) {
    const int64_t pv = (int64_t)(uintptr_t)payload;
    /* Incremental sweep may resume mutator code before unlinking; never reuse a dying node. */
    for (PaWeakRefObj* w = pa_weakref_head; w; w = w->next)
        if (w->target == pv || w == payload) w->target = 0;
}

void pa_weakref_enable(void) {
    if (!pa_weak_hook) pa_weak_hook = pa_weakref_target_dying;
}

int64_t pa_weakref_new(int64_t payload, int64_t shared) {
    pa_weakref_enable();
    if (shared && payload) {
        for (PaWeakRefObj* w = pa_weakref_head; w; w = w->next) {
            if (w->shared && pa_weakref_matches(w, payload)) {
                pa_rc_inc(w);
                gc_write_barrier((int64_t)(uintptr_t)w);
                return (int64_t)(uintptr_t)w;
            }
        }
    }
    PaWeakRefObj* w = (PaWeakRefObj*)rc_alloc((int64_t)sizeof(PaWeakRefObj),
                                              pa_weakref_dtor, NULL,
                                              PYADAMAS_RC_WEAKREF);
    w->target = payload;
    w->shared = shared != 0;
    w->prev = NULL;
    w->next = pa_weakref_head;
    if (pa_weakref_head) pa_weakref_head->prev = w;
    pa_weakref_head = w;
    return (int64_t)(uintptr_t)w;
}

int64_t pa_weakref_get(int64_t refobj) {
    if (!refobj) return 0;
    int64_t target = ((PaWeakRefObj*)(uintptr_t)refobj)->target;
    /* Weak edges are unscanned, so resurrected targets must go through the write barrier. */
    gc_write_barrier(target);
    return target;
}

int64_t pa_weakref_count(int64_t payload) {
    if (!payload) return 0;  /* 0 is the cleared sentinel. */
    int64_t count = 0;
    for (PaWeakRefObj* w = pa_weakref_head; w; w = w->next)
        if (pa_weakref_matches(w, payload)) ++count;
    return count;
}

/* Self-test (PYADAMAS_WEAKREF_SELFTEST=1): verify invalidation on target release. */
void pa_weakref_selftest(void);
void pa_weakref_selftest(void) {
    PyAdamasStr* t = str_alloc_raw(3);
    int64_t ref = pa_weakref_new((int64_t)(uintptr_t)t, 1);
    if (pa_weakref_get(ref) == 0) {
        fprintf(stderr, "[weakref-selftest] FAIL: 目标存活时 ref 为空\n");
        return;
    }
    int64_t ref2 = pa_weakref_new((int64_t)(uintptr_t)t, 0);
    pa_rc_dec(t);
    if (pa_weakref_get(ref) != 0 || pa_weakref_get(ref2) != 0) {
        fprintf(stderr, "[weakref-selftest] FAIL: 目标已释放但 ref 仍非空\n");
        return;
    }
    pa_rc_dec((void*)(uintptr_t)ref);
    pa_rc_dec((void*)(uintptr_t)ref2);
    if (pa_weakref_head != NULL) {
        fprintf(stderr, "[weakref-selftest] FAIL: ref 释放后旁表未清空\n");
        return;
    }
    fprintf(stderr, "[weakref-selftest] PASS\n");
}
void pa_weakref_dtor_forward(void* p) { pa_weakref_dtor(p); }
