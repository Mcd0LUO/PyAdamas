/* Batch B itertools wrappers backed by iterative index-progression leaf kernels.
   Tuple allocation, GC pinning, and RC ownership remain in C. */
#include "rt_internal.h"
#include <stdlib.h>

extern int64_t kernel_rt_iter_odometer_next(int64_t* idx, const int64_t* lens, int64_t n);
extern int64_t kernel_rt_iter_comb_next(int64_t* idx, int64_t n, int64_t r, int64_t replacement);
extern int64_t kernel_rt_iter_perm_next(int64_t* idx, int64_t n, int64_t r);
extern int64_t kernel_rt_iter_accum_i64(const int64_t* src, int64_t n, int64_t* dst, int64_t cap);
extern int64_t kernel_rt_iter_accum_f64(const double* src, int64_t n, double* dst, int64_t cap);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline void iter_push_tuple_pilot(PyAdamasList* out, const int64_t* vals, int64_t n,
                                         int64_t elem_kind) {
    PyAdamasList* tup = pa_list_new(n, elem_kind);
    for (int64_t i = 0; i < n; ++i) {
        pa_own_inc(elem_kind, vals[i]);
        pa_list_append(tup, vals[i], elem_kind);
    }
    pa_list_append(out, (int64_t)tup, 1);
}

static inline PyAdamasList* iter_seq_at_pilot(PyAdamasList* seqs, int64_t i) {
    return (PyAdamasList*)seqs->data[i];
}

PyAdamasList* pa_itertools_product(PyAdamasList* seqs, int64_t elem_kind, int64_t repeat) {
    const int64_t orig_n = seqs->len;
    if (repeat < 0) repeat = 0;
    if (orig_n != 0 && repeat > INT64_MAX / orig_n) repeat = 1;
    int64_t n = orig_n * repeat;
    int64_t total = 1;
    int has_empty = 0;
    for (int64_t i = 0; i < n; ++i) {
        int64_t len = iter_seq_at_pilot(seqs, i % orig_n)->len;
        if (len == 0) {
            has_empty = 1;
            total = 0;
            break;
        }
        if (total > INT64_MAX / len) {
            total = 0;
            break;
        }
        total *= len;
    }
    PyAdamasList* out = pa_list_new(total > (1 << 20) ? 0 : total, 1);
    PA_PIN_SCOPE(out);
    if (n == 0) {
        int64_t none = 0;
        iter_push_tuple_pilot(out, &none, 0, elem_kind);
        PA_PIN_RELEASE(out);
        return out;
    }
    if (has_empty) {
        PA_PIN_RELEASE(out);
        return out;
    }
    int64_t* idx = (int64_t*)calloc((size_t)n, sizeof(int64_t));
    int64_t* lens = (int64_t*)malloc((size_t)n * sizeof(int64_t));
    int64_t* vals = (int64_t*)calloc((size_t)n, sizeof(int64_t));
    if (!idx || !lens || !vals) panic_c("out of memory");
    for (int64_t i = 0; i < n; ++i) lens[i] = iter_seq_at_pilot(seqs, i % orig_n)->len;
    do {
        for (int64_t i = 0; i < n; ++i)
            vals[i] = iter_seq_at_pilot(seqs, i % orig_n)->data[idx[i]];
        iter_push_tuple_pilot(out, vals, n, elem_kind);
    } while (kernel_rt_iter_odometer_next(idx, lens, n));
    free(vals);
    free(lens);
    free(idx);
    PA_PIN_RELEASE(out);
    return out;
}
MARK(pa_itertools_product);

PyAdamasList* pa_itertools_permutations(PyAdamasList* pool, int64_t r, int64_t elem_kind) {
    int64_t n = pool->len;
    if (r < 0) r = n;
    PyAdamasList* out = pa_list_new(0, 1);
    if (r > n) return out;
    if (r == 0) {
        int64_t none = 0;
        PA_PIN_SCOPE(out);
        iter_push_tuple_pilot(out, &none, 0, elem_kind);
        PA_PIN_RELEASE(out);
        return out;
    }
    int64_t* idx = (int64_t*)malloc((size_t)n * sizeof(int64_t));
    int64_t* cur = (int64_t*)malloc((size_t)r * sizeof(int64_t));
    if (!idx || !cur) panic_c("out of memory");
    for (int64_t i = 0; i < n; ++i) idx[i] = i;
    pa_gc_pin(out);
    do {
        for (int64_t i = 0; i < r; ++i) cur[i] = pool->data[idx[i]];
        iter_push_tuple_pilot(out, cur, r, elem_kind);
    } while (kernel_rt_iter_perm_next(idx, n, r));
    pa_gc_unpin(out);
    free(cur);
    free(idx);
    return out;
}
MARK(pa_itertools_permutations);

static inline __attribute__((always_inline))
PyAdamasList* iter_comb_pilot(PyAdamasList* pool, int64_t r, int64_t elem_kind,
                              int64_t replacement) {
    if (r < 0) pa_raise_c("ValueError", "r must be non-negative");
    int64_t n = pool->len;
    PyAdamasList* out = pa_list_new(0, 1);
    if (!replacement && r > n) return out;
    if (r == 0) {
        int64_t none = 0;
        PA_PIN_SCOPE(out);
        iter_push_tuple_pilot(out, &none, 0, elem_kind);
        PA_PIN_RELEASE(out);
        return out;
    }
    if (n == 0) return out;
    int64_t* idx = (int64_t*)malloc((size_t)r * sizeof(int64_t));
    int64_t* cur = (int64_t*)malloc((size_t)r * sizeof(int64_t));
    if (!idx || !cur) panic_c("out of memory");
    for (int64_t i = 0; i < r; ++i) idx[i] = replacement ? 0 : i;
    pa_gc_pin(out);
    do {
        for (int64_t i = 0; i < r; ++i) cur[i] = pool->data[idx[i]];
        iter_push_tuple_pilot(out, cur, r, elem_kind);
    } while (kernel_rt_iter_comb_next(idx, n, r, replacement));
    pa_gc_unpin(out);
    free(cur);
    free(idx);
    return out;
}

PyAdamasList* pa_itertools_combinations(PyAdamasList* pool, int64_t r, int64_t elem_kind) {
    return iter_comb_pilot(pool, r, elem_kind, 0);
}
MARK(pa_itertools_combinations);

PyAdamasList* pa_itertools_combinations_wr(PyAdamasList* pool, int64_t r, int64_t elem_kind) {
    return iter_comb_pilot(pool, r, elem_kind, 1);
}
MARK(pa_itertools_combinations_wr);

PyAdamasList* pa_itertools_accumulate(PyAdamasList* xs, int64_t is_float) {
    int64_t n = xs->len;
    PyAdamasList* out = pa_list_new(n, is_float ? 4 : xs->elem_kind);
    if (is_float) {
        if (n > 0) {
            if (kernel_rt_iter_accum_f64((const double*)xs->data, n,
                                         (double*)out->data, n) != n)
                panic_c("invalid accumulate f64");
            out->len = n;
        }
        return out;
    }
    if (n > 0 && out->elem_kind == 0) {
        if (kernel_rt_iter_accum_i64(xs->data, n, out->data, n) != n)
            panic_c("invalid accumulate i64");
        out->len = n;
        return out;
    }
    int64_t acc = 0;
    for (int64_t i = 0; i < n; ++i) {
        acc += xs->data[i];
        pa_own_inc(out->elem_kind, acc);
        pa_list_append(out, acc, 0);
    }
    return out;
}
MARK(pa_itertools_accumulate);
