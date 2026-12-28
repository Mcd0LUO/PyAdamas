/* Pure leaf-kernel wrappers for string dicts, dense strmaps, float hashing,
   dict order snapshots, and fast int/str set comparisons. */
#include "rt_dict_layout.h"
#include <stddef.h>
#include <string.h>

_Static_assert(sizeof(PyAdamasDictEntry) == 32 &&
               offsetof(PyAdamasDictEntry, hash) == 0 &&
               offsetof(PyAdamasDictEntry, key) == 8 &&
               offsetof(PyAdamasDictEntry, val) == 16 &&
               offsetof(PyAdamasDictEntry, prev) == 24 &&
               offsetof(PyAdamasDictEntry, next) == 28,
               "dict entry layout changed");

extern int64_t kernel_rt_dict_probe_tag(uint32_t* index, int64_t icap,
                                        uint64_t hash_val, int64_t start);
extern int64_t kernel_rt_dict_str_eq(const uint8_t* a, const uint8_t* b, int64_t n);
extern int64_t kernel_rt_hash_f64_core(uint64_t bits);
extern int64_t kernel_rt_dict_order_walk(const int64_t* entries, int64_t head,
                                         int64_t length, int64_t cap,
                                         uint32_t* out, int64_t out_cap);

extern __typeof__(pa_dict_get_str) original_pa_dict_get_str;
extern __typeof__(pa_dict_contains_str) original_pa_dict_contains_str;
extern __typeof__(pa_dict_try_get_str) original_pa_dict_try_get_str;
extern __typeof__(pa_dict_get_or_str) original_pa_dict_get_or_str;
extern __typeof__(pa_dict_get_opt_str) original_pa_dict_get_opt_str;
extern __typeof__(pa_dict_set_str) original_pa_dict_set_str;
extern __typeof__(pa_dict_bump_str) original_pa_dict_bump_str;
extern __typeof__(pa_strmap_get) original_pa_strmap_get;
extern __typeof__(pa_strmap_get_or) original_pa_strmap_get_or;
extern __typeof__(pa_strmap_contains) original_pa_strmap_contains;
extern __typeof__(pa_strmap_set) original_pa_strmap_set;
extern __typeof__(pa_strmap_bump) original_pa_strmap_bump;
extern __typeof__(pa_hash_f64) original_pa_hash_f64;
extern __typeof__(pa_dict_key_at) original_pa_dict_key_at;
extern __typeof__(pa_dict_val_at) original_pa_dict_val_at;
extern __typeof__(pa_set_eq) original_pa_set_eq;
extern __typeof__(pa_set_cmp) original_pa_set_cmp;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

#define STRDICT_FAST_KEY_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRKEY) != 0, 1))
#define STRDICT_SET_FAST_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRMAP) != 0 && pa_gc_incr_mark_fast == 0, 1))
#define STRDICT_BUMP_FAST_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRMAP) != 0, 1))

static inline __attribute__((always_inline))
int strdict_eq_k(PyAdamasStr* a, PyAdamasStr* b) {
    int64_t n = a->len;
    const unsigned char* x = (const unsigned char*)a->data;
    const unsigned char* y = (const unsigned char*)b->data;
    if (n <= 8) {
        if (n >= 4) {
            uint32_t u, v;
            memcpy(&u, x, 4);
            memcpy(&v, y, 4);
            if (u != v) return 0;
            memcpy(&u, x + n - 4, 4);
            memcpy(&v, y + n - 4, 4);
            return u == v;
        }
        if (n == 0) return 1;
        if (n == 1) return x[0] == y[0];
        uint16_t u, v;
        memcpy(&u, x, 2);
        memcpy(&v, y, 2);
        if (u != v) return 0;
        return n == 2 || x[2] == y[2];
    }
    return kernel_rt_dict_str_eq(x, y, n) != 0;
}

static inline __attribute__((always_inline))
int64_t strdict_probe_k(PyAdamasDict* d, PyAdamasStr* key) {
    if (__builtin_expect(d->icap <= 0 || (d->icap & (d->icap - 1)) != 0, 0)) return -1;
    int64_t h = key->chash;
    if (__builtin_expect(h == 0, 0)) h = str_hash_miss(key);
    int64_t mask = d->icap - 1;
    int64_t start = (int64_t)((uint64_t)h & (uint64_t)mask);
    int64_t rem = d->icap;
    while (rem > 0) {
        int64_t pos = kernel_rt_dict_probe_tag((uint32_t*)d->index, d->icap, (uint64_t)h, start);
        if (pos < 0) return -1;
        int32_t slot = d->index[pos];
        int64_t e = dict_idx_entry(slot);
        PyAdamasStr* o = (PyAdamasStr*)(uintptr_t)d->entries[e].key;
        if (__builtin_expect(o == key, 1)) return e;
        if (o->len == key->len && strdict_eq_k(o, key)) return e;
        int64_t used = ((pos - start) & mask) + 1;
        rem -= used;
        start = (pos + 1) & mask;
    }
    return -1;
}

static inline __attribute__((always_inline))
int strmap_eq_k(PyAdamasDict* d, int64_t i, PyAdamasStr* key, int64_t h) {
    DenseEntry* entry = map_rows(d) + i;
    if (entry->hash != h) return 0;
    PyAdamasStr tmp;
    PyAdamasStr* s = pa_text_read((PaTextArena*)d->order, entry->key, &tmp);
    return s == key || (s->len == key->len && strdict_eq_k(s, key));
}

static inline __attribute__((always_inline))
int64_t strmap_probe_k(PyAdamasDict* d, PyAdamasStr* key, int64_t h) {
    int32_t previous = d->ord_len;
    if (previous >= 0 && strmap_eq_k(d, previous, key, h)) return previous;
    if (__builtin_expect(d->icap <= 0 || (d->icap & (d->icap - 1)) != 0, 0)) return -1;
    int64_t mask = d->icap - 1;
    int64_t start = h & mask;
    int64_t rem = d->icap;
    while (rem > 0) {
        int64_t pos = kernel_rt_dict_probe_tag((uint32_t*)d->index, d->icap, (uint64_t)h, start);
        if (pos < 0) return -1;
        int64_t e = dict_idx_entry(d->index[pos]);
        if (e != previous && strmap_eq_k(d, e, key, h)) {
            if (pa_probe_reuse_on) d->ord_len = (int32_t)e;
            return e;
        }
        int64_t used = ((pos - start) & mask) + 1;
        rem -= used;
        start = (pos + 1) & mask;
    }
    return -1;
}

static inline __attribute__((always_inline))
int64_t set_int_probe_k(PyAdamasDict* d, int64_t key, int64_t h) {
    int64_t mask = d->icap - 1;
    int64_t start = (int64_t)((uint64_t)h & (uint64_t)mask);
    int64_t rem = d->icap;
    while (rem > 0) {
        int64_t pos = kernel_rt_dict_probe_tag((uint32_t*)d->index, d->icap, (uint64_t)h, start);
        if (pos < 0) return -1;
        int64_t e = dict_idx_entry(d->index[pos]);
        const PyAdamasDictEntry* ent = &d->entries[e];
        if (ent->hash == h && ent->key == key) return e;
        int64_t used = ((pos - start) & mask) + 1;
        rem -= used;
        start = (pos + 1) & mask;
    }
    return -1;
}

static inline __attribute__((always_inline))
int set_subset_fast(PyAdamasDict* small, PyAdamasDict* big, int* handled) {
    *handled = 0;
    if (small->packed_keys || big->packed_keys ||
        small->hash_slot >= 0 || big->hash_slot >= 0 ||
        small->eq_slot >= 0 || big->eq_slot >= 0 ||
        big->icap <= 0 || (big->icap & (big->icap - 1)) != 0)
        return 0;
    if (small->key_kind == 0 && big->key_kind == 0 &&
        small->key_own == 0 && big->key_own == 0) {
        *handled = 1;
        for (int32_t i = small->head; i >= 0; i = small->entries[i].next) {
            PyAdamasDictEntry ae = small->entries[i];
            if (set_int_probe_k(big, ae.key, ae.hash) < 0) return 0;
        }
        return 1;
    }
    if ((small->flags & DICT_F_STRKEY) && (big->flags & DICT_F_STRKEY)) {
        *handled = 1;
        for (int32_t i = small->head; i >= 0; i = small->entries[i].next) {
            PyAdamasDictEntry ae = small->entries[i];
            if (strdict_probe_k(big, (PyAdamasStr*)(uintptr_t)ae.key) < 0) return 0;
        }
        return 1;
    }
    return 0;
}

int64_t pa_dict_get_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return original_pa_dict_get_str(d, key);
    int64_t e = strdict_probe_k(d, (PyAdamasStr*)(uintptr_t)key);
    if (e >= 0) return d->entries[e].val;
    return original_pa_dict_get_str(d, key);
}
MARK(pa_dict_get_str);

int64_t pa_dict_contains_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0))
        return original_pa_dict_contains_str(d, key);
    return strdict_probe_k(d, (PyAdamasStr*)(uintptr_t)key) >= 0 ? 1 : 0;
}
MARK(pa_dict_contains_str);

int64_t pa_dict_try_get_str(PyAdamasDict* d, int64_t key, int64_t* out) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0))
        return original_pa_dict_try_get_str(d, key, out);
    int64_t e = strdict_probe_k(d, (PyAdamasStr*)(uintptr_t)key);
    if (e < 0) return 0;
    *out = d->entries[e].val;
    return 1;
}
MARK(pa_dict_try_get_str);

int64_t pa_dict_get_or_str(PyAdamasDict* d, int64_t key, int64_t def) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0))
        return original_pa_dict_get_or_str(d, key, def);
    int64_t e = strdict_probe_k(d, (PyAdamasStr*)(uintptr_t)key);
    return e >= 0 ? d->entries[e].val : def;
}
MARK(pa_dict_get_or_str);

int64_t pa_dict_get_opt_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0))
        return original_pa_dict_get_opt_str(d, key);
    int64_t e = strdict_probe_k(d, (PyAdamasStr*)(uintptr_t)key);
    return e >= 0 ? d->entries[e].val : 0;
}
MARK(pa_dict_get_opt_str);

void pa_dict_set_str(PyAdamasDict* d, int64_t key, int64_t val) {
    if (__builtin_expect(!STRDICT_SET_FAST_DOMAIN(d), 0)) {
        original_pa_dict_set_str(d, key, val);
        return;
    }
    int64_t e = strdict_probe_k(d, (PyAdamasStr*)(uintptr_t)key);
    if (__builtin_expect(e >= 0, 1)) {
        pa_own_dec(d->key_own, key);
        d->entries[e].val = val;
        return;
    }
    original_pa_dict_set_str(d, key, val);
}
MARK(pa_dict_set_str);

void pa_dict_bump_str(PyAdamasDict* d, int64_t key, int64_t def, int64_t delta) {
    if (__builtin_expect(!STRDICT_BUMP_FAST_DOMAIN(d), 0)) {
        original_pa_dict_bump_str(d, key, def, delta);
        return;
    }
    int64_t e = strdict_probe_k(d, (PyAdamasStr*)(uintptr_t)key);
    if (__builtin_expect(e >= 0, 1)) {
        d->entries[e].val += delta;
        return;
    }
    original_pa_dict_bump_str(d, key, def, delta);
}
MARK(pa_dict_bump_str);

int64_t pa_strmap_get(PyAdamasDict* d, int64_t k) {
    if (!d->packed_keys) return original_pa_strmap_get(d, k);
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    int64_t e = strmap_probe_k(d, key, dict_str_hash(key));
    if (e < 0) pa_raise_c("KeyError", "key not found");
    return map_rows(d)[e].val;
}
MARK(pa_strmap_get);

int64_t pa_strmap_get_or(PyAdamasDict* d, int64_t k, int64_t fallback) {
    if (!d->packed_keys) return original_pa_strmap_get_or(d, k, fallback);
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    int64_t e = strmap_probe_k(d, key, dict_str_hash(key));
    return e < 0 ? fallback : map_rows(d)[e].val;
}
MARK(pa_strmap_get_or);

int64_t pa_strmap_contains(PyAdamasDict* d, int64_t k) {
    if (!d->packed_keys) return original_pa_strmap_contains(d, k);
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    return strmap_probe_k(d, key, dict_str_hash(key)) >= 0 ? 1 : 0;
}
MARK(pa_strmap_contains);

void pa_strmap_set(PyAdamasDict* d, int64_t k, int64_t v) {
    if (!d->packed_keys) {
        original_pa_strmap_set(d, k, v);
        return;
    }
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    int64_t e = strmap_probe_k(d, key, dict_str_hash(key));
    if (e >= 0) {
        map_rows(d)[e].val = v;
        pa_rc_dec(key);
        return;
    }
    original_pa_strmap_set(d, k, v);
}
MARK(pa_strmap_set);

void pa_strmap_bump(PyAdamasDict* d, int64_t k, int64_t fallback, int64_t delta) {
    if (!d->packed_keys) {
        original_pa_strmap_bump(d, k, fallback, delta);
        return;
    }
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    int64_t e = strmap_probe_k(d, key, dict_str_hash(key));
    if (e >= 0) {
        map_rows(d)[e].val = (int64_t)((uint64_t)map_rows(d)[e].val + (uint64_t)delta);
        return;
    }
    original_pa_strmap_bump(d, k, fallback, delta);
}
MARK(pa_strmap_bump);

int64_t pa_hash_f64(double v) {
    uint64_t bits = 0;
    memcpy(&bits, &v, sizeof bits);
    return kernel_rt_hash_f64_core(bits);
}
MARK(pa_hash_f64);

static inline __attribute__((always_inline))
void dict_ensure_order_k(PyAdamasDict* d) {
    if (d->ord_len == d->len) return;
    int64_t r = kernel_rt_dict_order_walk((const int64_t*)d->entries, d->head,
                                          d->len, d->cap, (uint32_t*)d->order, d->cap);
    if (r == -1) panic_c("dict order overflow");
    if (r != d->len) panic_c("dict order mismatch");
    d->ord_len = d->len;
}

int64_t pa_dict_key_at(PyAdamasDict* d, int64_t i) {
    if (i < 0 || i >= d->len) panic_c("dict iteration index out of range");
    dict_ensure_order_k(d);
    return d->entries[d->order[i]].key;
}
MARK(pa_dict_key_at);

int64_t pa_dict_val_at(PyAdamasDict* d, int64_t i) {
    if (i < 0 || i >= d->len) panic_c("dict iteration index out of range");
    dict_ensure_order_k(d);
    return d->entries[d->order[i]].val;
}
MARK(pa_dict_val_at);

int64_t pa_set_eq(PyAdamasDict* a, PyAdamasDict* b) {
    if (a == b) return 1;
    if (!a || !b || a->len != b->len) return 0;
    int handled = 0;
    int ok = set_subset_fast(a, b, &handled);
    if (handled) return ok;
    return original_pa_set_eq(a, b);
}
MARK(pa_set_eq);

int64_t pa_set_cmp(PyAdamasDict* a, PyAdamasDict* b, int64_t op) {
    const int64_t strict = (op == 1 || op == 3) ? 1 : 0;
    const int64_t want_super = (op == 2 || op == 3) ? 1 : 0;
    PyAdamasDict* small = want_super ? b : a;
    PyAdamasDict* big = want_super ? a : b;
    if (small->len > big->len) return 0;
    if (strict && small->len == big->len) return 0;
    if (small->len == 0) return 1;
    int handled = 0;
    int ok = set_subset_fast(small, big, &handled);
    if (handled) return ok;
    return original_pa_set_cmp(a, b, op);
}
MARK(pa_set_cmp);
