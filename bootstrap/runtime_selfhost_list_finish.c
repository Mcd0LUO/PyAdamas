/* Remaining list allocation/append/suffix wrappers closing runtime/rt_list.c (24/24 exports). */
#include "rt_internal.h"
#include "rt_list_internal.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_list_new_plan(int64_t cap, int64_t elem_kind,
                                       int64_t untracked_on, int64_t alloc_fast);
extern int64_t kernel_rt_list_filled_size_ok(int64_t n);
extern int64_t kernel_rt_list_kind0_untracked(int64_t eq_zero);
extern int64_t kernel_rt_list_append_grow_cap(int64_t cap, int64_t grow32, int64_t grow64);
extern int64_t kernel_rt_list_append_kind_plan(int64_t kind, int64_t heap,
                                               int64_t v_is_heap, int64_t untracked_on);
extern int64_t kernel_rt_list_append_bits_action(int64_t heap, int64_t elem_kind,
                                                 int64_t length, int64_t has_bits,
                                                 int64_t from_float);
extern int64_t kernel_rt_list_append_bit_is_heap(int64_t heap, int64_t v_is_heap);
extern int64_t kernel_rt_list_drop_bits_plan(int64_t has_bits);
extern int64_t kernel_rt_list_suffix_fast_ok(int64_t elem_kind, int64_t hi, int64_t length,
                                             int64_t lo, int64_t slow_mode,
                                             int64_t rc_index_off);
extern int64_t kernel_rt_list_suffix_pool_fits(int64_t count, int64_t lo, int64_t max_count);

extern void original_pa_list_buf_pool_shutdown(void);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static int pilot_list_kind0_untracked_on(void) {
    static PA_MT_TLS int on = -1;
    if (on < 0) {
        const char* e = getenv("PYADAMAS_LIST_KIND0_UNTRACKED");
        int eq_zero = (e && strlen(e) == 1 && e[0] == '0') ? 1 : 0;
        on = (int)kernel_rt_list_kind0_untracked(eq_zero);
    }
    return on;
}

PyAdamasList* pa_list_new(int64_t cap, int64_t elem_kind) {
    int64_t plan = kernel_rt_list_new_plan(cap, elem_kind,
                                           pilot_list_kind0_untracked_on(), pa_alloc_fast);
    if (plan == -1) panic_c("negative list capacity");
    if (plan == -2) panic_c("invalid list element kind");
    const int untracked = (plan == 1 || plan == 3 || plan == 5 || plan == 7);
    if (plan == 1) {
        PyAdamasList* l = pa_list_inline8_alloc_fast();
        l->len = 0;
        l->elem_kind = elem_kind;
        l->heap_bits = NULL;
        l->bits_cap = 0;
        return l;
    }
    PyAdamasList* l;
    if (plan == 2 || plan == 3) {
        l = untracked ? (PyAdamasList*)rc_alloc_untracked_ex(
                            (int64_t)sizeof(PyAdamasList), list_destroy, list_gc_release,
                            PYADAMAS_RC_LIST, PYADAMAS_LIST_INLINE4_BYTES)
                      : (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                                   list_gc_release, PYADAMAS_RC_LIST,
                                                   PYADAMAS_LIST_INLINE4_BYTES);
        l->cap = PYADAMAS_LIST_INLINE4_CAP;
        l->data = list_inline_at(l);
    } else if (plan == 4 || plan == 5) {
        l = untracked ? (PyAdamasList*)rc_alloc_untracked_ex(
                            (int64_t)sizeof(PyAdamasList), list_destroy, list_gc_release,
                            PYADAMAS_RC_LIST, PYADAMAS_LIST_INLINE_BYTES)
                      : (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                                   list_gc_release, PYADAMAS_RC_LIST,
                                                   PYADAMAS_LIST_INLINE_BYTES);
        l->cap = PYADAMAS_LIST_INLINE_CAP;
        l->data = list_inline_at(l);
    } else {
        l = untracked ? (PyAdamasList*)rc_alloc_untracked(
                            (int64_t)sizeof(PyAdamasList), list_destroy, list_gc_release,
                            PYADAMAS_RC_LIST)
                      : (PyAdamasList*)rc_alloc((int64_t)sizeof(PyAdamasList), list_destroy,
                                                list_gc_release, PYADAMAS_RC_LIST);
        l->cap = 0;
        l->data = NULL;
        list_buf_grow(l, cap);
    }
    l->len = 0;
    l->elem_kind = elem_kind;
    l->heap_bits = NULL;
    l->bits_cap = 0;
    return l;
}
MARK(pa_list_new);

PyAdamasList* pa_list_new_filled(int64_t n, int64_t elem_kind, int64_t a, int64_t b,
                                  int64_t c, int64_t d) {
    if (!kernel_rt_list_filled_size_ok(n)) panic_c("bad filled list size");
    PyAdamasList* l;
    if (elem_kind == 0 && pilot_list_kind0_untracked_on()) {
        l = (PyAdamasList*)rc_alloc_untracked_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                                 list_gc_release, PYADAMAS_RC_LIST,
                                                 PYADAMAS_LIST_INLINE_BYTES);
    } else {
        l = (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                       list_gc_release, PYADAMAS_RC_LIST,
                                       PYADAMAS_LIST_INLINE_BYTES);
    }
    l->len = n;
    l->cap = PYADAMAS_LIST_INLINE_CAP;
    l->elem_kind = elem_kind;
    l->heap_bits = NULL;
    l->bits_cap = 0;
    l->data = list_inline_at(l);
    l->data[0] = a;
    if (n > 1) l->data[1] = b;
    if (n > 2) l->data[2] = c;
    if (n > 3) l->data[3] = d;
    return l;
}
MARK(pa_list_new_filled);

PyAdamasList* pa_tuple_new_filled(int64_t n, int64_t elem_kind, int64_t a, int64_t b,
                                  int64_t c, int64_t d) {
    if (!kernel_rt_list_filled_size_ok(n)) panic_c("bad filled tuple size");
    PyAdamasList* l;
    if (elem_kind == 0) {
        l = (PyAdamasList*)rc_alloc_untracked_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                                 list_gc_release, PYADAMAS_RC_LIST,
                                                 PYADAMAS_LIST_INLINE_BYTES);
    } else {
        l = (PyAdamasList*)rc_alloc_ex((int64_t)sizeof(PyAdamasList), list_destroy,
                                       list_gc_release, PYADAMAS_RC_LIST,
                                       PYADAMAS_LIST_INLINE_BYTES);
    }
    l->len = n;
    l->cap = PYADAMAS_LIST_INLINE_CAP;
    l->elem_kind = elem_kind;
    l->heap_bits = NULL;
    l->bits_cap = 0;
    l->data = list_inline_at(l);
    l->data[0] = a;
    if (n > 1) l->data[1] = b;
    if (n > 2) l->data[2] = c;
    if (n > 3) l->data[3] = d;
    if (elem_kind == 0) ((PyAdamasRc*)l)[-1].marked |= PYADAMAS_RC_ITUPLE;
    return l;
}
MARK(pa_tuple_new_filled);

static int64_t pilot_list_float_store_bits(int64_t v, int64_t heap) {
    if (heap == 4) return v;
    double d = 0.0;
    if (heap == 0) d = (double)v;
    else d = pa_any_to_f64(v);
    int64_t bits = 0;
    memcpy(&bits, &d, sizeof bits);
    return bits;
}

static void pilot_list_bits_reserve(PyAdamasList* l, int64_t ncap) {
    int64_t nwords = (ncap + 63) >> 6;
    int64_t owords = l->bits_cap;
    if (nwords <= owords) return;
    pa_list_clear_itup(l);
    /* Match list_buf_put's 64-byte size classes so the base pool can recycle this buffer. */
    int64_t bcap = nwords;
    int64_t bytes = nwords * (int64_t)sizeof(uint64_t);
    if (bytes <= 8192) bcap = (((bytes + 63) / 64) * 64) / (int64_t)sizeof(uint64_t);
    uint64_t* nb = (uint64_t*)calloc((size_t)bcap, sizeof(uint64_t));
    if (!nb) panic_c("out of memory");
    if (l->heap_bits) {
        memcpy(nb, l->heap_bits, sizeof(uint64_t) * (size_t)owords);
        free(l->heap_bits);
    }
    l->heap_bits = nb;
    l->bits_cap = bcap;
}

void pa_list_append(PyAdamasList* l, int64_t v, int64_t heap) {
    pa_gc_insert_barrier(v);
    if (l->elem_kind == 4 && heap != 4) {
        v = pilot_list_float_store_bits(v, heap);
        heap = 4;
    }
    if (l->len == l->cap) {
        int64_t ncap = kernel_rt_list_append_grow_cap(l->cap, pa_rt_list_grow32,
                                                      pa_rt_list_grow64);
        list_buf_grow(l, ncap);
        if (l->heap_bits) pilot_list_bits_reserve(l, l->cap);
    }
    /* Only probe unknown values; static kinds never dereference v. */
    const int v_is_heap = heap == 2 ? (pa_unknown_is_heap(v) ? 1 : 0) : 0;
    int64_t plan = kernel_rt_list_append_kind_plan(l->elem_kind, heap, v_is_heap,
                                                   pilot_list_kind0_untracked_on());
    int new_kind = (int)(plan & 15);
    if ((plan & 16) != 0) pa_rc_track(l);
    int from_float = (int)((plan >> 5) & 1);
    l->elem_kind = new_kind;
    int64_t act = kernel_rt_list_append_bits_action(heap, l->elem_kind, l->len,
                                                    l->heap_bits ? 1 : 0, from_float);
    if (act == 1) {
        free(l->heap_bits);
        l->heap_bits = NULL;
        l->bits_cap = 0;
    } else if (act == 2) {
        pilot_list_bits_reserve(l, l->cap);
    }
    if (l->heap_bits) {
        uint64_t* w = &l->heap_bits[l->len >> 6];
        uint64_t m = (uint64_t)1 << (l->len & 63);
        if (kernel_rt_list_append_bit_is_heap(heap, v_is_heap))
            *w |= m;
        else
            *w &= ~m;
    }
    l->data[l->len++] = v;
}
MARK(pa_list_append);

void pa_list_drop_bits(PyAdamasList* l) {
    if (kernel_rt_list_drop_bits_plan(l->heap_bits ? 1 : 0)) {
        free(l->heap_bits);
        l->heap_bits = NULL;
        l->bits_cap = 0;
    }
}
MARK(pa_list_drop_bits);

static void pilot_list_release_range(PyAdamasList* l, int kind, int64_t a, int64_t b) {
    kind = list_own_kind(kind);
    if (kind == 0 || a >= b) return;
    if (kind == 1) {
        pa_rc_dec_heap_batch(l->data + a, b - a);
        return;
    }
    for (int64_t i = a; i < b; ++i) {
        if (kind == 2 && l->heap_bits) {
            if ((l->heap_bits[i >> 6] >> (i & 63)) & 1)
                pa_rc_dec((void*)(uintptr_t)l->data[i]);
        } else {
            pa_own_dec(kind, l->data[i]);
        }
    }
}

static inline __attribute__((always_inline)) void pilot_list_suffix_finish(
        PyAdamasList* l, int64_t lo, int64_t hi, int64_t n) {
    (void)n;
    int64_t keep = hi - lo;
    if (keep > 0 && lo > 0) {
        if (keep == 1) {
            l->data[0] = l->data[lo];
        } else if (keep <= 4) {
            for (int64_t k = 0; k < keep; ++k) l->data[k] = l->data[lo + k];
        } else {
            memmove(l->data, l->data + lo, (size_t)keep * sizeof(int64_t));
        }
    }
    l->len = keep;
    if (l->heap_bits) {
        free(l->heap_bits);
        l->heap_bits = NULL;
        l->bits_cap = 0;
    }
}

#ifndef PYADAMAS_ALLOC_DEBUG
static __attribute__((noinline)) PyAdamasList* pilot_self_suffix_itup_handoff(
        PyAdamasList* l, int64_t lo, int64_t hi, PyAdamasRc* head, int count, int64_t k) {
    int64_t* d = l->data;
    for (; k < lo; ++k) {
        const int64_t v = d[k];
        if (!v) continue;
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
        uint16_t kind_marked;
        memcpy(&kind_marked, (const char*)h + offsetof(PyAdamasRc, kind), sizeof kind_marked);
        if (h->rc != 1 ||
            kind_marked != (uint16_t)(PYADAMAS_RC_LIST |
                                      ((PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_ITUPLE) << 8))) {
            pa_tuple_itup_pool = head;
            pa_tuple_itup_pool_count = count;
            pa_rc_dec_slow((void*)(uintptr_t)v);
            continue;
        }
        h->rc = 0;
        h->next = head;
        head = h;
        ++count;
    }
    pa_tuple_itup_pool = head;
    pa_tuple_itup_pool_count = count;
    int64_t keep = hi - lo;
    if (keep > 0 && lo > 0) {
        if (keep == 1) {
            d[0] = d[lo];
        } else if (keep <= 4) {
            for (int64_t j = 0; j < keep; ++j) d[j] = d[lo + j];
        } else {
            memmove(d, d + lo, (size_t)keep * sizeof(int64_t));
        }
    }
    l->len = keep;
    return l;
}
#endif

static __attribute__((noinline)) PyAdamasList* pilot_self_suffix_general(
        PyAdamasList* l, int64_t lo, int64_t hi) {
    if (!l) return l;
    int64_t n = l->len;
    if (__builtin_expect(l->elem_kind == 1 && (uint64_t)lo <= (uint64_t)hi &&
                             (uint64_t)hi <= (uint64_t)n && pa_rc_fast_mode_ok(),
                         1)) {
        if (lo > 0) pa_rc_dec_heap_slice_fast(l->data, lo);
        if (hi < n) pa_rc_dec_heap_slice_fast(l->data + hi, n - hi);
        pilot_list_suffix_finish(l, lo, hi, n);
        return l;
    }
    int kind = l->elem_kind == 3 ? 2 : list_own_kind(l->elem_kind);
    if (__builtin_expect((uint64_t)lo > (uint64_t)hi || (uint64_t)hi > (uint64_t)n, 0)) {
        pilot_list_release_range(l, kind, 0, n);
        l->len = 0;
        if (l->heap_bits) {
            free(l->heap_bits);
            l->heap_bits = NULL;
            l->bits_cap = 0;
        }
        return l;
    }
    if (kind == 1) {
        pa_rc_dec_heap_batch_ranges(l->data, 0, lo, hi, n);
    } else {
        pilot_list_release_range(l, kind, 0, lo);
        pilot_list_release_range(l, kind, hi, n);
    }
    pilot_list_suffix_finish(l, lo, hi, n);
    return l;
}

PyAdamasList* pa_list_self_suffix(PyAdamasList* l, int64_t lo, int64_t hi) {
#ifndef PYADAMAS_ALLOC_DEBUG
    if (__builtin_expect(l != NULL, 1) &&
        kernel_rt_list_suffix_fast_ok(l ? l->elem_kind : -1, hi, l ? l->len : -1, lo,
                                      pa_rc_slow_mode ? 1 : 0, rc_index_off ? 1 : 0)) {
        int64_t* d = l->data;
        const int64_t keep = hi - lo;
        const int cnt_lo = pa_tuple_itup_pool_count + (int)lo;
        if (__builtin_expect(kernel_rt_list_suffix_pool_fits(cnt_lo - (int)lo, lo,
                                                             PA_TUPLE_ITUP_POOL_MAX), 1)) {
            PyAdamasRc* head = pa_tuple_itup_pool;
            int64_t k = 0;
            for (; k < lo; ++k) {
                const int64_t v = d[k];
                if (!v) break;
                PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
                uint16_t kind_marked;
                memcpy(&kind_marked, (const char*)h + offsetof(PyAdamasRc, kind),
                       sizeof kind_marked);
                if (__builtin_expect(h->rc != 1, 0)) break;
                if (__builtin_expect(kind_marked != (uint16_t)(PYADAMAS_RC_LIST |
                                                               ((PYADAMAS_RC_UNTRACKED |
                                                                 PYADAMAS_RC_ITUPLE)
                                                                << 8)),
                                     0))
                    break;
                h->rc = 0;
                h->next = head;
                head = h;
            }
            if (__builtin_expect(k == lo, 1)) {
                pa_tuple_itup_pool = head;
                pa_tuple_itup_pool_count = cnt_lo;
                if (keep == 1) {
                    d[0] = d[lo];
                } else if (keep > 1) {
                    for (int64_t j = 0; j < keep; ++j) d[j] = d[lo + j];
                }
                l->len = keep;
                return l;
            }
            const int count = cnt_lo - (int)(lo - k);
            pa_tuple_itup_pool = head;
            pa_tuple_itup_pool_count = count;
            return pilot_self_suffix_itup_handoff(l, lo, hi, head, count, k);
        }
    }
#endif
    return pilot_self_suffix_general(l, lo, hi);
}
MARK(pa_list_self_suffix);

void pa_list_buf_pool_shutdown(void) {
    original_pa_list_buf_pool_shutdown();
}
MARK(pa_list_buf_pool_shutdown);
