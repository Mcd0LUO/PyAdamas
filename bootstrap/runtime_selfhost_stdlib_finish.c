/* Remaining stdlib wrappers closing runtime/rt_stdlib.c (17/17 exports). */
#include "rt_internal.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_stdlib_clamp_nonneg(int64_t n);
extern int64_t kernel_rt_stdlib_max_len(const int64_t* lens, int64_t n);
extern int64_t kernel_rt_stdlib_take_n(int64_t m, int64_t n);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline PyAdamasList* sf_seq_at(PyAdamasList* seqs, int64_t i) {
    return (PyAdamasList*)seqs->data[i];
}

static void sf_push_tuple(PyAdamasList* out, const int64_t* vals, int64_t n,
                          int64_t elem_kind) {
    PyAdamasList* tup = pa_list_new(n, elem_kind);
    for (int64_t i = 0; i < n; ++i) {
        pa_own_inc(elem_kind, vals[i]);
        pa_list_append(tup, vals[i], elem_kind);
    }
    pa_list_append(out, (int64_t)tup, 1);
}

PyAdamasList* pa_iter_chain_from_iterable(PyAdamasList* outer) {
    PyAdamasList* out = pa_list_new(0, 2);
    PA_PIN_SCOPE(out);
    for (int64_t i = 0; i < outer->len; ++i) {
        int64_t v = outer->data[i];
        if (!pa_unknown_is_heap(v))
            pa_raise_c("TypeError", "itertools.chain.from_iterable() got a non-iterable element");
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_LIST) {
            PyAdamasList* src = (PyAdamasList*)(uintptr_t)v;
            if (src->elem_kind == 4) {
                for (int64_t k = 0; k < src->len; ++k) {
                    double d;
                    memcpy(&d, &src->data[k], sizeof d);
                    pa_list_append(out, pa_any_from_f64(d), 2);
                }
                continue;
            }
            for (int64_t k = 0; k < src->len; ++k) {
                int64_t e = src->data[k];
                if (src->elem_kind == 1) pa_rc_inc((void*)(uintptr_t)e);
                else if (src->elem_kind == 2) pa_rc_inc_unknown(e);
                pa_list_append(out, e, 2);
            }
            continue;
        }
        if (h->kind == PYADAMAS_RC_RANGE) {
            PyAdamasRange* r = (PyAdamasRange*)(uintptr_t)v;
            int64_t n = pa_range_len(r), st = pa_range_first(r), step = pa_range_step(r);
            for (int64_t k = 0; k < n; ++k) pa_list_append(out, st + k * step, 2);
            continue;
        }
        pa_raise_c("TypeError", "itertools.chain.from_iterable() got a non-iterable element");
    }
    PA_PIN_RELEASE(out);
    return out;
}
MARK(pa_iter_chain_from_iterable);

PyAdamasList* pa_itertools_chain(PyAdamasList* a, PyAdamasList* b, int64_t elem_kind) {
    PyAdamasList* out = pa_list_new(a->len + b->len, elem_kind);
    pa_list_extend(out, a);
    pa_list_extend(out, b);
    return out;
}
MARK(pa_itertools_chain);

PyAdamasList* pa_itertools_repeat(int64_t v, int64_t n, int64_t elem_kind) {
    n = kernel_rt_stdlib_clamp_nonneg(n);
    PyAdamasList* out = pa_list_new(n, elem_kind);
    for (int64_t i = 0; i < n; ++i) {
        pa_own_inc(elem_kind, v);
        pa_list_append(out, v, elem_kind);
    }
    return out;
}
MARK(pa_itertools_repeat);

static PyAdamasList* sf_zip_longest_impl(PyAdamasList* seqs, int64_t elem_kind, int64_t fill) {
    int64_t n = seqs->len;
    int64_t* lens = (int64_t*)malloc(sizeof(int64_t) * (size_t)(n ? n : 1));
    if (!lens) panic_c("out of memory");
    for (int64_t i = 0; i < n; ++i) lens[i] = sf_seq_at(seqs, i)->len;
    int64_t maxlen = kernel_rt_stdlib_max_len(lens, n);
    free(lens);
    PyAdamasList* out = pa_list_new(maxlen, 1);
    int64_t* vals = (int64_t*)malloc((size_t)(n ? n : 1) * sizeof(int64_t));
    if (!vals) panic_c("out of memory");
    pa_gc_pin(out);
    for (int64_t row = 0; row < maxlen; ++row) {
        for (int64_t i = 0; i < n; ++i) {
            PyAdamasList* s = sf_seq_at(seqs, i);
            vals[i] = row < s->len ? s->data[row] : fill;
        }
        sf_push_tuple(out, vals, n, elem_kind);
    }
    pa_gc_unpin(out);
    free(vals);
    return out;
}

PyAdamasList* pa_itertools_zip_longest(PyAdamasList* seqs, int64_t elem_kind) {
    return sf_zip_longest_impl(seqs, elem_kind, 0);
}
MARK(pa_itertools_zip_longest);

PyAdamasList* pa_itertools_zip_longest_fill(PyAdamasList* seqs, int64_t elem_kind,
                                            int64_t fill) {
    return sf_zip_longest_impl(seqs, elem_kind, fill);
}
MARK(pa_itertools_zip_longest_fill);

PyAdamasDict* pa_collections_counter(PyAdamasList* src, int64_t key_kind, int64_t key_own) {
    int sk = src->elem_kind == 3 ? 2 : (int)src->elem_kind;
    if (sk > key_own) key_own = sk;
    PyAdamasDict* d = pa_dict_new(key_kind, key_own, 0, -1, -1);
    for (int64_t i = 0; i < src->len; ++i) {
        int64_t k = src->data[i];
        int64_t c = pa_dict_get_or(d, k, 0);
        pa_own_inc(key_own, k);
        pa_dict_set(d, k, c + 1);
    }
    return d;
}
MARK(pa_collections_counter);

typedef struct {
    int64_t key;
    int64_t val;
    int64_t idx;
} SfCountPair;

static int sf_cmp_pair(const void* x, const void* y) {
    const SfCountPair* a = (const SfCountPair*)x;
    const SfCountPair* b = (const SfCountPair*)y;
    if (a->val != b->val) return a->val > b->val ? -1 : 1;
    return a->idx < b->idx ? -1 : (a->idx > b->idx ? 1 : 0);
}

PyAdamasList* pa_collections_most_common(PyAdamasDict* d, int64_t n) {
    int64_t m = d->len;
    SfCountPair* arr = (SfCountPair*)malloc(sizeof(SfCountPair) * (size_t)(m ? m : 1));
    if (!arr) panic_c("out of memory");
    for (int64_t i = 0; i < m; ++i) {
        arr[i].key = pa_dict_key_at(d, i);
        arr[i].val = pa_dict_val_at(d, i);
        arr[i].idx = i;
    }
    qsort(arr, (size_t)m, sizeof(SfCountPair), sf_cmp_pair);
    int64_t take = kernel_rt_stdlib_take_n(m, n);
    int tk = (d->key_own == 1 && d->val_own == 1)
                 ? 1
                 : ((d->key_own == 0 && d->val_own == 0) ? 0 : 2);
    PyAdamasList* out = pa_list_new(take, 1);
    pa_gc_pin(out);
    for (int64_t i = 0; i < take; ++i) {
        PyAdamasList* tup = pa_list_new(2, tk);
        int th = tk == 2 ? 2 : tk;
        pa_own_inc(d->key_own, arr[i].key);
        pa_list_append(tup, arr[i].key, th);
        pa_own_inc(d->val_own, arr[i].val);
        pa_list_append(tup, arr[i].val, th);
        pa_list_append(out, (int64_t)tup, 1);
    }
    pa_gc_unpin(out);
    free(arr);
    return out;
}
MARK(pa_collections_most_common);
