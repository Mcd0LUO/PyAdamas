/* Remaining string core wrappers closing runtime/rt_str.c (11/11 exports). */
#include "rt_str_common.h"
#include <stdint.h>
#include <stdlib.h>

extern int64_t kernel_rt_chr_valid(int64_t c);
extern int64_t kernel_rt_text_park_ok(int64_t has_owner, int64_t capacity,
                                       int64_t has_spare, int64_t region_on);
extern int64_t kernel_rt_text_reserve_limit(int64_t used, int64_t extra);
extern int64_t kernel_rt_text_grow_cap(int64_t has_a, int64_t cur_cap, int64_t need);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static __thread PaTextArena* pilot_spare_text;

PyAdamasStr* pa_chr(int64_t c) {
    if (!kernel_rt_chr_valid(c))
        pa_raise_c("ValueError", "chr() arg not in range(0x110000)");
    return pa_cp_str((uint32_t)c);
}
MARK(pa_chr);

PyAdamasStr* pa_sys_intern(PyAdamasStr* s) {
    pa_rc_inc(s);
    return s;
}
MARK(pa_sys_intern);

void pa_text_shutdown(void) {
    free(pilot_spare_text);
    pilot_spare_text = NULL;
}
MARK(pa_text_shutdown);

void pa_text_release(PaTextArena* a) {
    if (!a) return;
#if !defined(__SANITIZE_ADDRESS__) && !defined(PYADAMAS_ALLOC_DEBUG)
    if (kernel_rt_text_park_ok(a->owner ? 1 : 0, (int64_t)a->capacity,
                               pilot_spare_text ? 1 : 0, pa_region_on ? 1 : 0)) {
        size_t cap = a->capacity;
        *a = (PaTextArena){.capacity = cap};
        pilot_spare_text = a;
        return;
    }
#endif
    free(a);
}
MARK(pa_text_release);

PaTextArena* pa_text_reserve(PaTextArena* a, size_t extra) {
    int64_t ex = (int64_t)extra;
    if (!a && pilot_spare_text && ex <= (int64_t)pilot_spare_text->capacity) {
        a = pilot_spare_text;
        pilot_spare_text = NULL;
        return a;
    }
    int64_t used = a ? (int64_t)a->used : 0;
    if (!kernel_rt_text_reserve_limit(used, ex)) return NULL;
    if (a && used + ex <= (int64_t)a->capacity) return a;
    int64_t cap = kernel_rt_text_grow_cap(a ? 1 : 0, a ? (int64_t)a->capacity : 0,
                                          used + ex);
    if (cap < 0) return NULL;
    PaTextArena* b = (PaTextArena*)realloc(a, sizeof(*b) + (size_t)cap);
    if (!b) return NULL;
    if (!a) *b = (PaTextArena){0};
    b->capacity = (size_t)cap;
    return b;
}
MARK(pa_text_reserve);
