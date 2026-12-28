#ifndef RT_GC_INTERNAL_H
#define RT_GC_INTERNAL_H

#include "rt_internal.h"
#include "rt_rc_internal.h"
#include <stdatomic.h>
#if !defined(_WIN32)
#include <pthread.h>
#endif

#define PYADAMAS_RC_MARK 1
#define PYADAMAS_RC_YOUNG 4
#define LEAF_PAGE_SHIFT 12
#define LEAF_PAGE_BYTES ((uintptr_t)1 << LEAF_PAGE_SHIFT)
#define LEAF_PAGE_MASK (LEAF_PAGE_BYTES - 1)
#define LEAF_PAGE_SLOTS (LEAF_PAGE_BYTES / 16)
#define LEAF_PAGE_WORDS (LEAF_PAGE_SLOTS / 64)
#define LEAF_BUCKET_BITS 11
#define LEAF_BUCKETS ((size_t)1 << LEAF_BUCKET_BITS)
#define LEAF_BUCKET_MASK (LEAF_BUCKETS - 1)

/* Each queued entry owns the last RC until the allocating M consumes it.
   Grow by blocks: object headers remain linked into the owner heap. */
enum { PA_PENDING_SLOTS = 256 };
typedef struct PaPendingBatch {
    struct PaPendingBatch* next;
    size_t len;
    PyAdamasRc* items[PA_PENDING_SLOTS];
} PaPendingBatch;

typedef struct PaHeap {
    PyAdamasRc** young_buf;
    size_t young_len;
    size_t young_cap;
    int64_t old_bytes;
    int gc_mark_sweep;
    int64_t alloc_since_major;
    int64_t alloc_since_gc;
    int64_t young_threshold;
    int64_t major_threshold;
    int gc_zero_free_streak;
    int gc_incr_state;
    size_t gc_incr_sweep_pos;
    int gc_incr_remaining;
    PyAdamasRc* heap_head;
    PyAdamasRc** gc_work_buf;
    size_t gc_work_buf_cap;
    PaPendingBatch* pend_head;
    PaPendingBatch* pend_tail;
    int pend_draining;
#if !defined(_WIN32)
    pthread_mutex_t pend_lock;
#else
    int pend_lock;
#endif
    struct PyAdamasLeafPage* leaf_page_tab[LEAF_BUCKETS];
    struct RcPageEnt* rc_page_tab;
    size_t rc_page_cap;
    size_t rc_page_fill;
    size_t rc_page_live;
    /* Weak edges belong to the heap, including when M0 sweeps a parked worker. */
    struct PaWeakRefObj* weakrefs;
} PaHeap;

typedef struct {
    PyAdamasRc* h;
    PyAdamasDictEntry* entries;
    int32_t* order;
    int32_t* index;
    int32_t cap, icap;
} DictPoolNode;

#define DICT_POOL_MAX 256
#define GC_PHASE_NONE 0
#define GC_PHASE_TRIAL 1
#define GC_PHASE_RESTORE 2
#define GC_PHASE_SWEEP 3
#define GC_PHASE_INCR_MARK 4
#define GC_MARK_BUDGET 64
#define GC_SWEEP_BUDGET 512
#define GC_INCR_STRIDE 16
#define GC_INCR_MIN_SET 20000
#define STR_POOL_MAX_SIZE 128
#define STR_POOL_CLASSES (STR_POOL_MAX_SIZE / 8)
#define STR_POOL_MAX_SMALL 512

extern PaHeap g_heaps[16];
static inline __attribute__((always_inline)) PaHeap* pa_heap(void) {
    static PA_MT_TLS int per_m = -1;
    if (per_m < 0) {
        const char* pm = getenv("PYADAMAS_HEAP_PER_M");
        int vt_m = 1;
        const char* ms = getenv("PYADAMAS_VT_M");
        if (ms) { vt_m = atoi(ms); if (vt_m < 1) vt_m = 1; }
        if (pm && pm[0] == '0') per_m = 0;
        else if (pm && pm[0] == '1') per_m = 1;
        else per_m = (vt_m > 1) ? 1 : 0;
    }
    PaHeap* h = !per_m ? &g_heaps[0] : &g_heaps[(pa_cur_m < 0 || pa_cur_m >= 16) ? 0 : pa_cur_m];
    if (__builtin_expect(h->young_threshold == 0, 0)) {
        h->young_threshold = PYADAMAS_GC_THRESHOLD;
        h->major_threshold = 4 * PYADAMAS_GC_THRESHOLD;
    }
    return h;
}

#define young_buf (pa_heap()->young_buf)
#define young_len (pa_heap()->young_len)
#define young_cap (pa_heap()->young_cap)
#define old_bytes (pa_heap()->old_bytes)
#define gc_mark_sweep (pa_heap()->gc_mark_sweep)
#define alloc_since_major (pa_heap()->alloc_since_major)
#define alloc_since_gc (pa_heap()->alloc_since_gc)
#define young_threshold (pa_heap()->young_threshold)
#define major_threshold (pa_heap()->major_threshold)
#define gc_zero_free_streak (pa_heap()->gc_zero_free_streak)
#define gc_incr_state (pa_heap()->gc_incr_state)
#define gc_incr_sweep_pos (pa_heap()->gc_incr_sweep_pos)
#define gc_incr_remaining (pa_heap()->gc_incr_remaining)
#define heap_head (pa_heap()->heap_head)
#define gc_work_buf (pa_heap()->gc_work_buf)
#define gc_work_buf_cap (pa_heap()->gc_work_buf_cap)

extern int gc_stats_on;
extern int gc_need_check;
extern int gc_conservative;
extern const char* gc_strategy_name;
extern int gc_off_req;
extern int gc_thread_req;
extern int gc_incr_mark_on;
extern int gc_untracked_leaves;
extern int gc_leaf_mode;
extern int gc_untracked_seen;
extern int rc_fastpath_on;
extern PA_MT_TLS int gc_cons_phase;
extern PA_MT_TLS int gc_cons_src;
extern PA_MT_TLS int64_t gc_cons_objs[3];
extern PA_MT_TLS int64_t gc_cons_bytes[3];
extern PA_MT_TLS double gc_incr_ms, gc_major_ms;
extern PA_MT_TLS size_t gc_major_size;
extern PA_MT_TLS int64_t gc_major_freed;
extern PA_MT_TLS int64_t gc_incr_calls, gc_incr_objs;
extern size_t gc_tracked_count;
extern PA_MT_TLS int idx_ctx_shared;
extern PA_MT_TLS PyAdamasRc* str_pool[STR_POOL_CLASSES];
extern PA_MT_TLS int str_pool_count[STR_POOL_CLASSES];
extern PA_MT_TLS unsigned str_sso_budget;
extern PA_MT_TLS PyAdamasRc* list_pool;
extern PA_MT_TLS int list_pool_count;
extern PA_MT_TLS PyAdamasRc* pa_list_inline4_pool;
extern PA_MT_TLS int pa_list_inline4_pool_count;
extern PA_MT_TLS PyAdamasRc* float_box_pool;
extern PA_MT_TLS int float_box_pool_count;
extern PA_MT_TLS DictPoolNode dict_pool[DICT_POOL_MAX];
extern PA_MT_TLS int dict_pool_count;

void gc_cons_note(PyAdamasRc* h);
void gc_stats_roots(int with_regs);
void gc_stats_report(int major, size_t n_set, int64_t freed, double ms);
void gc_stats_dump(void);
void rc_stats_dump(void);
void gc_defer_flush(void);
void leaf_index_shutdown(void);
void rc_index_selftest(int verbose);
void str_slab_shutdown(void);
void str_cp_index_free(PyAdamasStr* s);
void pa_weakref_dtor_forward(void* p);
PaPendingBatch* pending_head(PaHeap* hp);
void pending_lock(PaHeap* hp);
void pending_unlock(PaHeap* hp);
void gc_pend_add(int64_t v);
void gc_alloc_black(PyAdamasRc* h);
void gc_incr_step(void);
void gc_free_body(PyAdamasRc* h);
void gc_collect(int major);
void gc_write_barrier(int64_t v);
size_t gc_hash(uintptr_t p);
void gc_drain(void);
void pa_set_index_readonly(void);
double gc_now_ms(void);
void pa_sys_argv_shutdown(void);
void pa_list_buf_pool_shutdown(void);
void pa_exc_shutdown(void);
void rc_page_shutdown(void);

#endif
