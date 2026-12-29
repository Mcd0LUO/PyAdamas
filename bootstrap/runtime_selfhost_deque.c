/* P3 deque ring-buffer wrappers backed by self-hosted leaf kernels.
   Allocation, GC barriers, RC ownership, and equality checks stay in C. */
#include "rt_internal.h"
#include <stddef.h>
#include <stdlib.h>

#define PYADAMAS_DQ_UNLIMITED INT64_MIN

struct PyAdamasDeque {
    int64_t magic;
    int64_t* data;
    int64_t cap;
    int64_t head;
    int64_t len;
    int64_t elem_kind;
    int64_t maxlen;
};
_Static_assert(sizeof(PyAdamasDeque) == 56 && offsetof(PyAdamasDeque, maxlen) == 48,
               "deque layout changed");

extern int64_t kernel_rt_dq_grow_copy(const int64_t* src, int64_t head, int64_t cap,
                                      int64_t length, int64_t* dst, int64_t out_cap);
extern int64_t kernel_rt_dq_rotate_step(int64_t* data, int64_t cap, int64_t head,
                                        int64_t length, int64_t n);
extern int64_t kernel_rt_dq_reverse(int64_t* data, int64_t cap, int64_t head, int64_t length);
extern int64_t kernel_rt_dq_shift_insert(int64_t* data, int64_t cap, int64_t head,
                                         int64_t length, int64_t pos, int64_t val);
extern int64_t kernel_rt_dq_shift_remove(int64_t* data, int64_t cap, int64_t head,
                                         int64_t length, int64_t pos);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline void dq_grow_pilot(PyAdamasDeque* d) {
    int64_t ncap = d->cap * 2;
    int64_t* nd = (int64_t*)malloc(sizeof(int64_t) * (size_t)ncap);
    if (!nd) panic_c("out of memory");
    if (kernel_rt_dq_grow_copy(d->data, d->head, d->cap, d->len, nd, ncap) != d->len) {
        free(nd);
        panic_c("invalid deque grow copy");
    }
    free(d->data);
    d->data = nd;
    d->cap = ncap;
    d->head = 0;
}

void pa_deque_append(PyAdamasDeque* d, int64_t v) {
    if (d->maxlen == 0) {
        pa_own_dec(d->elem_kind, v);
        return;
    }
    pa_gc_insert_barrier(v);
    if (d->maxlen > 0 && d->len == d->maxlen) {
        int64_t old = d->data[d->head & (d->cap - 1)];
        d->head = (d->head + 1) & (d->cap - 1);
        --d->len;
        pa_own_dec(d->elem_kind, old);
    }
    if (d->len == d->cap) dq_grow_pilot(d);
    d->data[(d->head + d->len) & (d->cap - 1)] = v;
    ++d->len;
}
MARK(pa_deque_append);

void pa_deque_appendleft(PyAdamasDeque* d, int64_t v) {
    if (d->maxlen == 0) {
        pa_own_dec(d->elem_kind, v);
        return;
    }
    pa_gc_insert_barrier(v);
    if (d->maxlen > 0 && d->len == d->maxlen) {
        int64_t old = d->data[(d->head + d->len - 1) & (d->cap - 1)];
        --d->len;
        pa_own_dec(d->elem_kind, old);
    }
    if (d->len == d->cap) dq_grow_pilot(d);
    d->head = (d->head - 1) & (d->cap - 1);
    d->data[d->head] = v;
    ++d->len;
}
MARK(pa_deque_appendleft);

void pa_deque_rotate(PyAdamasDeque* d, int64_t n) {
    if (d->len < 2) return;
    d->head = kernel_rt_dq_rotate_step(d->data, d->cap, d->head, d->len, n);
}
MARK(pa_deque_rotate);

void pa_deque_reverse(PyAdamasDeque* d) {
    if (d->len < 2) return;
    if (kernel_rt_dq_reverse(d->data, d->cap, d->head, d->len) != d->len)
        panic_c("invalid deque reverse");
}
MARK(pa_deque_reverse);

void pa_deque_insert(PyAdamasDeque* d, int64_t i, int64_t v) {
    if (d->maxlen >= 0 && d->len == d->maxlen)
        pa_raise_c("IndexError", "deque already at its maximum size");
    if (i < 0) i += d->len;
    if (i < 0) i = 0;
    if (i > d->len) i = d->len;
    if (d->len == d->cap) dq_grow_pilot(d);
    int64_t next_len = kernel_rt_dq_shift_insert(d->data, d->cap, d->head, d->len, i, v);
    if (next_len != d->len + 1) panic_c("invalid deque insert");
    d->len = next_len;
}
MARK(pa_deque_insert);

void pa_deque_remove(PyAdamasDeque* d, int64_t v, int64_t kind) {
    for (int64_t i = 0; i < d->len; ++i) {
        int64_t cur = d->data[(d->head + i) & (d->cap - 1)];
        if (!list_value_eq(kind, cur, v)) continue;
        int64_t next_len = kernel_rt_dq_shift_remove(d->data, d->cap, d->head, d->len, i);
        if (next_len != d->len - 1) panic_c("invalid deque remove");
        d->len = next_len;
        pa_own_dec(d->elem_kind, cur);
        return;
    }
    pa_raise_c("ValueError", "deque.remove(x): x not in deque");
}
MARK(pa_deque_remove);

PyAdamasList* pa_deque_to_list(PyAdamasDeque* d) {
    PyAdamasList* out = pa_list_new(d->len, d->elem_kind);
    if (d->len > 0) {
        int64_t* tmp = (int64_t*)malloc(sizeof(int64_t) * (size_t)d->len);
        if (!tmp) panic_c("out of memory");
        if (kernel_rt_dq_grow_copy(d->data, d->head, d->cap, d->len, tmp, d->len) != d->len) {
            free(tmp);
            panic_c("invalid deque to_list copy");
        }
        for (int64_t i = 0; i < d->len; ++i) {
            pa_own_inc(d->elem_kind, tmp[i]);
            pa_list_append(out, tmp[i], 2);
        }
        free(tmp);
    }
    return out;
}
MARK(pa_deque_to_list);

PyAdamasDeque* pa_deque_copy(PyAdamasDeque* d) {
    PyAdamasDeque* out = pa_deque_new(d->maxlen < 0 ? PYADAMAS_DQ_UNLIMITED : d->maxlen);
    out->elem_kind = d->elem_kind;
    if (d->len > 0) {
        int64_t* tmp = (int64_t*)malloc(sizeof(int64_t) * (size_t)d->len);
        if (!tmp) panic_c("out of memory");
        if (kernel_rt_dq_grow_copy(d->data, d->head, d->cap, d->len, tmp, d->len) != d->len) {
            free(tmp);
            panic_c("invalid deque copy");
        }
        for (int64_t i = 0; i < d->len; ++i) {
            pa_own_inc(d->elem_kind, tmp[i]);
            pa_deque_append(out, tmp[i]);
        }
        free(tmp);
    }
    return out;
}
MARK(pa_deque_copy);
