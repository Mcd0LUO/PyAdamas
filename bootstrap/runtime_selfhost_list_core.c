/* Core list operations and element-kind state machine from runtime/rt_list.c
   (10/17 remaining exports; pool/allocator and ITUPLE suffix stay in C). */
#include "rt_internal.h"
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_list_norm_idx(int64_t i, int64_t n);
extern int64_t kernel_rt_list_grow_cap(int64_t cur, int64_t need);
extern int64_t kernel_rt_list_prep_plan(int64_t kind, int64_t vk, int64_t vh, int64_t* out, int64_t cap);
extern int64_t kernel_rt_list_store_kind_plan(int64_t kind, int64_t heap, int64_t vh,
                                              int64_t has_bits, int64_t* out, int64_t cap);
extern int64_t kernel_rt_list_bits_set_range(uint32_t* bits, int64_t lo, int64_t hi);
extern int64_t kernel_rt_list_fill_words(int64_t* dst, int64_t n, int64_t v);
extern int64_t kernel_rt_list_slice_reuse_ok(int64_t same, int64_t rc, int64_t old_kind,
                                             int64_t has_bits, int64_t heap, int64_t src_kind,
                                             int64_t lo, int64_t hi, int64_t src_len, int64_t old_cap);
extern int64_t kernel_rt_list_dyn_arg_ok(int64_t got, int64_t want);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static void pilot_list_bits_reserve(PyAdamasList* l, int64_t ncap) {
    int64_t nwords = (ncap + 63) >> 6;
    int64_t owords = l->bits_cap;
    if (nwords <= owords) return;
    pa_list_clear_itup(l);
    uint64_t* nb = (uint64_t*)calloc((size_t)nwords, sizeof(uint64_t));
    if (!nb) panic_c("out of memory");
    if (l->heap_bits) {
        memcpy(nb, l->heap_bits, sizeof(uint64_t) * (size_t)owords);
        free(l->heap_bits);
    }
    l->heap_bits = nb;
    l->bits_cap = nwords;
}

static int64_t pilot_list_float_store_bits(int64_t v, int64_t heap) {
    if (heap == 4) return v;
    double d = heap == 0 ? (double)v : pa_any_to_f64(v);
    int64_t bits = 0;
    memcpy(&bits, &d, sizeof bits);
    return bits;
}

static void pilot_list_fill_rc_inc(int64_t v, int64_t n) {
    void* p = (void*)(uintptr_t)v;
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (__builtin_expect(pa_rc_stats_on_fast != 0, 0)) goto per_elem;
    if (__builtin_expect(h->rc == PYADAMAS_RC_IMMORTAL, 0)) return;
    if (__builtin_expect(h->rc == 0 || h->rc >= PYADAMAS_RC_IMMORTAL, 0)) goto per_elem;
    if (n > (int64_t)PYADAMAS_RC_IMMORTAL) goto per_elem;
    if ((uint64_t)h->rc + (uint64_t)n >= PYADAMAS_RC_IMMORTAL) goto per_elem;
    if (__builtin_expect(pa_rc_atomic_enabled != 0, 0)) {
        __atomic_add_fetch(&h->rc, (uint32_t)n, __ATOMIC_SEQ_CST);
        return;
    }
    h->rc += (uint32_t)n;
    return;
per_elem:
    for (int64_t i = 0; i < n; ++i) pa_rc_inc(p);
}

void pa_dyn_list_arg_check(PyAdamasList* l, int64_t want) {
    int64_t v = (int64_t)(uintptr_t)l;
    if (want >= 16) {
        if (v == 0) return;
        want -= 16;
    }
    if (!pa_unknown_is_heap(v))
        pa_raise_c("TypeError", "list argument representation mismatch in dynamic call");
    PyAdamasRc* h = (PyAdamasRc*)l - 1;
    if (h->kind != PYADAMAS_RC_LIST)
        pa_raise_c("TypeError", "list argument representation mismatch in dynamic call");
    if (!kernel_rt_list_dyn_arg_ok(l->elem_kind, want))
        pa_raise_c("TypeError", "list argument representation mismatch in dynamic call");
}
MARK(pa_dyn_list_arg_check);

void pa_list_prep(PyAdamasList* l, int64_t v, int64_t vk, int64_t owned) {
    int64_t vh = 0;
    if (vk == 2 && l->elem_kind != 4 && l->elem_kind != 2)
        vh = pa_unknown_is_heap(v) ? 1 : 0;
    int64_t plan[3];
    if (kernel_rt_list_prep_plan(l->elem_kind, vk, vh, plan, 3) < 0) {
        pa_raise_c("TypeError", "list[float] cannot store non-float value");
        return;
    }
    if (plan[2] == -2) {
        (void)pa_any_to_f64(v);
        return;
    }
    if (plan[1]) pa_rc_track(l);
    l->elem_kind = plan[0];
    if (!owned && vk != 0 && vk != 4) pa_own_inc((int)plan[2], v);
}
MARK(pa_list_prep);

void pa_list_store_kind(PyAdamasList* l, int64_t i, int64_t v, int64_t heap) {
    int64_t vh = heap == 2 ? pa_unknown_is_heap(v) : (heap == 4 ? 0 : heap);
    int64_t plan[5];
    (void)kernel_rt_list_store_kind_plan(l->elem_kind, heap, vh, l->heap_bits != NULL, plan, 5);
    if (plan[1]) pa_rc_track(l);
    if (plan[2]) pilot_list_bits_reserve(l, l->cap);
    l->elem_kind = plan[0];
    if (plan[3] && l->heap_bits) {
        uint64_t m = (uint64_t)1 << (i & 63);
        if (plan[4]) l->heap_bits[i >> 6] |= m;
        else l->heap_bits[i >> 6] &= ~m;
    }
}
MARK(pa_list_store_kind);

void pa_list_fill(PyAdamasList* l, int64_t v, int64_t n, int64_t heap) {
    if (!l || n <= 0) return;
    int kind = (int)l->elem_kind;
    if ((heap == 0 || heap == 4) &&
        (kind == (int)heap || (kind == 3 && l->len == 0))) {
        if (l->len > INT64_MAX - n) goto slow;
        int64_t total = l->len + n;
        if (total > l->cap) list_buf_grow(l, total);
        if (kind == 3) l->elem_kind = heap;
        (void)kernel_rt_list_fill_words(l->data + l->len, n, v);
        l->len = total;
        return;
    }
    if (heap == 1) {
        if (kind != 1 && kind != 2 && !(kind == 3 && l->len == 0)) goto slow;
        if (l->len > INT64_MAX - n) goto slow;
        int64_t total = l->len + n;
        if (total > l->cap) {
            list_buf_grow(l, total);
            if (l->heap_bits) pilot_list_bits_reserve(l, l->cap);
        }
        if (kind == 3) {
            l->elem_kind = 1;
        } else if (kind == 2) {
            if (!l->heap_bits && l->len == 0) pilot_list_bits_reserve(l, l->cap);
            if (l->heap_bits) (void)kernel_rt_list_bits_set_range((uint32_t*)l->heap_bits, l->len, total);
        }
        pa_gc_insert_barrier(v);
        pilot_list_fill_rc_inc(v, n);
        (void)kernel_rt_list_fill_words(l->data + l->len, n, v);
        l->len = total;
        return;
    }
slow:
    for (int64_t i = 0; i < n; ++i) {
        if (heap == 1) pa_rc_inc((void*)(uintptr_t)v);
        pa_list_append(l, v, heap);
    }
}
MARK(pa_list_fill);

void pa_list_copy_range(PyAdamasList* dst, PyAdamasList* src, int64_t lo, int64_t hi, int64_t heap) {
    if (lo >= 0 && lo <= hi && hi <= src->len) {
        int64_t n = hi - lo;
        if (n == 0) return;
        if (dst->len + n > dst->cap) {
            int64_t ncap = kernel_rt_list_grow_cap(dst->cap, dst->len + n);
            list_buf_grow(dst, ncap);
            if (dst->heap_bits) pilot_list_bits_reserve(dst, dst->cap);
        }
        int kind = (int)dst->elem_kind;
        if ((kind == 0 && heap == 0 && src->elem_kind == 0) ||
            (kind == 4 && heap == 4 && src->elem_kind == 4)) {
            memcpy(dst->data + dst->len, src->data + lo, (size_t)n * sizeof(int64_t));
            dst->len += n;
        } else if (kind == 1 && heap == 1 && src->elem_kind == 1) {
            int64_t* d = dst->data + dst->len;
            memcpy(d, src->data + lo, (size_t)n * sizeof(int64_t));
            for (int64_t i = 0; i < n; ++i) pa_rc_inc((void*)(uintptr_t)d[i]);
            dst->len += n;
        } else {
            for (int64_t i = 0; i < n; ++i) {
                int64_t v = src->data[lo + i];
                pa_list_prep(dst, v, heap, 0);
                pa_list_append(dst, v, heap);
            }
        }
        return;
    }
    for (int64_t k = lo; k < hi; ++k) {
        int64_t v = pa_list_get(src, k);
        pa_list_prep(dst, v, heap, 0);
        pa_list_append(dst, v, heap);
    }
}
MARK(pa_list_copy_range);

int64_t pa_list_slice_reuse_do(PyAdamasList* old, PyAdamasList* src, int64_t lo,
                               int64_t hi, int64_t heap) {
    if (!old || !src) return 0;
    int64_t ok = kernel_rt_list_slice_reuse_ok(
        old == src ? 1 : 0,
        (int64_t)(((PyAdamasRc*)old - 1)->rc),
        old->elem_kind,
        old->heap_bits != NULL ? 1 : 0,
        heap,
        src->elem_kind,
        lo, hi, src->len, old->cap);
    if (!ok) return 0;
    int64_t n = hi - lo;
    if (n > 0) memcpy(old->data, src->data + lo, (size_t)n * sizeof(int64_t));
    old->len = n;
    return (int64_t)(uintptr_t)old;
}
MARK(pa_list_slice_reuse_do);

int64_t pa_list_get(PyAdamasList* l, int64_t i) {
    int64_t idx = kernel_rt_list_norm_idx(i, l->len);
    if (idx < 0) pa_raise_c("IndexError", "list index out of range");
    return l->data[idx];
}
MARK(pa_list_get);

int64_t pa_tuple_dynamic_get(PyAdamasList* t, int64_t i, PyAdamasStr* tags) {
    int64_t value = pa_list_get(t, i);
    int64_t idx = kernel_rt_list_norm_idx(i, t->len);
    if (idx < 0 || idx >= tags->len)
        pa_raise_c("TypeError", "tuple shape does not match descriptor");
    switch (tags->data[idx]) {
        case 'f': return pa_dynamic_scalar(value, 1);
        case 'b': return pa_dyn_bool(value);
        case 'n': return pa_dyn_none();
        default: pa_rc_inc_unknown(value); return value;
    }
}
MARK(pa_tuple_dynamic_get);

void pa_list_set(PyAdamasList* l, int64_t i, int64_t v, int64_t heap) {
    pa_gc_insert_barrier(v);
    if (l->elem_kind == 4 && heap != 4) {
        v = pilot_list_float_store_bits(v, heap);
        heap = 4;
    }
    int64_t idx = kernel_rt_list_norm_idx(i, l->len);
    if (idx < 0) pa_raise_c("IndexError", "list assignment index out of range");
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    int64_t old = l->data[idx];
    l->data[idx] = v;
    pa_list_store_kind(l, idx, v, heap);
    pa_own_dec(kind, old);
}
MARK(pa_list_set);

void pa_list_set_len(PyAdamasList* l, int64_t n) {
    if (n < 0 || n > l->len) panic_c("invalid list length");
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    int64_t drop = l->len - n;
    if (drop <= 0) return;
    if (kind == 0) {
        l->len = n;
        return;
    }
    int64_t stack_snap[PYADAMAS_LIST_INLINE_CAP];
    int64_t* snap = stack_snap;
    if (drop > PYADAMAS_LIST_INLINE_CAP) {
        snap = (int64_t*)malloc(sizeof(int64_t) * (size_t)drop);
        if (!snap) panic_c("out of memory");
    }
    memcpy(snap, l->data + n, sizeof(int64_t) * (size_t)drop);
    l->len = n;
    for (int64_t i = drop - 1; i >= 0; --i) pa_own_dec(kind, snap[i]);
    if (snap != stack_snap) free(snap);
}
MARK(pa_list_set_len);
