/* Remaining string-vector arena wrappers closing runtime/rt_list_text.c (9/9 exports). */
#include "rt_str_common.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_strvec_should_compact(int64_t used, int64_t live, int64_t length);
extern int64_t kernel_rt_strvec_append_fallback(int64_t enabled, int64_t elem_kind,
                                                int64_t length, int64_t has_bits);
extern int64_t kernel_rt_strvec_put_plan(int64_t old_word, int64_t bytes);
extern int64_t kernel_rt_strvec_push_span_ok(int64_t enabled, int64_t length, int64_t n);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static PaTextArena* pilot_strvec_space(PyAdamasList* l, size_t need) {
    PaTextArena* a = (PaTextArena*)l->heap_bits;
    if (!a && (!pa_strvec_enabled || l->elem_kind != 1 || l->len < 64)) return NULL;
    if (a && a->used + need <= a->capacity) return a;
    PaTextArena* b;
    if (a && kernel_rt_strvec_should_compact((int64_t)a->used, (int64_t)a->live,
                                             l->len)) {
        b = pa_text_reserve(NULL, a->live + need);
        if (!b) return NULL;
        for (int64_t j = 0; j < l->len; ++j) {
            int64_t v = l->data[j];
            if (v >= 0) continue;
            PyAdamasStr tmp;
            pa_text_read(a, v, &tmp);
            l->data[j] = pa_text_push(b, tmp.data, tmp.len, tmp.pub);
        }
        pa_text_release(a);
    } else {
        b = pa_text_reserve(a, need);
        if (!b) return NULL;
    }
    l->heap_bits = (uint64_t*)b;
    l->elem_kind = PA_STRVEC_KIND;
    return b;
}

static inline int pilot_strvec_put(PyAdamasList* l, int64_t i, PyAdamasStr* s) {
    if (!pa_strvec_enabled || !pa_text_can_take(s)) return 0;
    size_t bytes = (size_t)s->len + 1;
    int64_t old = l->data[i];
    if (kernel_rt_strvec_put_plan(old, (int64_t)bytes)) {
        l->data[i] = pa_text_store((PaTextArena*)l->heap_bits, (uint32_t)old,
                                   s->data, s->len, s->pub);
    } else {
        PaTextArena* a = pilot_strvec_space(l, bytes);
        if (!a) return 0;
        old = l->data[i];
        l->data[i] = pa_text_push(a, s->data, s->len, s->pub);
        if (old < 0) a->live -= pa_text_size(old);
    }
    if (old >= 0) pa_rc_dec((void*)(uintptr_t)old);
    pa_rc_dec(s);
    return 1;
}

void pa_strvec_set(PyAdamasList* l, int64_t i, int64_t value) {
    if (i < 0) i += l->len;
    if ((uint64_t)i >= (uint64_t)l->len)
        pa_raise_c("IndexError", "list assignment index out of range");
    if (l->elem_kind == 1 && value && pa_strvec_enabled && !pa_rc_atomic_enabled &&
        ((PyAdamasRc*)(uintptr_t)value - 1)->rc > 2) {
        int64_t prev = l->data[i];
        pa_gc_insert_barrier(value);
        l->data[i] = value;
        pa_rc_dec((void*)(uintptr_t)prev);
        return;
    }
    if (l->elem_kind != PA_STRVEC_KIND &&
        (l->elem_kind != 1 || l->heap_bits || !pa_strvec_enabled)) {
        pa_list_set(l, i, value, 1);
        return;
    }
    if (pilot_strvec_put(l, i, (PyAdamasStr*)(uintptr_t)value)) return;
    pa_gc_insert_barrier(value);
    int64_t old = l->data[i];
    l->data[i] = value;
    if (old < 0) {
        PaTextArena* a = (PaTextArena*)l->heap_bits;
        a->live -= pa_text_size(old);
        if (!a->live) {
            pa_text_release(a);
            l->heap_bits = NULL;
            l->elem_kind = 1;
        }
    } else {
        pa_rc_dec((void*)(uintptr_t)old);
    }
}
MARK(pa_strvec_set);

void pa_strvec_append(PyAdamasList* l, int64_t value, int64_t kind) {
    if (kernel_rt_strvec_append_fallback(pa_strvec_enabled ? 1 : 0, l->elem_kind,
                                         l->len, l->heap_bits ? 1 : 0)) {
        pa_list_append(l, value, kind);
        return;
    }
    if (l->len == l->cap) list_buf_grow(l, l->cap * 2);
    int64_t i = l->len++;
    l->data[i] = 0;
    pa_strvec_set(l, i, value);
}
MARK(pa_strvec_append);

PyAdamasStr* pa_strvec_get(PyAdamasList* l, int64_t i) {
    if (i < 0) i += l->len;
    if ((uint64_t)i >= (uint64_t)l->len)
        pa_raise_c("IndexError", "list index out of range");
    int64_t word = l->data[i];
    if (word >= 0 || l->elem_kind != PA_STRVEC_KIND)
        return (PyAdamasStr*)(uintptr_t)word;
    PaTextArena* a = (PaTextArena*)l->heap_bits;
    return pa_text_read(a, word, &a->borrowed);
}
MARK(pa_strvec_get);

PyAdamasStr* pa_strvec_snapshot(PyAdamasList* l, int64_t i) {
    PyAdamasStr* s = pa_strvec_get(l, i);
    if (l->elem_kind == PA_STRVEC_KIND && s == &((PaTextArena*)l->heap_bits)->borrowed) {
        s = str_new(s->data, s->len);
        pa_rc_temp(s);
    }
    return s;
}
MARK(pa_strvec_snapshot);

void pa_strvec_push_span(PyAdamasList* l, const char* bytes, int64_t n) {
    if (kernel_rt_strvec_push_span_ok(pa_strvec_enabled ? 1 : 0, l->len, n)) {
        int64_t pub = str_count_cp(bytes, n);
        if (pa_text_fits(n, pub)) {
            PaTextArena* a = pilot_strvec_space(l, (size_t)n + 1);
            if (a) {
                if (l->len == l->cap) list_buf_grow(l, l->cap * 2);
                l->data[l->len++] = pa_text_push(a, bytes, n, pub);
                return;
            }
        }
    }
    pa_strvec_append(l, (int64_t)(uintptr_t)str_new(bytes, n), 1);
}
MARK(pa_strvec_push_span);
