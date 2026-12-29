/* Remaining deque wrappers closing runtime/rt_deque.c (21/21 exports). */
#include "rt_internal.h"
#include <limits.h>
#include <stddef.h>
#include <stdlib.h>

#define PYADAMAS_DQ_MAGIC 0x4451455500000001LL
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

extern void dq_destroy(void* p);
extern int64_t kernel_rt_dq_norm_idx(int64_t length, int64_t i);
extern int64_t kernel_rt_dq_ring_slot(int64_t head, int64_t cap, int64_t i);
extern int64_t kernel_rt_dq_count_i64(const int64_t* data, int64_t head, int64_t cap,
                                      int64_t length, int64_t target);
extern int64_t kernel_rt_dq_index_i64(const int64_t* data, int64_t head, int64_t cap,
                                      int64_t length, int64_t target);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

PyAdamasDeque* pa_deque_new(int64_t maxlen) {
    if (maxlen != PYADAMAS_DQ_UNLIMITED && maxlen < 0)
        pa_raise_c("ValueError", "maxlen must be non-negative");
    PyAdamasDeque* d = (PyAdamasDeque*)rc_alloc((int64_t)sizeof(PyAdamasDeque),
                                                dq_destroy, NULL, PYADAMAS_RC_OBJ_DEQUE);
    d->magic = PYADAMAS_DQ_MAGIC;
    d->cap = 8;
    d->data = (int64_t*)malloc(sizeof(int64_t) * (size_t)d->cap);
    if (!d->data) panic_c("out of memory");
    d->head = 0;
    d->len = 0;
    d->elem_kind = 0;
    d->maxlen = maxlen == PYADAMAS_DQ_UNLIMITED ? -1 : maxlen;
    return d;
}
MARK(pa_deque_new);

PyAdamasDeque* pa_deque_from_list(PyAdamasList* items, int64_t maxlen) {
    if (items && items->elem_kind == 4)
        pa_raise_c("TypeError", "collections.deque() does not support float elements yet");
    PyAdamasDeque* d = pa_deque_new(maxlen);
    if (items) d->elem_kind = list_own_kind(items->elem_kind);
    pa_deque_extend(d, items);
    return d;
}
MARK(pa_deque_from_list);

int64_t pa_deque_pop(PyAdamasDeque* d) {
    if (d->len == 0) pa_raise_c("IndexError", "pop from an empty deque");
    int64_t slot = kernel_rt_dq_ring_slot(d->head, d->cap, d->len - 1);
    int64_t v = d->data[slot];
    --d->len;
    return v;
}
MARK(pa_deque_pop);

int64_t pa_deque_popleft(PyAdamasDeque* d) {
    if (d->len == 0) pa_raise_c("IndexError", "pop from an empty deque");
    int64_t v = d->data[d->head & (d->cap - 1)];
    d->head = kernel_rt_dq_ring_slot(d->head, d->cap, 1);
    --d->len;
    return v;
}
MARK(pa_deque_popleft);

int64_t pa_deque_len(PyAdamasDeque* d) { return d->len; }
MARK(pa_deque_len);

int64_t pa_deque_maxlen(PyAdamasDeque* d) { return d->maxlen < 0 ? -1 : d->maxlen; }
MARK(pa_deque_maxlen);

int64_t pa_deque_get(PyAdamasDeque* d, int64_t i) {
    int64_t idx = kernel_rt_dq_norm_idx(d->len, i);
    if (idx < 0) pa_raise_c("IndexError", "deque index out of range");
    return d->data[kernel_rt_dq_ring_slot(d->head, d->cap, idx)];
}
MARK(pa_deque_get);

void pa_deque_set(PyAdamasDeque* d, int64_t i, int64_t v) {
    int64_t idx = kernel_rt_dq_norm_idx(d->len, i);
    if (idx < 0) pa_raise_c("IndexError", "deque assignment index out of range");
    int64_t slot = kernel_rt_dq_ring_slot(d->head, d->cap, idx);
    int64_t old = d->data[slot];
    d->data[slot] = v;
    pa_own_dec(d->elem_kind, old);
}
MARK(pa_deque_set);

void pa_deque_clear(PyAdamasDeque* d) {
    if (d->elem_kind != 0) {
        for (int64_t i = 0; i < d->len; ++i)
            pa_own_dec(d->elem_kind, d->data[(d->head + i) & (d->cap - 1)]);
    }
    d->head = 0;
    d->len = 0;
}
MARK(pa_deque_clear);

void pa_deque_extend(PyAdamasDeque* d, PyAdamasList* items) {
    if (!items || d->maxlen == 0) return;
    int ik = list_own_kind(items->elem_kind);
    if (ik > d->elem_kind) d->elem_kind = ik;
    for (int64_t i = 0; i < items->len; ++i) {
        int64_t v = items->data[i];
        pa_own_inc(ik, v);
        pa_deque_append(d, v);
    }
}
MARK(pa_deque_extend);

void pa_deque_extendleft(PyAdamasDeque* d, PyAdamasList* items) {
    if (!items || d->maxlen == 0) return;
    int ik = list_own_kind(items->elem_kind);
    if (ik > d->elem_kind) d->elem_kind = ik;
    for (int64_t i = 0; i < items->len; ++i) {
        int64_t v = items->data[i];
        pa_own_inc(ik, v);
        pa_deque_appendleft(d, v);
    }
}
MARK(pa_deque_extendleft);

int64_t pa_deque_count(PyAdamasDeque* d, int64_t v, int64_t kind) {
    if (kind == 0)
        return kernel_rt_dq_count_i64(d->data, d->head, d->cap, d->len, v);
    int64_t n = 0;
    for (int64_t i = 0; i < d->len; ++i)
        if (list_value_eq(kind, d->data[(d->head + i) & (d->cap - 1)], v)) ++n;
    return n;
}
MARK(pa_deque_count);

int64_t pa_deque_index(PyAdamasDeque* d, int64_t v, int64_t kind) {
    if (kind == 0) {
        int64_t idx = kernel_rt_dq_index_i64(d->data, d->head, d->cap, d->len, v);
        if (idx >= 0) return idx;
        pa_raise_c("ValueError", "value is not in deque");
    }
    for (int64_t i = 0; i < d->len; ++i)
        if (list_value_eq(kind, d->data[(d->head + i) & (d->cap - 1)], v)) return i;
    pa_raise_c("ValueError", "value is not in deque");
}
MARK(pa_deque_index);
