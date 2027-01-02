#define PA_RC_NO_INLINE   /* Provides external pa_rc_inc/pa_rc_dec symbols. */
#include "rt_internal.h"
#include "rt_rc_internal.h"
#include "rt_gc_internal.h"
#include "rt_core_internal.h"
#if !defined(_WIN32)
#include <pthread.h>
#endif
#include <stdatomic.h>
#include <stddef.h>

extern int64_t kernel_rt_core_suffix_fits(int64_t alloc_size, int64_t hdr,
                                          int64_t slen, int64_t n);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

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

/* The trailer uses two full words even though the live header is packed. */
typedef struct { int64_t size, kind; } PaDebugHeader;
_Static_assert(sizeof(PaDebugHeader) == PA_DBG_CANARY_TOTAL - PA_DBG_CANARY,
               "debug trailer size mismatch");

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
             "canary clobbered: object kind=%lld size=%lld offset=%d expected=0x%02x actual=0x%02x",
             (long long)h->kind, (long long)h->size, i, (unsigned)want, (unsigned)got);
    panic_c(msg);
}

static PyAdamasRc* pa_dbg_alloc(int64_t alloc_size) {
    int mode = pa_dbg_mode();
    if (mode == PA_DBG_MODE_GUARD) {
#if defined(_WIN32)
        panic_c("PYADAMAS_GUARD only supports POSIX (use PYADAMAS_CANARY on Windows)");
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
    PaDebugHeader expected = {h->size, h->kind};
    memcpy(c, &expected, sizeof expected);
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
                     "guard: object tail not page aligned (header word clobbered? kind=%lld size=%lld)",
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
        PaDebugHeader expected;
        memcpy(&expected, c + PA_DBG_CANARY, sizeof expected);
        /* rc is uint32_t; reject the immortal sentinel on free. */
        if (expected.size != h->size || expected.kind != h->kind ||
            h->rc == PYADAMAS_RC_IMMORTAL) {
            char msg[320];
            snprintf(msg, sizeof msg,
                     "canary: header word clobbered: kind=%lld/%lld size=%lld/%lld rc=%lld",
                     (long long)h->kind, (long long)expected.kind, (long long)h->size,
                     (long long)expected.size, (long long)h->rc);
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

/* Readonly mode skips container index updates while keeping lookups working.
   Used only when the compiler proves no container unknown-pointer probes occur. */
int rc_index_readonly;

/* In exact-RC mode (index off), acyclic leaves bypass the GC chain and use marked=UNTRACKED. */
int gc_untracked_leaves;

/* Sticky flag set once any non-immortal untracked/leaf object is created.
   When 0, pa_gc_shutdown can skip the release pass over tracked edges. */
int gc_untracked_seen;

static inline void gc_note_untracked(void) {
    /* Sticky across all heaps; no payload is published by this flag. */
    if (!__atomic_load_n(&gc_untracked_seen, __ATOMIC_RELAXED))
        __atomic_store_n(&gc_untracked_seen, 1, __ATOMIC_RELAXED);
}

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
static PA_MT_TLS int64_t stat_instances, stat_instance_bytes, stat_instance_slabs;

int gc_conservative;
/* GC strategy selector (PYADAMAS_GC_STRATEGY); individual env vars take precedence. */
const char* gc_strategy_name = "rc+gen";
int gc_off_req;
int gc_thread_req;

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
    fprintf(stderr, "[instances] count=%lld payload_bytes=%lld slabs=%lld\n",
            (long long)stat_instances, (long long)stat_instance_bytes,
            (long long)stat_instance_slabs);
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
int pa_text_span_on, pa_region_on, pa_probe_reuse_on;
int pa_rc_suffix_itup_fast = 1;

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
    gc_note_untracked();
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
    gc_note_untracked();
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
    gc_note_untracked();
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

void rc_index_del_leaf(PyAdamasRc* h);

void tuple_itup_pool_put(PyAdamasRc* h) {
    /* The index holds live tuples, never pooled storage. Even readonly mode
       registers untracked leaves; use the same per-M/shared routing on removal. */
    if (__builtin_expect(!rc_index_off, 0)) rc_index_del_leaf(h);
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
#if !PA_INST_POOL_OFF
#define INST_POOL_MAX_SIZE 128
#define INST_POOL_CLASSES (INST_POOL_MAX_SIZE / 8)
#define INST_SLAB_BLOCKS 64

static __thread PyAdamasRc* inst_pool[INST_POOL_CLASSES];
/* -1 = uninitialized, 0 = disabled, 1 = enabled. Lazy getenv on first refill
   avoids startup cost for programs that allocate no instances. */
static _Atomic int pa_inst_pool_on = -1;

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
    /* All heaps must agree on how slab storage is released. */
    if (!on) return NULL;
    if (rc_stats_on) stat_instance_slabs++;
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

/* put/del route by h->pad (shared vs current M). has checks current M then shared
   because its argument may not be a valid pointer and must not be dereferenced. */
void rc_index_put_leaf(PyAdamasRc* h) {
    if (rc_index_off) return;
    if (!pa_heap_per_m_fast) { rc_index_put_ctx(h); return; }
    int saved = idx_ctx_shared;
    idx_ctx_shared = pa_rc_is_shared(h);
    if (idx_ctx_shared) shared_idx_lock();
    rc_index_put_ctx(h);
    if (idx_ctx_shared) shared_idx_unlock();
    idx_ctx_shared = saved;
}

void rc_index_del_leaf(PyAdamasRc* h) {
    if (rc_index_off) return;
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
void rc_index_put(PyAdamasRc* h) {
    if (!rc_index_readonly) rc_index_put_leaf(h);
}

void rc_index_del(PyAdamasRc* h) {
    if (!rc_index_readonly) rc_index_del_leaf(h);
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
    else if (h->kind == PYADAMAS_RC_DICT && h->size == (int64_t)sizeof(PyAdamasDict))
        dict_pool_put(h);
#if !PA_INST_POOL_OFF
    else if (h->kind == PYADAMAS_RC_INSTANCE && inst_pool_put(h)) {
        /* Instance blocks return to the slab pool. */
    }
#endif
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
static __thread int64_t ist_page_hit, ist_hint_hits, ist_page_peak, ist_page_cap_peak;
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
    fprintf(stderr, "[rcidx] hint_hits=%lld\n", (long long)ist_hint_hits);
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
        /* The root thread always uses heap zero, even in per-M mode.
           Page table access does not depend on lazy GC thresholds. */
        PaHeap* hp = pa_cur_m == 0 ? &g_heaps[0] : pa_heap();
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
    __atomic_add_fetch(&rc_page_gen_g, 1, __ATOMIC_RELAXED);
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
        rc_put_cache_gen = __atomic_load_n(&rc_page_gen_g, __ATOMIC_RELAXED);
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
                                 rc_put_cache_gen == __atomic_load_n(&rc_page_gen_g, __ATOMIC_RELAXED), 1)) {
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

/* Cache slot numbers, not object liveness or pointers into a rehashable table.
   A hint from another heap or an older table is harmless: validate the page
   against the current table and always read its current bitmap. */
static PA_MT_TLS size_t rc_page_hint[8];
static int rc_page_hint_on;

/* h may be an arbitrary integer offset; never dereference it. */
static inline int rc_page_has(const PyAdamasRc* h) {
    RcPageView v = rc_page_view();
    const size_t cap = *v.cap;
    const uintptr_t a = (uintptr_t)h;
    const uintptr_t base = a & ~LEAF_PAGE_MASK;
    if (!cap || !base) return 0;
    const RcPageEnt* e;
    if (rc_page_hint_on) {
        const RcPageEnt* tab = *v.tab;
        size_t* hint = &rc_page_hint[(base >> LEAF_PAGE_SHIFT) & 7];
        e = &tab[*hint & (cap - 1)];
        if (e->base != base) {
            e = rc_page_find(&v, base);
            if (!e) return 0;
            *hint = (size_t)(e - tab);
        } else if (rc_istats_on) {
            ist_hint_hits++;
        }
    } else {
        e = rc_page_find(&v, base);
        if (!e) return 0;
    }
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
    const char* hint = getenv("PYADAMAS_RC_PAGE_HINT");
    rc_page_hint_on = hint && !strcmp(hint, "1");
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
        /* Synthetic addresses have no header for per-M ownership routing. */
        for (int i = 0; i < NSYNTH; ++i)
            rc_index_put_ctx((PyAdamasRc*)(synth + (uintptr_t)i * 16));
        for (int i = 0; i < NSYNTH; ++i)
            if (!rc_index_has((PyAdamasRc*)(synth + (uintptr_t)i * 16))) miss++;
        /* Probe cleared bits while their neighbors keep each page live. */
        for (int i = 0; i < NSYNTH; i += 2)
            rc_index_del_ctx((PyAdamasRc*)(synth + (uintptr_t)i * 16));
        for (int i = 0; i < NSYNTH; ++i) {
            int live = rc_index_has((PyAdamasRc*)(synth + (uintptr_t)i * 16));
            if ((i & 1) && !live) miss++;
            if (!(i & 1) && live) stale++;
        }
        for (int i = 1; i < NSYNTH; i += 2)
            rc_index_del_ctx((PyAdamasRc*)(synth + (uintptr_t)i * 16));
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
                panic_c("rc_index: heap object without 16-byte alignment entered the page bitmap index");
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

int rc_index_has(PyAdamasRc* h) {
    if (rc_index_off) return 0;
    if (!pa_heap_per_m_fast) {
        /* Aligned bitmap lookups do not need hash fallback or per-M routing. */
        if (rc_index_bitmap && !rc_istats_on && ((uintptr_t)h & 15) == 0)
            return rc_page_has(h);
        return rc_index_has_ctx(h);
    }
    int saved = idx_ctx_shared;
    idx_ctx_shared = 0;
    int r = rc_index_has_ctx(h);
    if (!r) { idx_ctx_shared = 1; shared_idx_lock(); r = rc_index_has_ctx(h); shared_idx_unlock(); }
    idx_ctx_shared = saved;
    return r;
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
        gc_note_untracked();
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
        gc_note_untracked();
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
    if (__builtin_expect(rc_stats_on && kind == PYADAMAS_RC_INSTANCE, 0)) {
        stat_instances++;
        stat_instance_bytes += size;
    }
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
    h->pad = (kind == PYADAMAS_RC_OBJ_CHAN || kind == PYADAMAS_RC_OBJ_VT ||
              kind == PYADAMAS_RC_JSONBOOL || kind == PYADAMAS_RC_JSONNULL)
                  ? (uint16_t)(PA_PAD_SHARED_BASE | (uint16_t)(pa_cur_m & 0xF))
                  : (uint16_t)pa_cur_m;
    if (mstat_on < 0) mstat_on = getenv("PYADAMAS_VT_STATS") ? 1 : 0;
    if (mstat_on) mstat_alloc_n[mstat_slot()]++;
    if (untracked) {
        /* Acyclic untracked allocation: skip heap chain and young_buf. */
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_UNTRACKED;
        gc_note_untracked();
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
        gc_note_untracked();
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
        else if (rc_index_off == 0)
            rc_index_put_leaf(h);
    } else if (leaf && gc_leaf_mode) {
        /* Caller guarantees only leaf/scalar edges; upgrade via pa_rc_track if mutated. */
        h->prev = NULL;
        h->next = NULL;
        h->marked = PYADAMAS_RC_LEAF;
        gc_note_untracked();
        if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 1))
            rc_index_put_hot(h);
        else if (rc_index_off == 0)
            rc_index_put_leaf(h);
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

PA_MT_TLS int64_t pa_dyn_boxret;  /* Box float return value when indirect caller expects unknown. */

PA_MT_TLS int64_t pa_dyn_argbox;  /* Marks float argument as already boxed for the current indirect call. */
PA_MT_TLS int64_t pa_dyn_ret_f64;  /* Caller expects raw double bit pattern as return value. */

/* A string leaf has no GC edges; its dormant links can hold a small value. */
#define STR_INLINE_MAX PYADAMAS_STR_INLINE_MAX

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
        gc_note_untracked();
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
        if (!kernel_rt_core_suffix_fits((int64_t)parent->size, (int64_t)sizeof(*src),
                                        src->len, n)) return NULL;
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

/* Fast scalar-int dict paths exported in place of the seed-compiled wrappers.
   They mirror the Python fast path exactly and fall back to the Python slow
   helpers exported by dict_mod.py when the fast preconditions do not hold. */
extern int64_t dict_try_get_slow(PyAdamasDict* dp, int64_t key, int64_t* out);
extern void dict_set_slow(PyAdamasDict* dp, int64_t key, int64_t val);
extern void dict_bump_slow(PyAdamasDict* dp, int64_t key, int64_t default_v, int64_t delta);
extern void list_copy_range_slow(PyAdamasList* dst, PyAdamasList* src, int64_t lo, int64_t hi, int64_t heap);
extern int64_t list_new_slow(int64_t cap, int64_t elem_kind);
extern void list_destroy_slow(void* p);

static int64_t dict_try_get_fast_i64(PyAdamasDict* dp, int64_t key, int64_t* out) {
    if (!dp || !out) return -1;
    if (pa_any_stats_on != 0 || pa_nanbox_on != 0) return -1;
    int32_t kk = dp->key_kind;
    if (dp->hash_slot >= 0 || dp->eq_slot >= 0 || dp->packed_keys != 0) return -1;
    int pure_int_key = (kk == 0 && dp->key_own == 0);
    if (!pure_int_key && (key < 0 || key >= 65536 || !(kk == 0 || kk == 3))) return -1;
    int64_t icap = (int64_t)dp->icap;
    if (icap <= 0 || (icap & (icap - 1)) != 0) return -1;
    const PyAdamasDictEntry* ent = dp->entries;
    const int32_t* idx = dp->index;
    if (!ent || !idx) return -1;
    int64_t x = (key ^ ((key >> 30) & 0x3FFFFFFFFLL)) * (int64_t)0xbf58476d1ce4e5b9ULL;
    x = (x ^ ((x >> 27) & 0x1FFFFFFFFFLL)) * (int64_t)0x94d049bb133111ebULL;
    int64_t h = x ^ ((x >> 31) & 0x1FFFFFFFFLL);
    if (h == 0) h = 1;
    int64_t mask = icap - 1;
    int32_t tag = (int32_t)((h >> 56) & 255);
    int64_t i = h & mask;
    int64_t steps = 0;
    while (steps < icap) {
        int32_t sl = idx[i];
        if (sl == 0) return 0;
        if (sl != -1) {
            int64_t slv = (int64_t)sl;
            if (((slv >> 24) & 255) == tag) {
            int64_t e = (slv & 16777215) - 1;
            const PyAdamasDictEntry* ep = &ent[e];
            if (ep->hash == h) {
                if (ep->key == key) {
                    *out = ep->val;
                    return 1;
                }
                return -1;
            }
            }
        }
        i = (i + 1) & mask;
        steps += 1;
    }
    return -1;
}

int64_t pa_dict_try_get(PyAdamasDict* dp, int64_t key, int64_t* out) {
    int64_t r = dict_try_get_fast_i64(dp, key, out);
    if (r >= 0) return r;
    return dict_try_get_slow(dp, key, out);
}

static int64_t dict_set_fast_i64(PyAdamasDict* dp, int64_t key, int64_t val) {
    if (!dp) return -1;
    if (pa_gc_incr_mark_fast != 0 || pa_any_stats_on != 0 || pa_nanbox_on != 0) return -1;
    int32_t kk = dp->key_kind;
    if (dp->hash_slot >= 0 || dp->eq_slot >= 0 || dp->packed_keys != 0) return -1;
    int pure_int_kv = (kk == 0 && dp->key_own == 0 && dp->val_own == 0);
    int pure_int_key = (kk == 0 && dp->key_own == 0);
    if (!pure_int_kv) {
        if ((!pure_int_key && (key < 0 || key >= 65536)) || val < 0 || !(kk == 0 || kk == 3))
            return -1;
        if (val >= 65536) {
            int32_t vo0 = dp->val_own;
            if (!(vo0 == 0 || (vo0 == 2 && !pa_unknown_is_heap(val)))) return -1;
        }
    }
    int64_t icap = (int64_t)dp->icap;
    if (icap <= 0 || (icap & (icap - 1)) != 0) return -1;
    PyAdamasDictEntry* ent = dp->entries;
    int32_t* idx = dp->index;
    if (!ent || !idx) return -1;
    if (dp->ord_len >= 0 && !dp->order) return -1;
    int64_t x = (key ^ ((key >> 30) & 0x3FFFFFFFFLL)) * (int64_t)0xbf58476d1ce4e5b9ULL;
    x = (x ^ ((x >> 27) & 0x1FFFFFFFFFLL)) * (int64_t)0x94d049bb133111ebULL;
    int64_t h = x ^ ((x >> 31) & 0x1FFFFFFFFLL);
    if (h == 0) h = 1;
    int64_t mask = icap - 1;
    int32_t tag = (int32_t)((h >> 56) & 255);
    int64_t i = h & mask;
    int64_t steps = 0;
    while (steps < icap) {
        int32_t sl = idx[i];
        if (sl == 0) {
            int64_t ln = dp->len;
            int64_t itomb = (int64_t)dp->itomb;
            int64_t nent = (int64_t)dp->nent;
            int64_t cap = (int64_t)dp->cap;
            int64_t tail = (int64_t)dp->tail;
            if (dp->free_head < 0 && (ln + itomb + 1) * 3 < icap * 2 &&
                nent >= 0 && nent < cap && (tail < 0 || tail < cap)) {
                PyAdamasDictEntry* ep = &ent[nent];
                ep->hash = h;
                ep->key = key;
                ep->val = val;
                ep->prev = (int32_t)tail;
                ep->next = -1;
                if (tail >= 0) ent[tail].next = (int32_t)nent;
                else dp->head = (int32_t)nent;
                dp->tail = (int32_t)nent;
                int64_t ord_len = (int64_t)dp->ord_len;
                if (ord_len >= 0) {
                    dp->order[ord_len] = (int32_t)nent;
                    dp->ord_len = (int32_t)(ord_len + 1);
                }
                dp->nent = (int32_t)(nent + 1);
                dp->len = ln + 1;
                dp->version = dp->version + 1;
                uint32_t packed = ((uint32_t)tag << 24) | ((uint32_t)(nent + 1) & 16777215u);
                idx[i] = (int32_t)packed;
                return 0;
            }
            return -1;
        }
        if (sl == -1) return -1;
        int64_t slv = (int64_t)sl;
        if (((slv >> 24) & 255) == tag) {
            int64_t e = (slv & 16777215) - 1;
            PyAdamasDictEntry* ep2 = &ent[e];
            if (ep2->hash == h) {
                if (ep2->key == key) {
                    int32_t vo = dp->val_own;
                    if (vo == 0 || (vo == 2 && ep2->val >= 0 && ep2->val < 65536)) {
                        ep2->val = val;
                        return 0;
                    }
                }
                return -1;
            }
        }
        i = (i + 1) & mask;
        steps += 1;
    }
    return -1;
}

void pa_dict_set(PyAdamasDict* dp, int64_t key, int64_t val) {
    if (dict_set_fast_i64(dp, key, val) >= 0) return;
    dict_set_slow(dp, key, val);
}

void pa_dict_bump(PyAdamasDict* dp, int64_t key, int64_t default_v, int64_t delta) {
    /* String-key bump fast path (cached key hash at key+16, pointer identity). */
    if (dp && dp->key_kind == 1 && dp->hash_slot < 0 && dp->eq_slot < 0 &&
        dp->packed_keys == 0 && pa_any_stats_on == 0 && pa_nanbox_on == 0 && key != 0) {
        const int64_t* kw = (const int64_t*)(uintptr_t)key;
        int64_t h = kw[2];
        int64_t icap = (int64_t)dp->icap;
        PyAdamasDictEntry* ent = dp->entries;
        int32_t* idx = dp->index;
        if (h != 0 && icap > 0 && (icap & (icap - 1)) == 0 && ent && idx) {
            int64_t mask = icap - 1;
            int32_t tag = (int32_t)((h >> 56) & 255);
            int64_t i = h & mask;
            int64_t steps = 0;
            while (steps < icap) {
                int32_t sl = idx[i];
                if (sl == 0) break;
                if (sl != -1) {
                    int64_t slv = (int64_t)sl;
                    if (((slv >> 24) & 255) == tag) {
                        int64_t e = (slv & 16777215) - 1;
                        PyAdamasDictEntry* ep = &ent[e];
                        if (ep->hash == h && ep->key == key) {
                            int64_t old = ep->val;
                            int32_t vo = dp->val_own;
                            if (vo == 0) {
                                ep->val = old + delta;
                                return;
                            }
                            if (vo == 2 && old >= 0 && old < 65536 &&
                                delta >= -65535 && delta <= 65535) {
                                int64_t nv = old + delta;
                                if (nv >= 0 && nv < 65536) {
                                    ep->val = nv;
                                    return;
                                }
                            }
                            break;
                        }
                    }
                }
                i = (i + 1) & mask;
                steps += 1;
            }
        }
    }
    dict_bump_slow(dp, key, default_v, delta);
}

/* Flat non-heap list range copy: memcpy for in-capacity copies and the
   empty-inline growth case; other shapes use the Python implementation. */
void pa_list_copy_range(PyAdamasList* dst, PyAdamasList* src, int64_t lo, int64_t hi, int64_t heap) {
    if (dst && src && heap == 0 && lo >= 0 && lo <= hi && hi <= src->len) {
        int64_t n = hi - lo;
        if (n == 0) return;
        PyAdamasRc* dh = (PyAdamasRc*)(uintptr_t)dst - 1;
        PyAdamasRc* sh = (PyAdamasRc*)(uintptr_t)src - 1;
        if (dh->kind == PYADAMAS_RC_LIST && sh->kind == PYADAMAS_RC_LIST &&
            dst->elem_kind == 0 && src->elem_kind == 0 &&
            dst->heap_bits == NULL && dst->len >= 0 && dst->len <= dst->cap &&
            src->data != NULL) {
            int64_t dlen = dst->len;
            if (dlen + n <= dst->cap && dst->data != NULL) {
                memcpy(dst->data + dlen, src->data + lo, (size_t)n * sizeof(int64_t));
                dst->len = dlen + n;
                return;
            }
            if (dlen == 0 && dst->data == list_inline_at(dst)) {
                int64_t ncap = dst->cap > 0 ? dst->cap : 4;
                while (ncap < n) {
                    if (ncap > (INT64_MAX / 2) / (int64_t)sizeof(int64_t)) {
                        list_copy_range_slow(dst, src, lo, hi, heap);
                        return;
                    }
                    ncap *= 2;
                }
                int64_t* nd = (int64_t*)malloc((size_t)ncap * sizeof(int64_t));
                if (!nd) panic_c("out of memory");
                dh->marked &= (uint8_t)~PYADAMAS_RC_ITUPLE;
                memcpy(nd, src->data + lo, (size_t)n * sizeof(int64_t));
                dst->data = nd;
                dst->cap = ncap;
                dst->len = n;
                return;
            }
        }
    }
    list_copy_range_slow(dst, src, lo, hi, heap);
}

/* Container allocation/lifetime fast paths exported in place of the seed-compiled
   Python wrappers; unusual shapes fall back to the Python slow helpers. */
PyAdamasList* pa_list_new(int64_t cap, int64_t elem_kind) {
    if (cap < 0 || elem_kind < 0 || elem_kind > 4) {
        return (PyAdamasList*)(uintptr_t)list_new_slow(cap, elem_kind);
    }
    int untracked = (elem_kind == 0 || elem_kind == 4);
    if (untracked && cap == 0 && pa_alloc_fast != 0) {
        PyAdamasList* l = pa_list_inline8_alloc_fast();
        l->len = 0;
        l->elem_kind = elem_kind;
        l->heap_bits = NULL;
        l->bits_cap = 0;
        return l;
    }
    if (cap <= 8) {
        int64_t inl_cap = (cap >= 1 && cap <= 4) ? 4 : 8;
        int64_t extra = (cap >= 1 && cap <= 4) ? 32 : 64;
        PyAdamasList* l;
        if (untracked) l = (PyAdamasList*)rc_alloc_untracked_ex(48, NULL, NULL, 1, extra);
        else l = (PyAdamasList*)rc_alloc_ex(48, NULL, NULL, 1, extra);
        l->len = 0;
        l->cap = inl_cap;
        l->data = list_inline_at(l);
        l->elem_kind = elem_kind;
        l->heap_bits = NULL;
        l->bits_cap = 0;
        return l;
    }
    PyAdamasList* l;
    if (untracked) l = (PyAdamasList*)rc_alloc_untracked(48, NULL, NULL, 1);
    else l = (PyAdamasList*)rc_alloc(48, NULL, NULL, 1);
    int64_t* nd = (int64_t*)malloc((size_t)cap * sizeof(int64_t));
    if (!nd) panic_c("out of memory");
    l->len = 0;
    l->cap = cap;
    l->data = nd;
    l->elem_kind = elem_kind;
    l->heap_bits = NULL;
    l->bits_cap = 0;
    return l;
}

void list_destroy(void* p) {
    if (p) {
        PyAdamasList* l = (PyAdamasList*)p;
        int64_t ek = l->elem_kind;
        if ((ek == 0 || ek == 4) && !l->heap_bits) {
            int64_t* data = l->data;
            if (data && data != list_inline_at(l)) free(data);
            return;
        }
    }
    list_destroy_slow(p);
}

/* Integer and flat scalar-tuple sort fast paths exported in place of the
   seed-compiled Python wrapper; other shapes fall back to list_sort_slow. */
extern void list_sort_slow(int64_t l_addr, int64_t kind, int64_t desc_addr);

static void pa_sort_i64_insert(int64_t* d, int64_t n) {
    int64_t i = 1;
    while (i < n) {
        int64_t v = d[i];
        int64_t j = i;
        while (j > 0 && v < d[j - 1]) {
            d[j] = d[j - 1];
            j -= 1;
        }
        d[j] = v;
        i += 1;
    }
}

static void pa_sort_i64_heap(int64_t* d, int64_t n) {
    int64_t start = n / 2 - 1;
    while (start >= 0) {
        int64_t root = start;
        while (root * 2 + 1 < n) {
            int64_t child = root * 2 + 1;
            if (child + 1 < n && d[child] < d[child + 1]) child += 1;
            if (d[root] < d[child]) {
                int64_t t = d[root];
                d[root] = d[child];
                d[child] = t;
                root = child;
            } else {
                break;
            }
        }
        start -= 1;
    }
    int64_t end = n - 1;
    while (end > 0) {
        int64_t t = d[0];
        d[0] = d[end];
        d[end] = t;
        int64_t root = 0;
        while (root * 2 + 1 < end) {
            int64_t child = root * 2 + 1;
            if (child + 1 < end && d[child] < d[child + 1]) child += 1;
            if (d[root] < d[child]) {
                int64_t u = d[root];
                d[root] = d[child];
                d[child] = u;
                root = child;
            } else {
                break;
            }
        }
        end -= 1;
    }
}

static void pa_sort_i64_radix(int64_t* d, int64_t n) {
    /* Stable 8-bit LSD radix sort with signed-order bias and uniform-byte skipping. */
    int64_t* tmp = (int64_t*)malloc((size_t)n * sizeof(int64_t));
    if (!tmp) {
        pa_sort_i64_heap(d, n);
        return;
    }
    uint64_t first = (uint64_t)d[0] ^ 0x8000000000000000ULL;
    uint64_t diff = 0;
    for (int64_t i = 1; i < n; ++i) {
        diff |= ((uint64_t)d[i] ^ 0x8000000000000000ULL) ^ first;
    }
    if (diff == 0) {
        free(tmp);
        return;
    }
    int64_t* src = d;
    int64_t* dst = tmp;
    int64_t counts[256];
    for (int byte = 0; byte < 8; ++byte) {
        int shift = byte * 8;
        if (((diff >> shift) & 0xFFULL) == 0) continue;
        memset(counts, 0, sizeof(counts));
        for (int64_t i = 0; i < n; ++i) {
            uint64_t key = (uint64_t)src[i] ^ 0x8000000000000000ULL;
            counts[(key >> shift) & 0xFFU] += 1;
        }
        int64_t sum = 0;
        for (int b = 0; b < 256; ++b) {
            int64_t c = counts[b];
            counts[b] = sum;
            sum += c;
        }
        for (int64_t i = 0; i < n; ++i) {
            int64_t v = src[i];
            uint64_t key = (uint64_t)v ^ 0x8000000000000000ULL;
            dst[counts[(key >> shift) & 0xFFU]++] = v;
        }
        int64_t* sw = src;
        src = dst;
        dst = sw;
    }
    if (src != d) {
        memcpy(d, src, (size_t)n * sizeof(int64_t));
    }
    free(tmp);
}

static int pa_sort_int_list_fast(PyAdamasList* l) {
    int64_t n = l->len;
    if (n < 2) return 1;
    int64_t* d = l->data;
    if (!d) return 0;
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    if (n <= 32) pa_sort_i64_insert(d, n);
    else if (n >= 512) pa_sort_i64_radix(d, n);
    else pa_sort_i64_heap(d, n);
    return 1;
}

static int pa_sort_field_cmp(int op, int64_t x, int64_t y) {
    if (op == 117) {
        uint64_t ux = (uint64_t)x;
        uint64_t uy = (uint64_t)y;
        if (ux < uy) return -1;
        if (ux > uy) return 1;
        return 0;
    }
    if (op == 102) {
        double dx;
        double dy;
        memcpy(&dx, &x, sizeof dx);
        memcpy(&dy, &y, sizeof dy);
        if (dx > dy) return 1;
        if (dx < dy) return -1;
        return 0;
    }
    if (op == 115) {
        int64_t r = pa_str_cmp((PyAdamasStr*)(uintptr_t)x, (PyAdamasStr*)(uintptr_t)y);
        if (r < 0) return -1;
        if (r > 0) return 1;
        return 0;
    }
    if (x < y) return -1;
    if (x > y) return 1;
    return 0;
}

static int pa_sort_tuple_cmp_fast(int64_t a, int64_t b, int64_t arity,
                                  const unsigned char* ops, int all_word) {
    if (a == b) return 0;
    const PyAdamasList* la = (const PyAdamasList*)(uintptr_t)a;
    const PyAdamasList* lb = (const PyAdamasList*)(uintptr_t)b;
    const int64_t* da = la->data;
    const int64_t* db = lb->data;
    int64_t j = 0;
    while (j < arity) {
        int64_t x = da[j];
        int64_t y = db[j];
        if (all_word) {
            if (x < y) return -1;
            if (x > y) return 1;
        } else {
            int r = pa_sort_field_cmp((int)ops[j], x, y);
            if (r != 0) return r;
        }
        j += 1;
    }
    return 0;
}

static int pa_sort_desc_parse(PyAdamasStr* desc, int64_t* arity_out,
                              unsigned char* ops_out, int* all_word_out) {
    if (!desc) return 0;
    int64_t dlen = desc->len;
    if (dlen < 3 || dlen > 10) return 0;
    const unsigned char* d = (const unsigned char*)(uintptr_t)desc->data;
    if (!d || d[0] != 116) return 0;
    int64_t arity = (int64_t)d[1];
    if (arity < 1 || arity > 8 || dlen != 2 + arity) return 0;
    int all_word = 1;
    int64_t j = 0;
    while (j < arity) {
        int op = (int)d[2 + j];
        if (!(op == 105 || op == 120 || op == 117 || op == 102 || op == 115)) return 0;
        if (op != 105 && op != 120) all_word = 0;
        ops_out[j] = (unsigned char)op;
        j += 1;
    }
    *arity_out = arity;
    *all_word_out = all_word;
    return 1;
}

static int pa_sort_validate_tuples(PyAdamasList* l, int64_t arity,
                                   const unsigned char* ops, int all_word) {
    int64_t n = l->len;
    const int64_t* ldata = l->data;
    if (!ldata) return 0;
    int64_t i = 0;
    while (i < n) {
        int64_t v = ldata[i];
        if (v < 65536) return 0;
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
        if (h->kind != PYADAMAS_RC_LIST) return 0;
        PyAdamasList* tl = (PyAdamasList*)(uintptr_t)v;
        if (tl->len != arity) return 0;
        const int64_t* td = tl->data;
        if (!td) return 0;
        if (!all_word) {
            int64_t j = 0;
            while (j < arity) {
                if (ops[j] == 115) {
                    int64_t w = td[j];
                    if (w < 65536) return 0;
                    PyAdamasRc* wh = (PyAdamasRc*)(uintptr_t)w - 1;
                    if (wh->kind != PYADAMAS_RC_STR) return 0;
                }
                j += 1;
            }
        }
        i += 1;
    }
    return 1;
}

static int pa_sort_dense_words(int64_t* keys, int64_t arity, int64_t n,
                               int64_t* idx, int64_t* ends) {
    int64_t lo = keys[0];
    int64_t hi = keys[0];
    int64_t i = 1;
    while (i < n) {
        int64_t x = keys[i * arity];
        if (x < lo) lo = x;
        if (x > hi) hi = x;
        i += 1;
    }
    uint64_t span = (uint64_t)hi - (uint64_t)lo;
    if (span == 0 || !(span < (uint64_t)n * 4u)) return 0;
    int shift = 0;
    if (!(span < (uint64_t)n)) shift = 1;
    if (!(span < (uint64_t)n * 2u)) shift = 2;
    uint64_t ub = span;
    if (shift == 1) {
        ub = (span >> 1) & 0x7fffffffffffffffULL;
    } else if (shift == 2) {
        ub = ((span >> 1) & 0x7fffffffffffffffULL) >> 1;
    }
    int64_t buckets = (int64_t)ub + 1;
    memset(ends, 0, (size_t)buckets * sizeof(int64_t));
    i = 0;
    while (i < n) {
        uint64_t diff = (uint64_t)keys[i * arity] - (uint64_t)lo;
        uint64_t bkt = diff;
        if (shift != 0) {
            uint64_t u = (diff >> 1) & 0x7fffffffffffffffULL;
            if (shift == 2) u >>= 1;
            bkt = u;
        }
        int64_t c = ends[bkt] + 1;
        ends[bkt] = c;
        if (c > 16) return 0;
        i += 1;
    }
    int64_t pos = 0;
    int64_t k = 0;
    while (k < buckets) {
        int64_t cnt = ends[k];
        ends[k] = pos;
        pos += cnt;
        k += 1;
    }
    i = 0;
    while (i < n) {
        uint64_t diff = (uint64_t)keys[i * arity] - (uint64_t)lo;
        uint64_t bkt = diff;
        if (shift != 0) {
            uint64_t u = (diff >> 1) & 0x7fffffffffffffffULL;
            if (shift == 2) u >>= 1;
            bkt = u;
        }
        int64_t p = ends[bkt];
        idx[p] = i;
        ends[bkt] = p + 1;
        i += 1;
    }
    int64_t start = 0;
    k = 0;
    while (k < buckets) {
        int64_t end_k = ends[k];
        i = start + 1;
        while (i < end_k) {
            int64_t cur = idx[i];
            int64_t j = i;
            const int64_t* ap = keys + cur * arity;
            while (j > start) {
                int64_t prev = idx[j - 1];
                const int64_t* bp = keys + prev * arity;
                int64_t col = 0;
                while (col < arity && ap[col] == bp[col]) col += 1;
                if (col == arity || ap[col] > bp[col]) break;
                idx[j] = prev;
                j -= 1;
            }
            idx[j] = cur;
            i += 1;
        }
        start = end_k;
        k += 1;
    }
    return 1;
}

static int pa_sort_flat_tuple_fast(PyAdamasList* l, PyAdamasStr* desc) {
    int64_t n = l->len;
    if (n < 2) return 1;
    int64_t arity = 0;
    unsigned char ops[8];
    int all_word = 0;
    if (!pa_sort_desc_parse(desc, &arity, ops, &all_word)) return 0;
    if (!pa_sort_validate_tuples(l, arity, ops, all_word)) return 0;
    int64_t* ldata = l->data;
    if (l->elem_kind == 2) pa_list_drop_bits(l);
    if (all_word && n >= 64 && n <= (8388608 / (3 * arity))) {
        int64_t key_words = n * arity;
        size_t total = (size_t)(2 * n + key_words) * sizeof(int64_t);
        int64_t* buf = (int64_t*)malloc(total);
        if (!buf) return 0;
        int64_t* idx = buf;
        int64_t* keys = buf + n;
        int64_t* tmp = keys + key_words;
        int64_t i = 0;
        while (i < n) {
            const PyAdamasList* tl = (const PyAdamasList*)(uintptr_t)ldata[i];
            const int64_t* td = tl->data;
            int64_t j = 0;
            while (j < arity) {
                keys[i * arity + j] = td[j];
                j += 1;
            }
            idx[i] = i;
            i += 1;
        }
        if (pa_sort_dense_words(keys, arity, n, idx, tmp) == 1) {
            i = 0;
            while (i < n) {
                tmp[i] = ldata[idx[i]];
                i += 1;
            }
            memcpy(ldata, tmp, (size_t)n * sizeof(int64_t));
            free(buf);
            return 1;
        }
        free(buf);
    }
    if (n <= 64) {
        int64_t i = 1;
        while (i < n) {
            int64_t v = ldata[i];
            int64_t j = i;
            while (j > 0 &&
                   pa_sort_tuple_cmp_fast(v, ldata[j - 1], arity, ops, all_word) < 0) {
                ldata[j] = ldata[j - 1];
                j -= 1;
            }
            ldata[j] = v;
            i += 1;
        }
        return 1;
    }
    int64_t* tmp = (int64_t*)malloc((size_t)n * sizeof(int64_t));
    if (!tmp) return 0;
    int64_t* src = ldata;
    int64_t* dst = tmp;
    int64_t width = 1;
    while (width < n) {
        int64_t lo = 0;
        while (lo < n) {
            int64_t mid = lo + width;
            if (mid > n) mid = n;
            int64_t hi = mid + width;
            if (hi > n) hi = n;
            int64_t i = lo;
            int64_t j = mid;
            int64_t k = lo;
            while (i < mid && j < hi) {
                if (pa_sort_tuple_cmp_fast(src[i], src[j], arity, ops, all_word) <= 0) {
                    dst[k] = src[i];
                    i += 1;
                } else {
                    dst[k] = src[j];
                    j += 1;
                }
                k += 1;
            }
            while (i < mid) {
                dst[k] = src[i];
                i += 1;
                k += 1;
            }
            while (j < hi) {
                dst[k] = src[j];
                j += 1;
                k += 1;
            }
            lo = hi;
        }
        int64_t* swap = src;
        src = dst;
        dst = swap;
        width *= 2;
    }
    if (src != ldata) memcpy(ldata, src, (size_t)n * sizeof(int64_t));
    free(tmp);
    return 1;
}

void pa_list_sort(PyAdamasList* l, int64_t kind, PyAdamasStr* desc) {
    if (l != NULL && l->len < 2) return;
    if (l != NULL && pa_nanbox_on == 0 && pa_any_stats_on == 0) {
        if (kind == 0) {
            if (pa_sort_int_list_fast(l)) return;
        } else if (kind == 4 && desc != NULL) {
            if (pa_sort_flat_tuple_fast(l, desc)) return;
        }
    }
    list_sort_slow((int64_t)(uintptr_t)l, kind, (int64_t)(uintptr_t)desc);
}

MARK(pa_gc_defer_free);
MARK(pa_gc_mark_active);
MARK(pa_gc_remote_collect_active);
MARK(pa_heap_drain_all);
MARK(pa_heap_per_m_mode);
MARK(pa_heap_route_free);
MARK(pa_import_module);
MARK(pa_list_inline8_alloc_fast);
MARK(pa_mstat_dump);
MARK(pa_rc_dtor_indirect);
MARK(pa_rc_dtor_instance);
MARK(pa_rc_owner_m);
MARK(pa_rc_release_indirect);
MARK(pa_rc_release_instance);
MARK(pa_rc_track);
MARK(pa_str_alloc_pool_fast);
MARK(pa_str_fast_mode_init);
MARK(pa_str_iadd_slot);
MARK(pa_str_slab_index);
MARK(pa_str_suffix_view);
