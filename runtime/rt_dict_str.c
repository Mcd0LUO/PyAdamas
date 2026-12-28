// String-key fast paths and insert-only dense maps.
#include "rt_dict_layout.h"

/* Fast paths for dict[str, scalar] / set[str] (key_kind==1, no dunder slots).
   Equal-length comparison uses overlapping 4B/2B reads for len<=8 so it never
   reads past len bytes on SSO or literal strings. */
static inline __attribute__((always_inline))
int strdict_eq_len(PyAdamasStr* a, PyAdamasStr* b) {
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
    return pa_str_eq(a, b) != 0;
}


/* Checks pointer identity before content; skips entry->hash because the 8-bit
   index tag plus content check are authoritative. */
static inline __attribute__((always_inline))
int64_t strdict_probe(PyAdamasDict* d, PyAdamasStr* key) {
    int64_t h = key->chash;
    if (__builtin_expect(h == 0, 0)) h = str_hash_miss(key);
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)h & (uint64_t)mask);
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return -1;
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, h)) {
            int64_t e = dict_idx_entry(slot);
            PyAdamasStr* o = (PyAdamasStr*)(uintptr_t)d->entries[e].key;
            if (__builtin_expect(o == key, 1)) return e;
            if (o->len == key->len && strdict_eq_len(o, key)) return e;
        }
        i = (i + 1) & mask;
    }
}

#define STRDICT_FAST_KEY_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRKEY) != 0, 1))
/* pa_dict_bump_str hits only update a scalar (val_own==0), so no write barrier
   guard is needed; pa_dict_set_str still guards incremental marking. */
#define STRDICT_SET_FAST_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRMAP) != 0 && pa_gc_incr_mark_fast == 0, 1))
#define STRDICT_BUMP_FAST_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRMAP) != 0, 1))

/* Guard-first layout + no_stack_protector allows shrink-wrapping fallback tail calls. */

int64_t pa_dict_get_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_get(d, key);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (e >= 0) return d->entries[e].val;
    return pa_dict_get(d, key);
}

int64_t pa_dict_contains_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_contains(d, key);
    return strdict_probe(d, (PyAdamasStr*)(uintptr_t)key) >= 0 ? 1 : 0;
}

int64_t pa_dict_try_get_str(PyAdamasDict* d, int64_t key, int64_t* out) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_try_get(d, key, out);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (e < 0) return 0;
    *out = d->entries[e].val;
    return 1;
}

int64_t pa_dict_get_or_str(PyAdamasDict* d, int64_t key, int64_t def) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_get_or(d, key, def);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    return e >= 0 ? d->entries[e].val : def;
}

int64_t pa_dict_get_opt_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_get_opt(d, key);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    return e >= 0 ? d->entries[e].val : 0;
}

static __attribute__((noinline)) void strdict_set_miss(PyAdamasDict* d, int64_t key,
                                                       int64_t val) {
    pa_dict_set(d, key, val);
}

__attribute__((no_stack_protector)) void pa_dict_set_str(PyAdamasDict* d, int64_t key,
                                                         int64_t val) {
    if (__builtin_expect(!STRDICT_SET_FAST_DOMAIN(d), 0)) {
        pa_dict_set(d, key, val);
        return;
    }
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (__builtin_expect(e >= 0, 1)) {
        pa_own_dec(d->key_own, key);
        d->entries[e].val = val;
        return;
    }
    strdict_set_miss(d, key, val);
}

__attribute__((noinline))
static void strdict_bump_miss(PyAdamasDict* d, int64_t key, int64_t def, int64_t delta) {
    pa_dict_bump(d, key, def, delta);
}

/* Fused entry for d[k] = d.get(k, def) + delta on str-keyed scalar dicts.
   The hit path probes, adds, and writes in place (no RC when val_own==0 and
   no write barrier needed); misses fall back to pa_dict_bump. */
__attribute__((no_stack_protector)) void pa_dict_bump_str(PyAdamasDict* d, int64_t key,
                                                          int64_t def, int64_t delta) {
    if (__builtin_expect(!STRDICT_BUMP_FAST_DOMAIN(d), 0)) {
        strdict_bump_miss(d, key, def, delta);
        return;
    }
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (__builtin_expect(e >= 0, 1)) {
        d->entries[e].val += delta;
        return;
    }
    strdict_bump_miss(d, key, def, delta);
}

/* An insert/update-only dict[str,int] cannot expose keys or their order.
   Promote only a dense leaf. Reuse the order allocation slot for the key
   arena. Common lookup and iteration never receive such a dictionary. */
static inline int map_promote(PyAdamasDict* d) {
    if (d->packed_keys) return 1;
    if (!pa_strvec_enabled || d->len < 64 || d->nent != d->len || d->itomb ||
        d->key_kind != 1 || d->key_own != 1 || d->val_own != 0 || d->default_factory ||
        d->hash_slot != -1 || d->eq_slot != -1 || pa_rc_atomic_enabled ||
        !(((PyAdamasRc*)d - 1)->marked & PYADAMAS_RC_LEAF)) return 0;
    DenseEntry* rows = malloc((size_t)d->cap * sizeof(*rows));
    if (!rows) return 0;
    for (int32_t j=0; j<d->nent; ++j) {
        PyAdamasDictEntry* e = d->entries+j;
        rows[j] = (DenseEntry){e->hash, e->key, e->val};
    }
    free(d->entries);
    d->entries = (PyAdamasDictEntry*)rows;
    free(d->order);
    d->order = NULL;
    d->packed_keys = 1;
    d->ord_len = -1;
    return 1;
}

/* Return the matching entry or the complement of the first vacant slot.
   No tombstones: deletion, iteration and escape disqualify the whole plan. */
static inline int map_equal(PyAdamasDict* d, int64_t i, PyAdamasStr* key, int64_t h) {
    DenseEntry* entry = map_rows(d)+i;
    if (entry->hash != h) return 0;
    PyAdamasStr tmp;
    PyAdamasStr* s = pa_text_read((PaTextArena*)d->order, entry->key, &tmp);
    return s == key || (s->len == key->len && strdict_eq_len(s,key));
}

static inline int64_t map_probe(PyAdamasDict* d, PyAdamasStr* key, int64_t h) {
    /* Cache the ordinal, not an address. Inserts never move ordinals.
       Compare content even on a cache hit: recycled pointers and collisions
       cannot be distinguished by address or hash alone. */
    int32_t previous = d->ord_len;
    if (previous >= 0 && map_equal(d, previous, key, h)) return previous;
    int64_t mask = d->icap-1;
    int64_t i = h & mask;
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return ~i;
        if (dict_idx_tag_eq(slot, h)) {
            int64_t e = dict_idx_entry(slot);
            if (e != previous && map_equal(d, e, key, h)) {
                if (pa_probe_reuse_on) d->ord_len = (int32_t)e;
                return e;
            }
        }
        i = (i+1) & mask;
    }
}

static __attribute__((noinline,cold)) int64_t map_expand(PyAdamasDict* d, int64_t h) {
    int32_t* slots = calloc((size_t)d->icap*2, sizeof(*slots));
    if (!slots) panic_c("out of memory");
    free(d->index);
    d->index = slots;
    d->icap *= 2;
    for (int32_t j=0; j<d->nent; ++j) {
        int64_t hash = map_rows(d)[j].hash;
        slots[dict_place_slot(d,hash)] = dict_idx_make(hash,j);
    }
    return dict_place_slot(d,h);
}

static void map_insert(PyAdamasDict* d, PyAdamasStr* key, int64_t val, int64_t h, int64_t slot) {
    if ((d->len+1)*3 >= d->icap*2) slot = map_expand(d,h);
    if (d->nent == d->cap) {
        int64_t n = (int64_t)d->cap*2;
        if (n > DICT_IDX_MASK-1) panic_c("dict too large");
        DenseEntry* next = realloc(d->entries, sizeof(*next)*(size_t)n);
        if (!next) panic_c("out of memory");
        d->entries = (PyAdamasDictEntry*)next;
        d->cap = (int32_t)n;
    }
    int64_t word = (int64_t)(uintptr_t)key;
    if (pa_text_can_take(key)) {
        PaTextArena* a = pa_text_reserve((PaTextArena*)d->order, (size_t)key->len+1);
        if (a) {
            d->order = (int32_t*)a;
            word = pa_text_push(a,key->data,key->len,key->pub);
            pa_rc_dec(key);
        }
    }
    int32_t j = d->nent++;
    map_rows(d)[j] = (DenseEntry){h,word,val};
    if (pa_probe_reuse_on) d->ord_len = j;
    d->len++;
    d->version++;
    d->index[slot] = dict_idx_make(h,j);
}

void pa_strmap_set(PyAdamasDict* d, int64_t k, int64_t v) {
    if (!map_promote(d)) { pa_dict_set_str(d,k,v); return; }
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    int64_t h = dict_str_hash(key);
    int64_t i = map_probe(d,key,h);
    if (i < 0) map_insert(d,key,v,h,~i);
    else { map_rows(d)[i].val = v; pa_rc_dec(key); }
}

void pa_strmap_bump(PyAdamasDict* d, int64_t k, int64_t fallback, int64_t delta) {
    if (!map_promote(d)) { pa_dict_bump_str(d,k,fallback,delta); return; }
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    int64_t h = dict_str_hash(key);
    int64_t i = map_probe(d,key,h);
    if (i < 0) {
        pa_rc_inc(key);
        map_insert(d,key,(int64_t)((uint64_t)fallback+(uint64_t)delta),h,~i);
    } else map_rows(d)[i].val = (int64_t)((uint64_t)map_rows(d)[i].val+(uint64_t)delta);
}

static inline int64_t map_find(PyAdamasDict* d, int64_t k) {
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    return map_probe(d,key,dict_str_hash(key));
}

int64_t pa_strmap_get(PyAdamasDict* d, int64_t k) {
    if (!d->packed_keys) return pa_dict_get_str(d,k);
    int64_t i = map_find(d,k);
    if (i < 0) pa_raise_c("KeyError", "key not found");
    return map_rows(d)[i].val;
}

int64_t pa_strmap_get_or(PyAdamasDict* d, int64_t k, int64_t fallback) {
    if (!d->packed_keys) return pa_dict_get_or_str(d,k,fallback);
    int64_t i = map_find(d,k);
    return i < 0 ? fallback : map_rows(d)[i].val;
}

int64_t pa_strmap_contains(PyAdamasDict* d, int64_t k) {
    return d->packed_keys ? map_find(d,k) >= 0 : pa_dict_contains_str(d,k);
}
