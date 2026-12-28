/* Only string cache misses borrow bytes. Other key domains stay with C. */
#include "rt_internal.h"

extern int64_t kernel_rt_fnv(const uint8_t* data, int64_t size);

int64_t pa_hash_value(int64_t kind, int64_t value) {
    if (kind != 1) return dict_hash_value(kind, value);
    PyAdamasStr* s = (PyAdamasStr*)(uintptr_t)value;
    if (s->chash) return s->chash;
    int64_t h = kernel_rt_fnv((const uint8_t*)s->data, s->len);
    /* Match str_hash_miss: immortal literals can be in read-only storage. */
    if (((const PyAdamasRc*)s - 1)->rc != PYADAMAS_RC_IMMORTAL) s->chash = h;
    return h;
}

extern __typeof__(pa_hash_value) pilot_rt_fnv __attribute__((alias("pa_hash_value")));
