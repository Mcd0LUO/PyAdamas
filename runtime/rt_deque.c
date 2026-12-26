// collections.deque: ring-buffer double-ended queue.
#include "rt_internal.h"

#define PYADAMAS_DQ_MAGIC 0x4451455500000001LL /* "DQEU" */

/* Sentinel for omitted maxlen (stored as -1 internally; negative inputs raise ValueError,
   0 discards all writes, >0 caps capacity). */
#define PYADAMAS_DQ_UNLIMITED INT64_MIN

struct PyAdamasDeque {
    int64_t magic;
    int64_t* data;
    int64_t cap;       /* power of two */
    int64_t head;      /* index of first element in data */
    int64_t len;
    int64_t elem_kind; /* 0 non-heap, 1 heap, 2 conservative (treated as heap) */
    int64_t maxlen;    /* -1 unlimited, 0 zero-capacity, >0 max length */
};

void dq_destroy(void* p) {
    PyAdamasDeque* d = (PyAdamasDeque*)p;
    if (d->elem_kind != 0 && d->data) {
        for (int64_t i = 0; i < d->len; ++i)
            pa_own_dec(d->elem_kind, d->data[(d->head + i) & (d->cap - 1)]);
    }
    free(d->data);
}

static int64_t dq_at(const PyAdamasDeque* d, int64_t i) {
    return d->data[(d->head + i) & (d->cap - 1)];
}

static void dq_set(PyAdamasDeque* d, int64_t i, int64_t v) {
    d->data[(d->head + i) & (d->cap - 1)] = v;
}

static void dq_grow(PyAdamasDeque* d) {
    int64_t ncap = d->cap * 2;
    int64_t* nd = (int64_t*)malloc(sizeof(int64_t) * (size_t)ncap);
    if (!nd) panic_c("out of memory");
    for (int64_t i = 0; i < d->len; ++i) nd[i] = dq_at(d, i);
    free(d->data);
    d->data = nd;
    d->cap = ncap;
    d->head = 0;
}

PyAdamasDeque* pa_deque_new(int64_t maxlen) {
    if (maxlen != PYADAMAS_DQ_UNLIMITED && maxlen < 0)
        pa_raise_c("ValueError", "maxlen must be non-negative");
    PyAdamasDeque* d =
        (PyAdamasDeque*)rc_alloc((int64_t)sizeof(PyAdamasDeque), dq_destroy, NULL, PYADAMAS_RC_OBJ_DEQUE);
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

/* Copy elements and inherit elem_kind (remapping 4 -> 0 is prevented below). */
PyAdamasDeque* pa_deque_from_list(PyAdamasList* items, int64_t maxlen) {
    /* Reject elem_kind 4 (unboxed doubles): deque only supports 0/1/2 ownership kinds,
           and storing raw double bits under kind 0 would corrupt reads or RC on iteration. */
    if (items && items->elem_kind == 4)
        pa_raise_c("TypeError", "collections.deque() does not support float elements yet");
    PyAdamasDeque* d = pa_deque_new(maxlen);
    if (items) d->elem_kind = list_own_kind(items->elem_kind);
    pa_deque_extend(d, items);
    return d;
}

/* Append; evict oldest element when at maxlen. */
void pa_deque_append(PyAdamasDeque* d, int64_t v) {
    /* Zero capacity: caller retained arg, release it immediately. */
    if (d->maxlen == 0) {
        pa_own_dec(d->elem_kind, v);
        return;
    }
    /* GC insertion barrier (matches pa_list_append). */
    pa_gc_insert_barrier(v);
    if (d->maxlen > 0 && d->len == d->maxlen) {
        int64_t old = dq_at(d, 0);
        d->head = (d->head + 1) & (d->cap - 1);
        --d->len;
        pa_own_dec(d->elem_kind, old);
    }
    if (d->len == d->cap) dq_grow(d);
    dq_set(d, d->len, v);
    ++d->len;
}

void pa_deque_appendleft(PyAdamasDeque* d, int64_t v) {
    /* Zero capacity: discard immediately without moving head. */
    if (d->maxlen == 0) {
        pa_own_dec(d->elem_kind, v);
        return;
    }
    /* GC insertion barrier. */
    pa_gc_insert_barrier(v);
    if (d->maxlen > 0 && d->len == d->maxlen) {
        int64_t old = dq_at(d, d->len - 1);
        --d->len;
        pa_own_dec(d->elem_kind, old);
    }
    if (d->len == d->cap) dq_grow(d);
    d->head = (d->head - 1) & (d->cap - 1);
    d->data[d->head] = v;
    ++d->len;
}

/* pop / popleft transfer ownership to the caller. */
int64_t pa_deque_pop(PyAdamasDeque* d) {
    if (d->len == 0) pa_raise_c("IndexError", "pop from an empty deque");
    int64_t v = dq_at(d, d->len - 1);
    --d->len;
    return v;
}

int64_t pa_deque_popleft(PyAdamasDeque* d) {
    if (d->len == 0) pa_raise_c("IndexError", "pop from an empty deque");
    int64_t v = dq_at(d, 0);
    d->head = (d->head + 1) & (d->cap - 1);
    --d->len;
    return v;
}

int64_t pa_deque_len(PyAdamasDeque* d) { return d->len; }

int64_t pa_deque_maxlen(PyAdamasDeque* d) { return d->maxlen < 0 ? -1 : d->maxlen; }

/* Index load returns a borrowed reference. */
int64_t pa_deque_get(PyAdamasDeque* d, int64_t i) {
    if (i < 0) i += d->len;
    if (i < 0 || i >= d->len) pa_raise_c("IndexError", "deque index out of range");
    return dq_at(d, i);
}

void pa_deque_set(PyAdamasDeque* d, int64_t i, int64_t v) {
    if (i < 0) i += d->len;
    if (i < 0 || i >= d->len) pa_raise_c("IndexError", "deque assignment index out of range");
    int64_t old = dq_at(d, i);
    dq_set(d, i, v);
    pa_own_dec(d->elem_kind, old);
}

/* Positive rotates right, negative left; move along the shorter side O(min(n, len-n)).
   When full (len == cap), just shift head in O(1). */
void pa_deque_rotate(PyAdamasDeque* d, int64_t n) {
    if (d->len < 2) return;
    n %= d->len;
    if (n < 0) n += d->len;
    if (n == 0) return;
    if (d->len == d->cap) {
        /* Full ring: shift logical start directly. */
        d->head = (d->head - n) & (d->cap - 1);
        return;
    }
    int64_t left = d->len - n; /* rotate right n == rotate left len-n */
    if (n <= left) {
        /* Move tail n items to head. */
        for (int64_t i = 0; i < n; ++i) {
            int64_t v = dq_at(d, d->len - 1);
            --d->len;
            d->head = (d->head - 1) & (d->cap - 1);
            d->data[d->head] = v;
            ++d->len;
        }
    } else {
        /* Move head len-n items to tail. */
        for (int64_t i = 0; i < left; ++i) {
            int64_t v = dq_at(d, 0);
            d->head = (d->head + 1) & (d->cap - 1);
            --d->len;
            dq_set(d, d->len, v);
            ++d->len;
        }
    }
}

void pa_deque_clear(PyAdamasDeque* d) {
    if (d->elem_kind != 0) {
        for (int64_t i = 0; i < d->len; ++i)
            pa_own_dec(d->elem_kind, dq_at(d, i));
    }
    d->head = 0;
    d->len = 0;
}

void pa_deque_extend(PyAdamasDeque* d, PyAdamasList* items) {
    if (!items) return;
    /* Zero capacity: do not retain elements that will not be stored. */
    if (d->maxlen == 0) return;
    int ik = list_own_kind(items->elem_kind);
    if (ik > d->elem_kind) d->elem_kind = ik;
    for (int64_t i = 0; i < items->len; ++i) {
        int64_t v = items->data[i];
        pa_own_inc(ik, v);
        pa_deque_append(d, v);
    }
}

void pa_deque_extendleft(PyAdamasDeque* d, PyAdamasList* items) {
    if (!items) return;
    /* Zero capacity: do not retain elements that will not be stored. */
    if (d->maxlen == 0) return;
    int ik = list_own_kind(items->elem_kind);
    if (ik > d->elem_kind) d->elem_kind = ik;
    for (int64_t i = 0; i < items->len; ++i) {
        int64_t v = items->data[i];
        pa_own_inc(ik, v);
        pa_deque_appendleft(d, v);
    }
}

PyAdamasList* pa_deque_to_list(PyAdamasDeque* d) {
    PyAdamasList* out = pa_list_new(d->len, d->elem_kind);
    for (int64_t i = 0; i < d->len; ++i) {
        int64_t v = dq_at(d, i);
        pa_own_inc(d->elem_kind, v);
        pa_list_append(out, v, 2);
    }
    return out;
}

int64_t pa_deque_count(PyAdamasDeque* d, int64_t v, int64_t kind) {
    int64_t n = 0;
    for (int64_t i = 0; i < d->len; ++i)
        if (list_value_eq(kind, dq_at(d, i), v)) ++n;
    return n;
}

int64_t pa_deque_index(PyAdamasDeque* d, int64_t v, int64_t kind) {
    for (int64_t i = 0; i < d->len; ++i)
        if (list_value_eq(kind, dq_at(d, i), v)) return i;
    pa_raise_c("ValueError", "value is not in deque");
}

void pa_deque_remove(PyAdamasDeque* d, int64_t v, int64_t kind) {
    for (int64_t i = 0; i < d->len; ++i) {
        if (!list_value_eq(kind, dq_at(d, i), v)) continue;
        int64_t old = dq_at(d, i);
        for (int64_t j = i; j + 1 < d->len; ++j) dq_set(d, j, dq_at(d, j + 1));
        --d->len;
        pa_own_dec(d->elem_kind, old);
        return;
    }
    pa_raise_c("ValueError", "deque.remove(x): x not in deque");
}

void pa_deque_insert(PyAdamasDeque* d, int64_t i, int64_t v) {
    /* maxlen >= 0 includes explicit zero capacity. */
    if (d->maxlen >= 0 && d->len == d->maxlen)
        pa_raise_c("IndexError", "deque already at its maximum size");
    if (i < 0) i += d->len;
    if (i < 0) i = 0;
    if (i > d->len) i = d->len;
    if (d->len == d->cap) dq_grow(d);
    for (int64_t j = d->len; j > i; --j) dq_set(d, j, dq_at(d, j - 1));
    dq_set(d, i, v);
    ++d->len;
}

void pa_deque_reverse(PyAdamasDeque* d) {
    for (int64_t i = 0, j = d->len - 1; i < j; ++i, --j) {
        int64_t a = dq_at(d, i);
        int64_t b = dq_at(d, j);
        dq_set(d, i, b);
        dq_set(d, j, a);
    }
}

PyAdamasDeque* pa_deque_copy(PyAdamasDeque* d) {
    PyAdamasDeque* out = pa_deque_new(d->maxlen < 0 ? PYADAMAS_DQ_UNLIMITED : d->maxlen);
    out->elem_kind = d->elem_kind;
    for (int64_t i = 0; i < d->len; ++i) {
        int64_t v = dq_at(d, i);
        pa_own_inc(d->elem_kind, v);
        pa_deque_append(out, v);
    }
    return out;
}
