/* R3: typed word scans borrow list storage; range queries take plain words. */
#include "rt_internal.h"
#include <string.h>

typedef const int64_t* Words;
extern int64_t kernel_rt_contains_i64(Words, int64_t, int64_t);
extern int64_t kernel_rt_contains_f64(Words, int64_t, int64_t);
extern int64_t kernel_rt_list_index(Words, int64_t, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_list_count(Words, int64_t, int64_t);
extern int64_t kernel_rt_reverse_words(Words, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_range_contains(int64_t, int64_t, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_range_sum(int64_t, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_range_any(int64_t, int64_t, int64_t);
extern int64_t kernel_rt_range_all(int64_t, int64_t, int64_t);
#define MARK(fn, name) extern __typeof__(fn) pilot_##name __attribute__((alias(#fn)))

/* Small containers keep the tight C loops; large ones enter the kernels. */
enum { LIST_KERNEL_MIN = 8, RANGE_KERNEL_MIN = 8 };

extern __typeof__(pa_list_index) original_pa_list_index;
extern __typeof__(pa_list_count) original_pa_list_count;
extern __typeof__(pa_list_reversed) original_pa_list_reversed;

int64_t pa_list_contains_i64(PyAdamasList* l, int64_t v) {
    int64_t n = l->len;
    if (n >= LIST_KERNEL_MIN) return kernel_rt_contains_i64(l->data, n, v);
    for (int64_t i = 0; i < n; ++i)
        if (l->data[i] == v) return 1;
    return 0;
}
MARK(pa_list_contains_i64, rt_contains_i64);

int64_t pa_list_contains_f64(PyAdamasList* l, double v) {
    int64_t n = l->len;
    if (n >= LIST_KERNEL_MIN) {
        int64_t bits;
        memcpy(&bits, &v, sizeof bits);
        return kernel_rt_contains_f64(l->data, n, bits);
    }
    for (int64_t i = 0; i < n; ++i) {
        double e;
        memcpy(&e, &l->data[i], sizeof e);
        if (e == v) return 1;
    }
    return 0;
}
MARK(pa_list_contains_f64, rt_contains_f64);

int64_t pa_list_index(PyAdamasList* l, int64_t v, int64_t kind, int64_t start, int64_t stop) {
    if (kind == 0) {
        int64_t n = l->len;
        int64_t at = -1;
        if (n >= LIST_KERNEL_MIN) {
            at = kernel_rt_list_index(l->data, n, v, start, stop);
        } else {
            int64_t b = start, e = stop;
            if (b < 0) b += n;
            if (b < 0) b = 0;
            if (e < 0) e += n;
            if (e > n) e = n;
            for (int64_t i = b; i < e; ++i)
                if (l->data[i] == v) { at = i; break; }
        }
        if (at >= 0) return at;
    }
    return original_pa_list_index(l, v, kind, start, stop);
}
MARK(pa_list_index, rt_list_index);

int64_t pa_list_count(PyAdamasList* l, int64_t v, int64_t kind) {
    if (kind == 0) {
        int64_t n = l->len;
        if (n >= LIST_KERNEL_MIN) return kernel_rt_list_count(l->data, n, v);
        int64_t total = 0;
        for (int64_t i = 0; i < n; ++i)
            if (l->data[i] == v) ++total;
        return total;
    }
    return original_pa_list_count(l, v, kind);
}
MARK(pa_list_count, rt_list_count);

PyAdamasList* pa_list_reversed(PyAdamasList* src) {
    if (src->elem_kind == 0 || src->elem_kind == 4) {
        int64_t n = src->len;
        PyAdamasList* out = pa_list_new(n, src->elem_kind);
        if (n >= LIST_KERNEL_MIN) {
            if (kernel_rt_reverse_words(src->data, n, out->data, out->cap) != n)
                panic_c("invalid reversed list output");
        } else {
            for (int64_t i = 0; i < n; ++i)
                out->data[i] = src->data[n - 1 - i];
        }
        out->len = n;
        return out;
    }
    return original_pa_list_reversed(src);
}
MARK(pa_list_reversed, rt_reverse_words);

int64_t pa_range_contains(PyAdamasRange* r, int64_t v) {
    return kernel_rt_range_contains(r->start, r->stop, r->step, r->len, v);
}
MARK(pa_range_contains, rt_range_contains);

int64_t pa_range_sum_i64(PyAdamasRange* r, int64_t start) {
    if (r->len >= RANGE_KERNEL_MIN)
        return kernel_rt_range_sum(r->start, r->step, r->len, start);
    int64_t s = start;
    for (int64_t i = 0; i < r->len; ++i) s += r->start + i * r->step;
    return s;
}
MARK(pa_range_sum_i64, rt_range_sum);

int64_t pa_range_any(PyAdamasRange* r) {
    if (r->len >= RANGE_KERNEL_MIN)
        return kernel_rt_range_any(r->start, r->step, r->len);
    for (int64_t i = 0; i < r->len; ++i)
        if (r->start + i * r->step) return 1;
    return 0;
}
MARK(pa_range_any, rt_range_any);

int64_t pa_range_all(PyAdamasRange* r) {
    if (r->len >= RANGE_KERNEL_MIN)
        return kernel_rt_range_all(r->start, r->step, r->len);
    for (int64_t i = 0; i < r->len; ++i)
        if (!(r->start + i * r->step)) return 0;
    return 1;
}
MARK(pa_range_all, rt_range_all);
