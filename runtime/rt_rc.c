#define PA_RC_NO_INLINE
#include "rt_internal.h"
#include "rt_rc_internal.h"
#include <stdatomic.h>

/* External symbols called directly by generated code (header defines static inline variants). */
void pa_rc_inc(void* p);
void pa_rc_dec(void* p);
/* Defined by the self-hosted core runtime (core_finish); removes leaf index entries. */
void rc_index_del_leaf(PyAdamasRc* h);

/* Slow path for stats/trace/atomic modes; normal inc is inlined in the header. */
int pa_rc_atomic_enabled;   /* atomic RC for shared objects in M>1 mode */

/* Refresh combined fast-path gate whenever any slow-mode flag changes. */
int pa_rc_slow_mode = 1;   /* conservative slow path until prologue refreshes */

void pa_rc_mode_refresh(void) {
    /* Also folds in PYADAMAS_SUFFIX_ITUP_FAST=0 for self_suffix fast path. */
    pa_rc_slow_mode = (pa_rc_stats_on_fast != 0 || pa_gc_phase_fast != 0 ||
                       pa_diag_rc_on != 0 || pa_rc_atomic_enabled != 0 ||
                       pa_rc_suffix_itup_fast == 0)
                          ? 1
                          : 0;
}

void pa_rc_inc_slow(void* p) {
    if (rc_stats_on) stat_rc_inc++;
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    uint32_t count = pa_rc_count_snapshot(h);
    if (count == PYADAMAS_RC_IMMORTAL) return;
    if (count == 0) panic_c("refcount increment on a freed object");
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        __atomic_add_fetch(&h->rc, 1, __ATOMIC_SEQ_CST);
        return;
    }
    h->rc++;
}

/* Iterative trashcan for deep recursive container destruction (CPython-style).
 * When dtor recursion reaches RC_DESTROY_DEPTH_LIMIT, push zero-RC objects onto a
 * per-thread stack (still linked on the GC heap chain) and drain them iteratively when
 * the outermost frame returns to depth 0. gc_collect is deferred while rc_destroy_depth > 0
 * so GC never sweeps partially torn-down subtrees during __del__ allocations. */

/* 128 stays well within both 8 MiB main stacks and 256 KiB vthread stacks. */
#define RC_DESTROY_DEPTH_LIMIT 128

PA_MT_TLS int rc_destroy_depth;   /* active dtor recursion depth on this C stack */
static PA_MT_TLS int rc_drain_active;    /* prevents re-entrant trash draining */
PA_MT_TLS PyAdamasRc** rc_trash;  /* LIFO stack of deferred zero-RC objects */
PA_MT_TLS int64_t rc_trash_len;
PA_MT_TLS int64_t rc_trash_cap;

static void rc_release_zeroed(PyAdamasRc* h, void* p);

/* Lazily allocate and push when depth limit is hit. */
static void rc_trash_push(PyAdamasRc* h) {
    if (__builtin_expect(rc_trash_len == rc_trash_cap, 0)) {
        int64_t ncap = rc_trash_cap ? rc_trash_cap * 2 : 256;
        PyAdamasRc** ns = (PyAdamasRc**)realloc(rc_trash, sizeof(PyAdamasRc*) * (size_t)ncap);
        if (!ns) panic_c("out of memory");
        rc_trash = ns;
        rc_trash_cap = ncap;
    }
    rc_trash[rc_trash_len++] = h;
}

/* Drain deferred objects iteratively at depth 0 (dtor may push more items). */
static void rc_destroy_drain(void) {
    rc_drain_active = 1;
    while (rc_trash_len > 0) {
        PyAdamasRc* h = rc_trash[--rc_trash_len];
        rc_release_zeroed(h, (char*)h + PYADAMAS_RC_HDR);
    }
    rc_drain_active = 0;
}

/* Slow path for RC reaching zero or active GC phase; normal dec is inlined in header. */
void pa_rc_dec_slow(void* p) {
    /* Entry fast path for zero-RC SSO strings in exact-RC mode: return straight to str_pool
       when stats, GC phase, atomic RC, weakref hooks, and diagnostics are all inactive. */
    if (__builtin_expect(p != NULL && !pa_rc_atomic_enabled, 1)) {
        PyAdamasRc* fh = (PyAdamasRc*)p - 1;
        /* Check kind first so non-strings bail out in minimal instructions. */
        if (__builtin_expect(fh->kind == PYADAMAS_RC_STR && pa_str_sso_fast &&
                                 (fh->marked & ~PYADAMAS_STR_SPECIAL) == PYADAMAS_RC_UNTRACKED &&
                                 fh->rc == 1 && pa_gc_phase_fast == 0 &&
                                 pa_weak_hook == NULL,
                             0)) {
            if (fh->marked & PYADAMAS_STR_SPECIAL) {
                /* Inline strings cannot own a view or a Unicode index. */
                if (fh->size == sizeof(PyAdamasStr)) str_return_slot(fh);
                else str_pool_put(fh);
                return;
            }
            if (__builtin_expect(fh->size == (uint32_t)STR_SSO_OBJ_SIZE, 1)) {
                str_sso_free_fast(fh);
                return;
            }
            /* Non-SSO pooled strings share the same exact-RC fast return (str_pool_put frees oversized). */
            if (__builtin_expect(pa_alloc_fast != 0, 1)) {
                str_pool_put(fh);
                return;
            }
        }
        /* Fast return for 8-slot inline kind-0 lists (builders); fall back if grown or typed. */
        if (__builtin_expect(pa_alloc_fast && fh->kind == PYADAMAS_RC_LIST &&
                                 fh->marked == PYADAMAS_RC_UNTRACKED &&
                                 fh->rc == 1 &&
                                 fh->size == (uint32_t)((int64_t)sizeof(PyAdamasList) +
                                                        PYADAMAS_LIST_INLINE_BYTES) &&
                                 pa_gc_phase_fast == 0 &&
                                 pa_weak_hook == NULL,
                             0)) {
            PyAdamasList* l = (PyAdamasList*)p;
            if (__builtin_expect(l->elem_kind == 0 && l->heap_bits == NULL &&
                                     l->data == list_inline_at(l), 1)) {
                fh->rc = 0;
                list_inline_pool_put(fh);
                return;
            }
        }
    }
    if (rc_stats_on) stat_rc_dec++;
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (pa_rc_count_snapshot(h) == PYADAMAS_RC_IMMORTAL) return;
    if (gc_phase) {
        // During GC collection, only adjust counts or record pending edges; never free re-entrantly.
        gc_phase_dec(h, p);
        return;
    }
    int atomic_zero = 0;
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        for (;;) {
            uint32_t cur = __atomic_load_n(&h->rc, __ATOMIC_ACQUIRE);
            if (cur > 1) {
                if (__atomic_compare_exchange_n(&h->rc, &cur, cur - 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return;
                continue;
            }
            if (cur == 1) {
                if (__atomic_compare_exchange_n(&h->rc, &cur, 0, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
                    atomic_zero = 1;
                    break;
                }
                continue;
            }
            panic_c("refcount decrement on a freed object");
        }
    }
    if (atomic_zero && pa_heap_per_m_fast && pa_rc_owner_m(h) != (int)pa_cur_m) {
        /* Foreign M releasing the last atomic RC restores count to 1 and queues for owner M. */
        __atomic_store_n(&h->rc, 1, __ATOMIC_RELEASE);
        pa_heap_route_free(h);
        return;
    }
    if (!atomic_zero) {
        if (h->rc <= 0) panic_c("refcount decrement on a freed object");
    }
    // In per-M mode, route foreign-M final dec to the owner M deferred queue
    // so unlink never mutates another M's heap chain head.
    if (__builtin_expect(pa_heap_per_m_fast && h->rc == 1 &&
                         pa_rc_owner_m(h) != (int)pa_cur_m, 0)) {
        pa_heap_route_free(h);
        return;
    }
    if (atomic_zero || --h->rc == 0) {
        /* Push objects with dtors onto trashcan once recursion depth reaches limit. */
        if (__builtin_expect(rc_destroy_depth >= RC_DESTROY_DEPTH_LIMIT, 0) &&
            pa_rc_dtor_of(h) != NULL) {
            rc_trash_push(h);
            return;
        }
        rc_release_zeroed(h, p);
    }
}

/* Shared zero-RC release body (requires rc==0, gc_phase==0, owner M). */
static void rc_release_zeroed(PyAdamasRc* h, void* p) {
    void (*dtor)(void*) = pa_rc_dtor_of(h);
    /* SSO string fast release matching str_sso_alloc_fast (untracked leaf, no dtor). */
    if (__builtin_expect(h->kind == PYADAMAS_RC_STR, 1) &&
        __builtin_expect(pa_str_sso_fast && h->marked == PYADAMAS_RC_UNTRACKED &&
                             h->size == (uint32_t)STR_SSO_OBJ_SIZE &&
                             mstat_on == 0 && !rc_stats_on && pa_diag_rc_on == 0 &&
                             !pa_has_del_classes && pa_weak_hook == NULL,
                         1)) {
        str_sso_free_fast(h);
        return;
    }
    /* Slab leaf strings (SPECIAL|LEAF) in index-enabled programs: drop the index
       entry and return the slab slot directly. Views use STR_VIEW_SIZE and strings
       with a Unicode index (pub != len) stay on the generic release path. */
    if (__builtin_expect(h->kind == PYADAMAS_RC_STR, 1) &&
        __builtin_expect(h->marked == (PYADAMAS_STR_SPECIAL | PYADAMAS_RC_LEAF) &&
                             h->size != (uint32_t)STR_VIEW_SIZE &&
                             ((PyAdamasStr*)p)->pub == ((PyAdamasStr*)p)->len &&
                             mstat_on == 0 && !rc_stats_on && pa_diag_rc_on == 0 &&
                             pa_weak_hook == NULL,
                         1)) {
        if (__builtin_expect(rc_index_off == 0, 1)) rc_index_del_leaf(h);
        str_return_slot(h);
        return;
    }
    /* Keep self alive (0->1) during __del__ and call at most once (DEL_CALLED).
       If __del__ retains a reference (resurrection), keep on heap/index and skip teardown. */
    int depth_held = 0;
    if (h->kind == PYADAMAS_RC_INSTANCE && pa_has_del_classes &&
        !(h->marked & PYADAMAS_RC_DEL_CALLED) && !pa_in_user_del &&
        pa_instance_dunder_fn(p, 3) != NULL) {
        if (dtor) { rc_destroy_depth++; depth_held = 1; }
        h->marked |= PYADAMAS_RC_DEL_CALLED;
        int is_atomic = pa_rc_atomic_enabled;
        if (is_atomic) __atomic_store_n(&h->rc, 1, __ATOMIC_SEQ_CST);
        else h->rc = 1;
        pa_instance_call_del(p);
        int64_t after = is_atomic
                            ? (int64_t)__atomic_sub_fetch(&h->rc, 1, __ATOMIC_SEQ_CST)
                            : (int64_t)--h->rc;
        if (after > 0) {
            if (depth_held) {
                rc_destroy_depth--;
                if (__builtin_expect(rc_destroy_depth == 0 && !rc_drain_active &&
                                         rc_trash_len != 0, 0))
                    rc_destroy_drain();
            }
            return;
        }
    }
    /* Notify weakref side table only after final death is confirmed (past __del__ resurrection). */
    if (__builtin_expect(pa_weak_hook != NULL, 0)) pa_weak_hook(p);
    // Ownership release stats (owner != current M indicates cross-M release).
    if (mstat_on > 0) {
        int msl = mstat_slot();
        mstat_free_n[msl]++;
        if ((int)h->pad != msl) mstat_cross_n[msl]++;
    }
    if (rc_stats_on) stat_rc_free++;
    if (__builtin_expect(pa_diag_rc_on != 0, 0)) pa_diag_rc_free(p, (int32_t)h->kind);
    // Clean inline integer tuple (LIST + UNTRACKED|ITUPLE): return directly to dedicated pool.
    if (h->kind == PYADAMAS_RC_LIST && (h->marked & PYADAMAS_RC_ITUPLE)) {
        h->rc = 0;
        tuple_itup_pool_put(h);
        return;
    }
    // Fast return for untracked inline kind-0 tuples with no bitmap or external buffer.
    if (h->kind == PYADAMAS_RC_LIST && (h->marked & PYADAMAS_RC_UNTRACKED)) {
        PyAdamasList* l = (PyAdamasList*)p;
        /* Deregister untracked kind0/4 lists from rc_index before pooling so stale entries
           cannot match reused addresses or stray integers (guarded out when index is disabled). */
        untracked_index_del(h);
        if (h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE_BYTES) {
            if (l->elem_kind == 0 && !l->heap_bits && l->data == list_inline_at(l)) {
                list_inline_pool_put(h);
                return;
            }
        } else if (h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE4_BYTES) {
            if (l->elem_kind == 0 && !l->heap_bits && l->data == list_inline_at(l)) {
                list_inline4_pool_put(h);
                return;
            }
        }
    }
    // Skip rc_unlink call overhead for untracked leaves (not on the GC heap chain).
    /* Count recursion depth only for objects that have a dtor. */
    if (dtor && !depth_held) rc_destroy_depth++;
    if (!(h->marked & PYADAMAS_RC_UNTRACKED)) rc_unlink(h);
    else untracked_index_del(h);   /* paired untracked rc_index deregistration */
    if (dtor) dtor(p);
    if (dtor) {
        rc_destroy_depth--;
        /* Drain trashcan at depth 0 before returning the outer block to its pool. */
        if (__builtin_expect(rc_destroy_depth == 0 && !rc_drain_active &&
                                 rc_trash_len != 0, 0))
            rc_destroy_drain();
    }
    if (h->kind == PYADAMAS_RC_STR) str_pool_put(h);
    else if (h->kind == PYADAMAS_RC_CPYFLOAT) float_box_pool_put(h);
    else if (h->kind == PYADAMAS_RC_LIST && h->size == (int64_t)sizeof(PyAdamasList))
        list_pool_put(h);
    else if (h->kind == PYADAMAS_RC_LIST &&
             h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE_BYTES)
        list_inline_pool_put(h);
    else if (h->kind == PYADAMAS_RC_LIST &&
             h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE4_BYTES)
        list_inline4_pool_put(h);
    else if (h->kind == PYADAMAS_RC_DICT && h->size == (int64_t)sizeof(PyAdamasDict))
        dict_pool_put(h);
#if !PA_INST_POOL_OFF
    else if (h->kind == PYADAMAS_RC_INSTANCE && inst_pool_put(h)) {
        /* Instance blocks return to the slab pool. */
    }
#endif
    else PA_DBG_FREE(h);
}

/* Fast batch release for kind-1 ranges (caller already verified all mode flags are 0). */
void pa_rc_dec_heap_slice_fast(int64_t* vals, int64_t n) {
    int64_t i = 0;
    /* Skip runs of 4 null/immortal elements at once (PYADAMAS_DEC_IMM4=0 disables). */
    if (__builtin_expect(pa_rt_dec_imm4 != 0, 1)) {
        for (; i + 4 <= n; i += 4) {
            const int64_t* q = vals + i;
            int64_t v = q[0];
            if (v && ((const PyAdamasRc*)(uintptr_t)v - 1)->rc != PYADAMAS_RC_IMMORTAL) break;
            v = q[1];
            if (v && ((const PyAdamasRc*)(uintptr_t)v - 1)->rc != PYADAMAS_RC_IMMORTAL) break;
            v = q[2];
            if (v && ((const PyAdamasRc*)(uintptr_t)v - 1)->rc != PYADAMAS_RC_IMMORTAL) break;
            v = q[3];
            if (v && ((const PyAdamasRc*)(uintptr_t)v - 1)->rc != PYADAMAS_RC_IMMORTAL) break;
        }
    }
    for (; i < n; ++i) {
        int64_t v = vals[i];
        if (!v) continue;
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
        /* Check rc==1 first (common exclusive-owner case); other counts fall through to generic loop. */
        if (__builtin_expect(h->rc == 1, 1)) {
            // rc==1 fast path: combine kind and marked into one 16-bit comparison for inline tuples.
            uint16_t kind_marked;
            memcpy(&kind_marked, (const char*)h + offsetof(PyAdamasRc, kind),
                   sizeof kind_marked);
            // Clean inline integer tuple fast return (dedicated pool invariant).
            if (kind_marked == (uint16_t)(PYADAMAS_RC_LIST |
                                          ((PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_ITUPLE) << 8))) {
                h->rc = 0;
                tuple_itup_pool_put(h);
                continue;
            }
            if (kind_marked == (uint16_t)(PYADAMAS_RC_LIST | (PYADAMAS_RC_UNTRACKED << 8))) {
                /* Defer to pa_rc_dec_slow when index maintenance is active so rc_index stays consistent. */
                if (__builtin_expect(rc_index_off == 0 && rc_index_readonly == 0, 0)) {
                    pa_rc_dec_slow((void*)(uintptr_t)v);
                    continue;
                }
                if (h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE_BYTES) {
                    PyAdamasList* t = (PyAdamasList*)(h + 1);
                    if (t->elem_kind == 0 && !t->heap_bits && t->data == list_inline_at(t)) {
                        // Zero rc before pooling: pool invariant requires rc==0 so stray decs panic instead
                        // of double-freeing and handing out duplicate blocks.
                        h->rc = 0;
                        list_inline_pool_put(h);
                        continue;
                    }
                } else if (h->size == (int64_t)sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE4_BYTES) {
                    PyAdamasList* t = (PyAdamasList*)(h + 1);
                    if (t->elem_kind == 0 && !t->heap_bits && t->data == list_inline_at(t)) {
                        h->rc = 0;
                        list_inline4_pool_put(h);
                        continue;
                    }
                }
            }
            pa_rc_dec_slow((void*)(uintptr_t)v);
            continue;
        }
        if (h->rc == PYADAMAS_RC_IMMORTAL) continue;
        if (h->rc > 1) {
            h->rc--;
            continue;
        }
        panic_c("refcount decrement on a freed object");
    }
}

void pa_rc_dec_heap_batch(int64_t* vals, int64_t n) {
    if (__builtin_expect(pa_rc_stats_on_fast != 0 || pa_gc_phase_fast != 0 ||
                         pa_diag_rc_on != 0 || pa_rc_atomic_enabled != 0, 0)) {
        for (int64_t i = 0; i < n; ++i) pa_rc_dec((void*)(uintptr_t)vals[i]);
        return;
    }
    pa_rc_dec_heap_slice_fast(vals, n);
}

/* Batch-release two ranges on base with a single mode check (for pa_list_self_suffix). */
void pa_rc_dec_heap_batch_ranges(int64_t* base, int64_t a0, int64_t b0, int64_t a1,
                                 int64_t b1) {
    if (b0 <= a0 && b1 <= a1) return;
    if (__builtin_expect(pa_rc_stats_on_fast != 0 || pa_gc_phase_fast != 0 ||
                         pa_diag_rc_on != 0 || pa_rc_atomic_enabled != 0, 0)) {
        for (int64_t i = a0; i < b0; ++i) pa_rc_dec((void*)(uintptr_t)base[i]);
        for (int64_t i = a1; i < b1; ++i) pa_rc_dec((void*)(uintptr_t)base[i]);
        return;
    }
    if (b0 > a0) pa_rc_dec_heap_slice_fast(base + a0, b0 - a0);
    if (b1 > a1) pa_rc_dec_heap_slice_fast(base + a1, b1 - a1);
}

/* External symbol called by generated code (header defines static inline version). */
void pa_rc_inc(void* p) {
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    uint32_t count = pa_rc_count_snapshot(h);
    if (count == PYADAMAS_RC_IMMORTAL) return;
    if (count == 0) { pa_rc_inc_slow(p); return; }
    if (pa_rc_stats_on_fast) { pa_rc_inc_slow(p); return; }
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        __atomic_add_fetch(&h->rc, 1, __ATOMIC_SEQ_CST);
        return;
    }
    h->rc++;
}

void pa_rc_dec(void* p) {
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (pa_rc_count_snapshot(h) == PYADAMAS_RC_IMMORTAL) return;
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        pa_rc_dec_slow(p);   /* atomic mode always takes slow path */
        return;
    }
    if (pa_rc_stats_on_fast || pa_gc_phase_fast || h->rc <= 1) {
        pa_rc_dec_slow(p);
        return;
    }
    h->rc--;
}

/* Exit release for global roots (PYADAMAS_EXIT_DEC_ELIDE=0 restores plain pa_rc_dec).
   When no class defines __del__, skip recursive instance decs and let pa_gc_shutdown sweep them. */
void pa_rc_dec_exit(void* p) {
    if (p != NULL && __builtin_expect(pa_has_del_classes == 0, 1)) {
        PyAdamasRc* h = (PyAdamasRc*)p - 1;
        if (h->kind == PYADAMAS_RC_INSTANCE &&
            !(h->marked & (PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_LEAF)))
            return;   /* deferred to pa_gc_shutdown */
    }
    pa_rc_dec(p);
}
