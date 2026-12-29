/* Unknown-value RC and heap probe wrappers closing runtime/rt_core_unknown.c
   (5/5 exports). Address range/alignment decisions run as a kernel. */
#define PA_RC_NO_INLINE
#include "rt_internal.h"
#include "rt_rc_internal.h"
#include "rt_gc_internal.h"
#include "rt_core_internal.h"

extern int64_t kernel_rt_unknown_probe_ok(int64_t addr);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

/* Register fast-path inline-pool tuples in the RC index when the module maintains an index. */
int64_t pa_tuple_inline_finish(int64_t base) {
    /* Match rc_alloc_untracked_ex, including readonly leaf registration. */
    rc_index_put_leaf((PyAdamasRc*)(uintptr_t)base);
    return base + PYADAMAS_RC_HDR;
}

/* Register static string literals (immortal, untracked) in the RC index for unknown probes. */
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
    if (!rc_index_off) return rc_index_has(h);
    /* Reject small integers before alignment check (e.g. 336 is 16-byte aligned). */
    if (!kernel_rt_unknown_probe_ok((int64_t)(uintptr_t)h)) return 0;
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

MARK(pa_rc_dec_unknown);
MARK(pa_rc_inc_unknown);
MARK(pa_register_literals);
MARK(pa_tuple_inline_finish);
MARK(pa_unknown_is_heap_slow);
