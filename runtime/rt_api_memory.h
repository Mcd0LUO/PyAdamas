/* Allocation, ownership, GC barriers and temporary roots. */
#pragma once
#include "rt_api_values.h"

/* Dedicated freelist for clean inline integer tuples (used by codegen). */
extern PA_MT_TLS PyAdamasRc* pa_tuple_itup_pool;
extern PA_MT_TLS int pa_tuple_itup_pool_count;
/* Toggle for inline itup release in pa_list_self_suffix (PYADAMAS_SUFFIX_ITUP_FAST=0 disables). */
extern int pa_rc_suffix_itup_fast;
/* Shared pool cap for tuple_itup_pool_put and pa_list_self_suffix. */
#define PA_TUPLE_ITUP_POOL_MAX 512
/* Exported for codegen tuple allocation fast path. */
extern PA_MT_TLS PyAdamasRc* pa_list_inline_pool;
extern PA_MT_TLS int pa_list_inline_pool_count;

#define PYADAMAS_GC_THRESHOLD (2 * 1024 * 1024)

/* RC-managed contiguous buffer; elem_kind: 0=8-byte scalar, 1=int32, 2=float32. */
void* pa_buffer_new(int64_t n, int64_t elem_kind);
void* pa_buffer_data(void* p);
/* GC sweep helper: frees data without touching RC header. */
void pa_buffer_release_data(void* p);
void buffer_destroy(void* p);
/* dtor/release entry points for OBJ sub-kinds (OBJ_GEN..OBJ_SEM). */
void dt_destroy(void*);
void td_destroy(void*);
void path_destroy(void*);
void dq_destroy(void*);
void file_destroy(void*);
void await_destroy(void*);
void await_gc_release(void*);
void timeout_destroy(void*);
void class_destroy(void*);
void class_gc_release(void*);
void exc_value_destroy(void*);
void exc_value_gc_release(void*);
void tb_destroy(void*);
void match_dtor(void*);
void regex_dtor(void*);
void proc_destroy(void*);
void popen_destroy(void*);
void event_destroy(void*);
void lock_destroy(void*);
void queue_destroy(void*);
void taskgroup_destroy(void*);
void template_destroy(void*);
void interp_destroy(void*);
void vt_destroy(void*);
void chan_destroy(void*);
void sem_destroy(void*);
int64_t pa_buffer_len(void* p);
int64_t pa_buffer_elem_kind(void* p);
int64_t pa_buffer_get_i64(void* p, int64_t i);
void pa_buffer_set_i64(void* p, int64_t i, int64_t v);
double pa_buffer_get_f64(void* p, int64_t i);
void pa_buffer_set_f64(void* p, int64_t i, double v);

extern PyAdamasRc* heap_head;
extern int64_t alloc_since_gc;
extern int gc_ready;
extern int gc_sweeping;
extern PyAdamasRc** rc_index;
extern size_t rc_index_cap;
extern size_t rc_index_fill;
extern size_t rc_index_live;
/* Per-M TLS state (POSIX and Win64). */
extern PA_MT_TLS void** temp_stack;
extern PA_MT_TLS int64_t temp_len;
extern PA_MT_TLS int64_t temp_cap;

/* Runtime diagnostics (rt_diag.c); no-ops unless enabled via env. */
extern int pa_diag_rc_on;   /* -1 = uninitialized, 0 = off, 1 = on */
/* Initialize RC trace toggle once and return 0/1. */
int pa_diag_rc_init(void);
void pa_diag_rc_alloc(void* p, int64_t size, int32_t kind);
void pa_diag_rc_free(void* p, int32_t kind);
void pa_diag_temp(const char* what, void* p, int64_t depth);
void pa_diag_snapshot(const char* when);
void pa_diag_check_use(void* p, const char* what);

extern void** gc_globals;
extern int64_t gc_n_globals;
extern int64_t gc_globals_cap;
extern uintptr_t gc_stack_top;
extern PyAdamasRc** gc_work;
extern size_t gc_work_len;

size_t rc_index_slot(PyAdamasRc* h);
void rc_index_rehash(size_t ncap);
void rc_index_put(PyAdamasRc* h);
void rc_index_del(PyAdamasRc* h);
int rc_index_has(PyAdamasRc* h);
int64_t pa_rc_inc_unknown(int64_t v);
void pa_rc_dec_unknown(int64_t v);
/* Shared unknown-value heap probe (matches pa_rc_dec_unknown, incl. exact-RC fallback).
   Inline wrapper rejects low integer values before calling the slow path. */
int pa_unknown_is_heap_slow(int64_t v);

/* Set when the RC index is disabled (exact-RC mode). */
extern int rc_index_off;
static inline int pa_unknown_is_heap(int64_t v) {
    if (__builtin_expect(pa_any_stats_on, 0)) ++pa_stat_unknown_is_heap;
    /* Tagged heap pointer bypasses RC index lookup. */
    if (__builtin_expect(pa_nanbox_is_ptr(v), 0)) return 1;
    /* In int-tag mode, tagged ints are negative (0xFFF9 prefix); reject before probing RC index. */
    if (__builtin_expect(pa_nanbox_int_tag && v < 0, 0)) return 0;
    if (!v || (uint64_t)v < 65536) return 0;
    /* Inline fast check avoids slow-path call when the RC index is active. */
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (rc_index_has(h)) return 1;
    if (!rc_index_off) return 0;
    return pa_unknown_is_heap_slow(v);
}
void panic_c(const char* msg);
void rc_link(PyAdamasRc* h);
void rc_unlink(PyAdamasRc* h);
/* Promote an untracked/leaf object onto the GC heap chain without altering rc. */
void pa_rc_track(void* p);
void* rc_alloc(int64_t size, void (*dtor)(void*), void (*release)(void*), int64_t kind);
/* Leaf object excluded from GC chain/young_buf while keeping RC index membership. */
void* rc_alloc_leaf(int64_t size, void (*dtor)(void*), void (*release)(void*), int64_t kind);
void* rc_alloc_untracked(int64_t size, void (*dtor)(void*), void (*release)(void*), int64_t kind);
/* extra reserves trailing inline buffer bytes included in h->size. */
void* rc_alloc_ex(int64_t size, void (*dtor)(void*), void (*release)(void*), int64_t kind,
                  int64_t extra);
void* rc_alloc_untracked_ex(int64_t size, void (*dtor)(void*), void (*release)(void*),
                            int64_t kind, int64_t extra);
/* Inline RC fast paths: handle rc > 1 outside GC inline; delegate 0/GC/stats to slow paths. */
void pa_rc_inc_slow(void* p);
void pa_rc_dec_slow(void* p);
/* Global-root exit release: defers plain instances to pa_gc_shutdown. */
void pa_rc_dec_exit(void* p);
extern int pa_rc_stats_on_fast;   /* Exported alias of rc_stats_on. */
extern int pa_gc_phase_fast;      /* Exported alias of gc_phase. */
extern int pa_gc_incr_mark_fast;  /* Exported alias of incremental-mark enable flag (gates write barrier). */
void pa_gc_write_barrier(int64_t v);
/* Defer secondary-buffer frees while marking is active. */
int pa_gc_mark_active(void);
void pa_gc_defer_free(void* p);  /* Dijkstra insertion barrier: shades new value during marking. */
/* Gated insertion barrier; non-heap values miss the GC set lookup safely. */
static inline void pa_gc_insert_barrier(int64_t v) {
    if (__builtin_expect(pa_gc_incr_mark_fast != 0, 0)) pa_gc_write_barrier(v);
}

/* Enables atomic RC ops for shared objects under M>1 concurrent mode. */
extern int pa_rc_atomic_enabled;

/* The immortal check also reads mutable counts. Atomic mode must never
   mix ordinary loads with updates from another M. */
static inline uint32_t pa_rc_count_snapshot(const PyAdamasRc* h) {
    return __atomic_load_n(&h->rc, __ATOMIC_RELAXED);
}

#ifndef PA_RC_NO_INLINE
static inline void pa_rc_inc_fast(void* p) {
    if (__builtin_expect(pa_rc_stats_on_fast != 0, 0) ||
        __builtin_expect(p == NULL, 0)) {
        pa_rc_inc_slow(p);
        return;
    }
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    uint32_t count = pa_rc_count_snapshot(h);
    if (__builtin_expect(count == PYADAMAS_RC_IMMORTAL, 0)) return;
    if (__builtin_expect(count == 0, 0)) {
        pa_rc_inc_slow(p);   /* Delegate error reporting to slow path. */
        return;
    }
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        __atomic_add_fetch(&h->rc, 1, __ATOMIC_SEQ_CST);
        return;
    }
    h->rc++;
}
#endif /* !PA_RC_NO_INLINE */

#ifndef PA_RC_NO_INLINE
static inline void pa_rc_dec_fast(void* p) {
    if (__builtin_expect(pa_rc_stats_on_fast != 0, 0) ||
        __builtin_expect(pa_gc_phase_fast != 0, 0) ||
        __builtin_expect(p == NULL, 0)) {
        pa_rc_dec_slow(p);
        return;
    }
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    uint32_t cur = pa_rc_count_snapshot(h);
    if (__builtin_expect(cur == PYADAMAS_RC_IMMORTAL, 0)) return;
    /* Fast path handles rc > 1 only; drop to 0 delegates to slow path. */
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        if (cur > 1) {
            while (!__atomic_compare_exchange_n(&h->rc, &cur, cur - 1, 0,
                                               __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
                if (cur <= 1) break;
            }
            if (cur > 1) return;
        }
        pa_rc_dec_slow(p);
        return;
    }
    if (__builtin_expect(cur > 1, 1)) {
        h->rc = cur - 1;
        return;
    }
    pa_rc_dec_slow(p);
}
#endif /* !PA_RC_NO_INLINE */

/* Use inline RC fast paths internally; rt_core.c defines PA_RC_NO_INLINE to emit external symbols. */
#ifndef PA_RC_NO_INLINE
#define pa_rc_inc(p) pa_rc_inc_fast(p)
#define pa_rc_dec(p) pa_rc_dec_fast(p)
#else
/* rt_core.c calls external symbols. */
void pa_rc_inc(void* p);
void pa_rc_dec(void* p);
#endif

int64_t pa_rc_mark(void);
void pa_rc_temp(void* p);
void pa_rc_temp_unknown(int64_t v);
void pa_rc_temp_take(void* p);
void pa_rc_cleanup(int64_t mark);

/* Temporary GC root pin for C-local objects not yet returned to callers.
   pa_gc_pin retains and pushes onto temp_stack (does not transfer ownership);
   pa_gc_unpin pops by value and releases. Exception-safe via pa_rc_cleanup.
   Use only for short-lived construction windows, not per-element hot paths. */
static inline void pa_gc_pin(void* p) {
    if (!p) return;
    pa_rc_inc(p);
    pa_rc_temp(p);
}

static inline void pa_gc_unpin(void* p) {
    if (!p) return;
    pa_rc_temp_take(p);
    pa_rc_dec(p);
}

/* Scope-bound pin/unpin guard via GCC cleanup attribute.
   Note: cleanup does not run across longjmp; exception unwinding relies on temp_stack. */

static inline void pa_pin_cleanup_(void* pp) {
    void* p = *(void**)pp;
    if (p) pa_gc_unpin(p);
}

/* Declare cleanup guard _pa_pin_<var> and pin var for the current scope. */
#define PA_PIN_SCOPE(var)                                            \
    void* _pa_pin_##var __attribute__((cleanup(pa_pin_cleanup_), unused)) = \
        (void*)(var);                                                \
    pa_gc_pin((void*)(var))

/* Transfer ownership out of the scope guard without unpinning. */
#define PA_PIN_RELEASE(var) (_pa_pin_##var = NULL)

/* Scope-bound free() guard for malloc/calloc buffers. */
static inline void pa_free_cleanup_(void* pp) {
    void* p = *(void**)pp;
    free(p);
}

#define PA_FREE_SCOPE(var)                                          \
    void* _pa_free_##var __attribute__((cleanup(pa_free_cleanup_), unused)) = \
        (void*)(var)

/* Disarm free guard after transferring or manually freeing var. */
#define PA_FREE_RELEASE(var) (_pa_free_##var = NULL)
void pa_rc_shutdown(void);
void pa_register_literals(void** objs, int64_t n);
int64_t pa_tuple_inline_finish(int64_t base);

/* Invoked with payload pointer once a target is confirmed dying (after __del__). */
extern void (*pa_weak_hook)(void*);

void pa_weakref_enable(void);
int64_t pa_weakref_new(int64_t payload, int64_t shared);
int64_t pa_weakref_get(int64_t refobj);
int64_t pa_weakref_count(int64_t payload);
void pa_weakref_selftest(void);
void closure_destroy(void* p);
void closure_gc_release(void* p);
void* pa_closure_new(int64_t code, int64_t n_caps);

/* Pooled small-object fast-path toggle (PYADAMAS_STR_ALLOC_FAST=0 disables). */
extern int pa_alloc_fast;
/* Short-string pooled fast path; returns NULL if total exceeds pool classes. */
PyAdamasStr* pa_str_alloc_pool_fast(int64_t total);
/* 8-slot inline untracked list (kind 0/4) fast path; caller fills remaining fields. */
PyAdamasList* pa_list_inline8_alloc_fast(void);

/* Batch dec for kind-1 list elements; falls back in stats/GC/diag/atomic modes. */
void pa_rc_dec_heap_batch(int64_t* vals, int64_t n);
/* Batch-release [a0, b0) and [a1, b1) with a single mode check. */
void pa_rc_dec_heap_batch_ranges(int64_t* base, int64_t a0, int64_t b0, int64_t a1,
                                 int64_t b1);
/* Inline check that stats/collect/diag/atomic flags are all zero. */
/* Combined slow-mode bit (stats | collect | diag | atomic); updated only by pa_rc_mode_refresh().
   Starts at 1 conservatively until prologue refreshes it. */
extern int pa_rc_slow_mode;
void pa_rc_mode_refresh(void);
static inline int pa_rc_fast_mode_ok(void) {
    return !(__builtin_expect(pa_rc_slow_mode != 0, 0));
}
/* Fast batch release for [0, n); caller must verify pa_rc_fast_mode_ok(). */
void pa_rc_dec_heap_slice_fast(int64_t* vals, int64_t n);

void* pa_obj_new(int64_t size, void (*dtor)(void*), void (*release)(void*));
/* Value-type struct with hidden RC header and C struct payload. */
void* pa_struct_new(int64_t size);
void* pa_struct_copy(void* src, int64_t size);
void gc_mark(uintptr_t v);
void gc_scan_object(PyAdamasRc* h);
void pa_gc_add_roots(void** roots, int64_t n_roots);
void pa_gc_init(void** roots, int64_t n_roots, void* stack_top);
void pa_rc_stats_init(void);
void pa_disable_unknown_index(void);
void pa_gc_unref_child(void* p);
/* Release generator frame slot: own 1 = heap, 2 = unknown. */
void pa_gen_slot_release(int64_t* slot, int64_t own);
void pa_gc_collect(void);
void pa_gc_shutdown(void);
/* Drain deferred cross-M release queues for all Ms. */
void pa_heap_drain_all(void);

/* Ownership kind: 0 non-heap, 1 heap, 2 unknown (checked via RC index). */
static inline void pa_own_inc(int64_t own, int64_t v) {
    if (!v) return;
    if (own == 1) pa_rc_inc((void*)v);
    else if (own == 2) pa_rc_inc_unknown(v);
}

static inline void pa_own_dec(int64_t own, int64_t v) {
    if (!v) return;
    if (own == 1) pa_rc_dec((void*)v);
    else if (own == 2) pa_rc_dec_unknown(v);
}

/* During GC sweep, kind 2 must still probe the RC index before unreffing. */
static inline void pa_own_gc_unref(int64_t own, int64_t v) {
    if (!v) return;
    if (own == 1) pa_gc_unref_child((void*)v);
    else if (own == 2) pa_rc_dec_unknown(v);
}

/* Cross-stack GC scan exports for parked vthreads (rt_core.c). */
struct PyAdamasFrame;
void pa_gc_scan_frames_from(PyAdamasFrame* top);
void pa_gc_mark_word(uintptr_t v);
