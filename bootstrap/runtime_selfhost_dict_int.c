/* P1-3a: SplitMix64 hashing and open-addressed lookup fast paths for small raw int keys.
   Misses, boxed ints, defaults, KeyError, and non-int key kinds fall back to original C. */
#include "rt_internal.h"
#include <stddef.h>

_Static_assert(sizeof(PyAdamasDictEntry) == 32 &&
               offsetof(PyAdamasDictEntry, hash) == 0 &&
               offsetof(PyAdamasDictEntry, key) == 8 &&
               offsetof(PyAdamasDictEntry, val) == 16,
               "dict entry layout changed");

extern uint64_t kernel_rt_mix64(uint64_t x);
extern int64_t kernel_rt_dict_lookup_i64(uint32_t* index, const int64_t* entries,
                                         int64_t icap, int64_t key, int64_t hash_val);

extern __typeof__(pa_dict_contains) original_pa_dict_contains;
extern __typeof__(pa_dict_get) original_pa_dict_get;
extern __typeof__(pa_dict_get_or) original_pa_dict_get_or;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static int64_t lookup_small_int_fast(PyAdamasDict* d, int64_t key) {
    if (!d || d->hash_slot >= 0 || d->eq_slot >= 0 || d->key_kind != 0 ||
        d->packed_keys || d->icap <= 0 || (d->icap & (d->icap - 1)) != 0 ||
        (uint64_t)key >= 65536u) {
        return -1;
    }
    int64_t h = (int64_t)kernel_rt_mix64((uint64_t)key);
    return kernel_rt_dict_lookup_i64((uint32_t*)d->index, (const int64_t*)d->entries,
                                     d->icap, key, h);
}

int64_t pa_dict_contains(PyAdamasDict* d, int64_t key) {
    if (lookup_small_int_fast(d, key) >= 0) return 1;
    return original_pa_dict_contains(d, key);
}
MARK(pa_dict_contains);

int64_t pa_dict_get(PyAdamasDict* d, int64_t key) {
    int64_t e = lookup_small_int_fast(d, key);
    if (e >= 0) return d->entries[e].val;
    return original_pa_dict_get(d, key);
}
MARK(pa_dict_get);

int64_t pa_dict_get_or(PyAdamasDict* d, int64_t key, int64_t def) {
    int64_t e = lookup_small_int_fast(d, key);
    if (e >= 0) return d->entries[e].val;
    return original_pa_dict_get_or(d, key, def);
}
MARK(pa_dict_get_or);
