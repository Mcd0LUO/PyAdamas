/* Range accessors, bytes conversion, and slice helpers from runtime/rt_slice.c. */
#include "rt_internal.h"
#include <limits.h>
#include <stdint.h>

extern int64_t kernel_rt_range_minmax(int64_t start, int64_t step, int64_t n, int64_t want_max);
extern int64_t kernel_rt_range_fill_words(int64_t start, int64_t step, int64_t n,
                                          int64_t* out, int64_t cap);
extern int64_t kernel_rt_bytes_unpack(const uint8_t* src, int64_t n, int64_t* out, int64_t cap);
extern int64_t kernel_rt_bytes_pack(const int64_t* src, int64_t n, uint8_t* out, int64_t cap);
extern int64_t kernel_rt_range_eq_seq(int64_t a_start, int64_t a_step, int64_t a_len,
                                      int64_t b_start, int64_t b_step, int64_t b_len);
extern int64_t kernel_rt_bytes_zero_fill(uint8_t* out, int64_t cap);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

int64_t pa_slice_bound_opt(int64_t v) {
    if (pa_any_is_none(v)) return INT64_MIN;
    return pa_any_to_i64(v);
}
MARK(pa_slice_bound_opt);

int64_t pa_str_contains(PyAdamasStr* hay, PyAdamasStr* needle) {
    if (needle->len == 0) return 1;
    if (needle->len > hay->len) return 0;
    return pa_find_bytes(hay->data, hay->len, needle->data, needle->len, 0) >= 0;
}
MARK(pa_str_contains);

int64_t pa_range_len(PyAdamasRange* r) { return r->len; }
MARK(pa_range_len);

int64_t pa_range_first(PyAdamasRange* r) { return r->start; }
MARK(pa_range_first);

int64_t pa_range_step(PyAdamasRange* r) { return r->step; }
MARK(pa_range_step);

int64_t pa_range_stop(PyAdamasRange* r) { return r->stop; }
MARK(pa_range_stop);

int64_t pa_range_get(PyAdamasRange* r, int64_t i) {
    if (i < 0) i += r->len;
    if (i < 0 || i >= r->len)
        pa_raise_c("IndexError", "range object index out of range");
    return r->start + i * r->step;
}
MARK(pa_range_get);

int64_t pa_range_eq(PyAdamasRange* a, PyAdamasRange* b) {
    if (a == b) return 1;
    return kernel_rt_range_eq_seq(a->start, a->step, a->len,
                                  b->start, b->step, b->len);
}
MARK(pa_range_eq);

int64_t pa_range_min_i64(PyAdamasRange* r) {
    if (r->len == 0) pa_raise_c("ValueError", "min() iterable argument is empty");
    return kernel_rt_range_minmax(r->start, r->step, r->len, 0);
}
MARK(pa_range_min_i64);

int64_t pa_range_max_i64(PyAdamasRange* r) {
    if (r->len == 0) pa_raise_c("ValueError", "max() iterable argument is empty");
    return kernel_rt_range_minmax(r->start, r->step, r->len, 1);
}
MARK(pa_range_max_i64);

PyAdamasList* pa_range_to_list(PyAdamasRange* r) {
    PyAdamasList* out = pa_list_new(r->len, 0);
    if (r->len > 0) {
        out->len = kernel_rt_range_fill_words(r->start, r->step, r->len, out->data, out->cap);
    }
    return out;
}
MARK(pa_range_to_list);

PyAdamasList* pa_bytes_to_list(PyAdamasStr* s) {
    PyAdamasList* out = pa_list_new(s->len, 0);
    if (s->len > 0) {
        out->len = kernel_rt_bytes_unpack((const uint8_t*)s->data, s->len, out->data, out->cap);
    }
    return out;
}
MARK(pa_bytes_to_list);

PyAdamasStr* pa_bytes_from_list(PyAdamasList* items) {
    int64_t n = items ? items->len : 0;
    PyAdamasStr* s = str_alloc_raw(n);
    if (n > 0) {
        int64_t bad = kernel_rt_bytes_pack(items->data, n, (uint8_t*)s->data, n);
        if (bad >= 0) {
            pa_rc_dec(s);
            pa_raise_c("ValueError", "bytes must be in range(0, 256)");
        }
    }
    return str_seal_n(s, n);
}
MARK(pa_bytes_from_list);

PyAdamasStr* pa_bytes_zeros(int64_t n) {
    if (n < 0) {
        pa_raise_c("ValueError", "negative count");
        return NULL;
    }
    if (n == 0) return str_new_bytes("", 0);
    PyAdamasStr* s = str_alloc_raw(n);
    (void)kernel_rt_bytes_zero_fill((uint8_t*)s->data, n);
    return str_seal_n(s, n);
}
MARK(pa_bytes_zeros);
