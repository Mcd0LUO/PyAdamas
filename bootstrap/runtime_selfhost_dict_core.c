/* Core dictionary/set operations closing runtime/rt_dict.c (41/41 exports). */
#include "rt_dict_layout.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_dict_big_fits_i64(const uint32_t* limbs, int64_t nd, int64_t* out, int64_t cap);
extern uint64_t kernel_rt_dict_big_hash(const uint32_t* limbs, int64_t nd);
extern int64_t kernel_rt_dict_idx_make(uint64_t hash_val, int64_t e);
extern int64_t kernel_rt_dict_place_slot(const uint32_t* index, int64_t icap, uint64_t hash_val);
extern int64_t kernel_rt_dict_lookup_slot(const uint32_t* index, int64_t icap, uint64_t hash_val, int64_t target_e);
extern int64_t kernel_rt_dict_resize_icap(int64_t length, int64_t itomb, int64_t icap);
extern int64_t kernel_rt_dict_reserve_icap(int64_t n, int64_t icap);
extern int64_t kernel_rt_dict_own_to_list_kind(int64_t own);

extern void dict_destroy(void* p);
extern void dict_gc_release(void* p);
extern int64_t chain_dict_eq(PyAdamasDict* a, PyAdamasDict* b, const uint8_t* chain, int64_t len, int64_t level);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

enum { PILOT_DICT_KEY_RAW_OR_BIG = 9 };

static int64_t pilot_dunder_call1(void* obj, int64_t slot) {
    int64_t* vt = *(int64_t**)obj;
    int64_t fn = vt[slot];
    if (fn <= 0) return 0;
    return ((int64_t(*)(void*))(uintptr_t)fn)(obj);
}

static int64_t pilot_dunder_call2(void* a, int64_t b, int64_t slot) {
    int64_t* vt = *(int64_t**)a;
    int64_t fn = vt[slot];
    if (fn <= 0) return 0;
    return ((int64_t(*)(void*, int64_t))(uintptr_t)fn)(a, b);
}

static inline void pilot_dict_refresh_flags(PyAdamasDict* d) {
    int32_t keep = d->flags & DICT_F_MARKS;
    int32_t f = 0;
    if (d->key_kind == 1 && d->hash_slot < 0 && d->eq_slot < 0) {
        f = DICT_F_STRKEY;
        if (d->key_own == 1 && d->val_own == 0) f |= DICT_F_STRMAP;
    }
    d->flags = f | keep;
}

static inline void pilot_dict_note_heap(PyAdamasDict* d, int64_t key, int64_t val) {
    if (d->saw_heap) return;
    if (d->key_own == 2 && pa_unknown_is_heap(key)) { d->saw_heap = 1; return; }
    if (d->val_own == 2 && pa_unknown_is_heap(val)) d->saw_heap = 1;
}

static int64_t pilot_dict_hash_key(PyAdamasDict* d, int64_t key) {
    if (d->hash_slot >= 0) {
        int64_t h = pilot_dunder_call1((void*)(uintptr_t)key, d->hash_slot);
        return h ? h : 1;
    }
    int64_t k = d->key_kind;
    if (k == 0) {
        int64_t iv = key;
        if ((uint64_t)key >= 65536 && pa_any_int_box_value(key, &iv)) {
            int64_t h = (int64_t)mix64((uint64_t)iv);
            return h ? h : 1;
        }
        int64_t h = (int64_t)mix64((uint64_t)key);
        return h ? h : 1;
    }
    if (k == 3 && (uint64_t)key < 65536 && !pa_any_stats_on) {
        int64_t h = (int64_t)mix64((uint64_t)key);
        return h ? h : 1;
    }
    if (k == 1) {
        PyAdamasStr* s = (PyAdamasStr*)(uintptr_t)key;
        int64_t h = s->chash;
        if (__builtin_expect(h == 0, 0)) h = dict_str_hash(s);
        return h;
    }
    if ((k == 3 || k == PILOT_DICT_KEY_RAW_OR_BIG) && pa_unknown_is_heap(key)) {
        PyAdamasRc* rc = (PyAdamasRc*)(uintptr_t)((uint64_t)key - (uint64_t)PYADAMAS_RC_HDR);
        if (rc->kind == PYADAMAS_RC_BIGINT) {
            const PyAdamasBig* b = (const PyAdamasBig*)(uintptr_t)key;
            int64_t iv = 0;
            double df = 0.0;
            if (kernel_rt_dict_big_fits_i64(b->d, b->nd, &iv, 1)) {
                int64_t h = (int64_t)mix64((uint64_t)iv);
                return h ? h : 1;
            }
            if (pa_big_exact_f64((PyAdamasBig*)b, &df)) return pa_hash_f64(df);
            uint64_t h = kernel_rt_dict_big_hash(b->d, b->nd);
            return (int64_t)(h ? h : 1);
        }
    }
    return dict_hash_value(k, key);
}

static inline int pilot_dict_key_matches(PyAdamasDict* d, int64_t a, int64_t b) {
    if (d->eq_slot >= 0) return pilot_dunder_call2((void*)(uintptr_t)a, b, d->eq_slot) != 0;
    if (d->key_kind == 1 && a == b) return 1;
    return dict_key_eq(d->key_kind, a, b);
}

static int64_t pilot_dict_lookup(PyAdamasDict* d, int64_t key, int64_t hash) {
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)hash & (uint64_t)mask);
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return -1;
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, hash)) {
            int64_t e = dict_idx_entry(slot);
            if (d->entries[e].hash == hash && pilot_dict_key_matches(d, d->entries[e].key, key))
                return e;
        }
        i = (i + 1) & mask;
    }
}

static int64_t pilot_dict_lookup_place(PyAdamasDict* d, int64_t key, int64_t hash, int64_t* place) {
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)hash & (uint64_t)mask);
    int64_t tomb = -1;
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) {
            *place = tomb >= 0 ? tomb : i;
            return -1;
        }
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, hash)) {
            int64_t e = dict_idx_entry(slot);
            if (d->entries[e].hash == hash && pilot_dict_key_matches(d, d->entries[e].key, key))
                return e;
        } else if (slot == DICT_IDX_TOMB && tomb < 0) {
            tomb = i;
        }
        i = (i + 1) & mask;
    }
}

static void pilot_dict_reindex(PyAdamasDict* d, int64_t nicap) {
    if (nicap < 8) nicap = 8;
    if (nicap != d->icap) {
        if (pa_gc_mark_active()) pa_gc_defer_free(d->index);
        else free(d->index);
        d->index = (int32_t*)calloc((size_t)nicap, sizeof(int32_t));
        if (!d->index) panic_c("out of memory");
        d->icap = nicap;
    } else {
        memset(d->index, 0, sizeof(int32_t) * (size_t)d->icap);
    }
    d->itomb = 0;
    for (int32_t e = d->head; e >= 0; e = d->entries[e].next) {
        int64_t h = d->entries[e].hash;
        int64_t s = kernel_rt_dict_place_slot((const uint32_t*)d->index, d->icap, (uint64_t)h);
        if (s < 0) panic_c("dict index corrupted");
        d->index[s] = (int32_t)kernel_rt_dict_idx_make((uint64_t)h, e);
    }
}

static void pilot_dict_reserve(PyAdamasDict* d, int64_t n) {
    if (n <= 0) return;
    if (n > d->cap) {
        int64_t ncap = d->cap > 0 ? d->cap : 8;
        while (ncap < n) ncap *= 2;
        if (ncap > (int64_t)DICT_IDX_MASK - 1) panic_c("dict too large");
        PyAdamasDictEntry* ne = (PyAdamasDictEntry*)realloc(d->entries, sizeof(PyAdamasDictEntry) * (size_t)ncap);
        int32_t* no = (int32_t*)realloc(d->order, sizeof(int32_t) * (size_t)ncap);
        if (!ne || !no) panic_c("out of memory");
        d->entries = ne;
        d->order = no;
        d->cap = ncap;
    }
    int64_t nic = kernel_rt_dict_reserve_icap(n, d->icap);
    if (nic > 0) pilot_dict_reindex(d, nic);
}

static void pilot_dict_erase(PyAdamasDict* d, int64_t e) {
    int32_t prev = d->entries[e].prev;
    int32_t next = d->entries[e].next;
    if (prev >= 0) d->entries[prev].next = next;
    else d->head = next;
    if (next >= 0) d->entries[next].prev = prev;
    else d->tail = prev;
    int64_t s = kernel_rt_dict_lookup_slot((const uint32_t*)d->index, d->icap,
                                           (uint64_t)d->entries[e].hash, e);
    if (s < 0) panic_c("dict index corrupted");
    d->index[s] = DICT_IDX_TOMB;
    ++d->itomb;
    --d->len;
    d->ord_len = -1;
    d->entries[e].hash = 0;
    d->entries[e].key = d->free_head;
    d->free_head = (int32_t)e;
}

static int pilot_dict_take(PyAdamasDict* d, int64_t key, int64_t* val_out) {
    int64_t h = pilot_dict_hash_key(d, key);
    int64_t e = pilot_dict_lookup(d, key, h);
    if (e < 0) return 0;
    *val_out = d->entries[e].val;
    int64_t old_key = d->entries[e].key;
    pilot_dict_erase(d, e);
    pa_own_dec(d->key_own, old_key);
    return 1;
}

void pa_dict_mark_flags(void* v, int64_t bits) {
    if (!v) return;
    PyAdamasDict* d = (PyAdamasDict*)v;
    d->flags |= (int32_t)(bits & DICT_F_MARKS);
}
MARK(pa_dict_mark_flags);

PyAdamasDict* pa_dict_new(int64_t key_kind, int64_t key_own, int64_t val_own,
                          int64_t hash_slot, int64_t eq_slot) {
    if ((key_kind < 0 || key_kind > 3) && key_kind != PILOT_DICT_KEY_RAW_OR_BIG)
        panic_c("invalid dict key kind");
    if (key_own < 0 || key_own > 2 || val_own < 0 || val_own > 2)
        panic_c("invalid dict ownership kind");
    PyAdamasDict* d;
    if (key_kind == 1 && key_own <= 1 && val_own == 0) {
        d = (PyAdamasDict*)rc_alloc_leaf((int64_t)sizeof(PyAdamasDict), dict_destroy,
                                         dict_gc_release, PYADAMAS_RC_DICT);
    } else {
        d = (PyAdamasDict*)rc_alloc((int64_t)sizeof(PyAdamasDict), dict_destroy,
                                    dict_gc_release, PYADAMAS_RC_DICT);
    }
    if (d->entries) {
        d->len = 0; d->ord_len = 0; d->nent = 0; d->itomb = 0;
        d->free_head = -1; d->head = -1; d->tail = -1;
        memset(d->index, 0, sizeof(int32_t) * (size_t)d->icap);
    } else {
        d->len = 0; d->cap = 8; d->icap = 8; d->ord_len = 0; d->nent = 0; d->itomb = 0;
        d->free_head = -1; d->head = -1; d->tail = -1;
        d->entries = (PyAdamasDictEntry*)malloc(sizeof(PyAdamasDictEntry) * 8);
        d->order = (int32_t*)malloc(sizeof(int32_t) * 8);
        d->index = (int32_t*)calloc(8, sizeof(int32_t));
        if (!d->entries || !d->order || !d->index) panic_c("out of memory");
    }
    d->key_kind = key_kind;
    d->key_own = key_own;
    d->val_own = val_own;
    d->version = 0;
    d->hash_slot = hash_slot;
    d->eq_slot = eq_slot;
    d->default_factory = 0;
    d->packed_keys = 0;
    d->saw_heap = 0;
    d->flags = 0;
    pilot_dict_refresh_flags(d);
    return d;
}
MARK(pa_dict_new);

void pa_dict_set(PyAdamasDict* d, int64_t key, int64_t val) {
    int64_t iv = 0;
    if (d->hash_slot < 0 && d->eq_slot < 0 &&
        (d->key_kind == 0 || d->key_kind == 3 || d->key_kind == PILOT_DICT_KEY_RAW_OR_BIG) &&
        pa_any_int_box_value(key, &iv)) {
        int64_t old = key;
        key = iv;
        pa_own_dec(d->key_own, old);
    }
    pa_gc_insert_barrier(key);
    pa_gc_insert_barrier(val);
    pilot_dict_note_heap(d, key, val);
    int64_t h = pilot_dict_hash_key(d, key);
    int64_t place = 0;
    int64_t e = pilot_dict_lookup_place(d, key, h, &place);
    if (e >= 0) {
        int64_t old = d->entries[e].val;
        int key_kind = d->key_own, val_kind = d->val_own;
        d->entries[e].val = val;
        pa_own_dec(key_kind, key);
        pa_own_dec(val_kind, old);
        return;
    }
    int64_t nic = kernel_rt_dict_resize_icap(d->len, d->itomb, d->icap);
    if (nic > 0) {
        pilot_dict_reindex(d, nic);
        place = kernel_rt_dict_place_slot((const uint32_t*)d->index, d->icap, (uint64_t)h);
        if (place < 0) panic_c("dict index corrupted");
    }
    d->version++;
    int64_t idx;
    if (d->free_head >= 0) {
        idx = d->free_head;
        d->free_head = d->entries[idx].key;
    } else {
        if (d->nent == d->cap) {
            int64_t ncap = d->cap ? d->cap * 2 : 8;
            if (ncap > (int64_t)DICT_IDX_MASK - 1) panic_c("dict too large");
            PyAdamasDictEntry* ne;
            int32_t* no;
            if (pa_gc_mark_active()) {
                ne = (PyAdamasDictEntry*)malloc(sizeof(PyAdamasDictEntry) * (size_t)ncap);
                no = (int32_t*)malloc(sizeof(int32_t) * (size_t)ncap);
                if (!ne || !no) panic_c("out of memory");
                memcpy(ne, d->entries, sizeof(PyAdamasDictEntry) * (size_t)d->cap);
                memcpy(no, d->order, sizeof(int32_t) * (size_t)d->cap);
                pa_gc_defer_free(d->entries);
                pa_gc_defer_free(d->order);
            } else {
                ne = (PyAdamasDictEntry*)realloc(d->entries, sizeof(PyAdamasDictEntry) * (size_t)ncap);
                no = (int32_t*)realloc(d->order, sizeof(int32_t) * (size_t)ncap);
                if (!ne || !no) panic_c("out of memory");
            }
            d->entries = ne;
            d->order = no;
            d->cap = ncap;
        }
        idx = d->nent++;
    }
    d->entries[idx].hash = h;
    d->entries[idx].key = key;
    d->entries[idx].val = val;
    d->entries[idx].prev = d->tail;
    d->entries[idx].next = -1;
    if (d->tail >= 0) d->entries[d->tail].next = (int32_t)idx;
    else d->head = (int32_t)idx;
    d->tail = (int32_t)idx;
    if (d->ord_len >= 0) d->order[d->ord_len++] = (int32_t)idx;
    ++d->len;
    if (d->index[place] == DICT_IDX_TOMB) --d->itomb;
    d->index[place] = (int32_t)kernel_rt_dict_idx_make((uint64_t)h, idx);
}
MARK(pa_dict_set);

void pa_dict_set_default_factory(PyAdamasDict* d, int64_t factory) {
    d->default_factory = factory;
    if (factory) pa_rc_track(d);
}
MARK(pa_dict_set_default_factory);

int64_t pa_dict_try_get(PyAdamasDict* d, int64_t key, int64_t* out) {
    int64_t hash = pilot_dict_hash_key(d, key);
    if (d->eq_slot < 0 && (d->key_kind == 0 || d->key_kind == 3)) {
        int32_t slot = d->index[(uint64_t)hash & (d->icap - 1)];
        if (!slot) return 0;
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, hash)) {
            const PyAdamasDictEntry* entry = &d->entries[dict_idx_entry(slot)];
            if (entry->hash == hash && entry->key == key) {
                *out = entry->val;
                return 1;
            }
        }
    }
    int64_t e = pilot_dict_lookup(d, key, hash);
    if (e < 0) return 0;
    *out = d->entries[e].val;
    return 1;
}
MARK(pa_dict_try_get);

int64_t pa_dict_get_scalar(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box) {
    int64_t v;
    if (pa_dict_try_get(d, key, &v)) {
        if (box >= 0) return pa_dynamic_scalar(v, box);
        pa_rc_inc_unknown(v);
        return v;
    }
    pa_rc_inc_unknown(fallback);
    return fallback;
}
MARK(pa_dict_get_scalar);

int64_t pa_dict_get_opt(PyAdamasDict* d, int64_t key) {
    int64_t h = pilot_dict_hash_key(d, key);
    int64_t e = pilot_dict_lookup(d, key, h);
    if (e >= 0) return d->entries[e].val;
    return d->val_own == 2 ? pa_dyn_none() : 0;
}
MARK(pa_dict_get_opt);

static int pilot_dict_probe_key(PyAdamasDict* d, int64_t* key) {
    if (d->key_kind != 0 && d->key_kind != 2) return 1;
    return pa_num_probe_key(*key, d->key_kind, key);
}

int64_t pa_dict_contains_numeric(PyAdamasDict* d, int64_t key) {
    return pilot_dict_probe_key(d, &key) && pa_dict_contains(d, key);
}
MARK(pa_dict_contains_numeric);

int64_t pa_dict_get_numeric(PyAdamasDict* d, int64_t key) {
    if (!pilot_dict_probe_key(d, &key)) pa_raise_c("KeyError", "key not found");
    return pa_dict_get(d, key);
}
MARK(pa_dict_get_numeric);

int64_t pa_dict_get_opt_numeric(PyAdamasDict* d, int64_t key) {
    if (!pilot_dict_probe_key(d, &key)) return d->val_own == 2 ? pa_dyn_none() : 0;
    return pa_dict_get_opt(d, key);
}
MARK(pa_dict_get_opt_numeric);

int64_t pa_dict_get_or_numeric(PyAdamasDict* d, int64_t key, int64_t def) {
    return pilot_dict_probe_key(d, &key) ? pa_dict_get_or(d, key, def) : def;
}
MARK(pa_dict_get_or_numeric);

int64_t pa_dict_get_scalar_numeric(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box) {
    if (pilot_dict_probe_key(d, &key)) return pa_dict_get_scalar(d, key, fallback, box);
    pa_rc_inc_unknown(fallback);
    return fallback;
}
MARK(pa_dict_get_scalar_numeric);

PyAdamasList* pa_dict_keys(PyAdamasDict* d) {
    int kind = (int)kernel_rt_dict_own_to_list_kind(d->key_own);
    PyAdamasList* out = pa_list_new(d->len, kind);
    for (int64_t i = 0; i < d->len; ++i) {
        int64_t v = pa_dict_key_at(d, i);
        pa_own_inc(kind, v);
        pa_list_append(out, v, kind);
    }
    return out;
}
MARK(pa_dict_keys);

PyAdamasList* pa_dict_values(PyAdamasDict* d) {
    int kind = (int)kernel_rt_dict_own_to_list_kind(d->val_own);
    PyAdamasList* out = pa_list_new(d->len, kind);
    for (int64_t i = 0; i < d->len; ++i) {
        int64_t v = pa_dict_val_at(d, i);
        pa_own_inc(kind, v);
        pa_list_append(out, v, kind);
    }
    return out;
}
MARK(pa_dict_values);

PyAdamasList* pa_dict_items(PyAdamasDict* d) {
    int tk = (d->key_own == 1 && d->val_own == 1)
                 ? 1
                 : ((d->key_own == 0 && d->val_own == 0) ? 0 : 2);
    PyAdamasList* out = pa_list_new(d->len, 1);
    PA_PIN_SCOPE(out);
    for (int32_t i = d->head; i >= 0; i = d->entries[i].next) {
        PyAdamasDictEntry e = d->entries[i];
        PyAdamasList* tup = pa_list_new(2, tk);
        int th = tk == 2 ? 2 : tk;
        pa_own_inc(d->key_own, e.key);
        pa_list_append(tup, e.key, th);
        pa_own_inc(d->val_own, e.val);
        pa_list_append(tup, e.val, th);
        pa_list_append(out, (int64_t)tup, 1);
    }
    PA_PIN_RELEASE(out);
    return out;
}
MARK(pa_dict_items);

int64_t pa_dict_eq(PyAdamasDict* a, PyAdamasDict* b, PyAdamasStr* chain) {
    return chain_dict_eq(a, b, (const uint8_t*)chain->data, chain->len, 0);
}
MARK(pa_dict_eq);

typedef enum { PILOT_UPD_RAW, PILOT_UPD_FLOAT, PILOT_UPD_BOOL, PILOT_UPD_I2F, PILOT_UPD_NONE } PilotUpdEnc;

static void pilot_dict_update_impl(PyAdamasDict* dst, PyAdamasDict* src, PilotUpdEnc encoding) {
    if (dst == src || !src->len) return;
    int ok = dst->key_own, ov = dst->val_own;
    if (src->key_own != dst->key_own) dst->key_own = 2;
    if (src->val_own != dst->val_own) dst->val_own = 2;
    if (dst->key_own != ok || dst->val_own != ov) {
        pa_rc_track(dst);
        pilot_dict_refresh_flags(dst);
    }
    if (dst->len && ((dst->key_own == 2 && ok == 1) || (dst->val_own == 2 && ov == 1)))
        dst->saw_heap = 1;
    int kr = dst->key_own, vr = dst->val_own;
    pilot_dict_reserve(dst, dst->len + src->len);
    for (int32_t i = src->head; i >= 0; i = src->entries[i].next) {
        PyAdamasDictEntry e = src->entries[i];
        pa_own_inc(kr, e.key);
        if (encoding == PILOT_UPD_BOOL) {
            e.val = pa_dyn_bool(e.val);
        } else if (encoding == PILOT_UPD_NONE) {
            e.val = pa_dyn_none();
        } else if (encoding == PILOT_UPD_I2F) {
            double value = (double)e.val;
            memcpy(&e.val, &value, sizeof value);
        } else if (encoding == PILOT_UPD_FLOAT) {
            double value;
            memcpy(&value, &e.val, sizeof value);
            e.val = pa_any_from_f64(value);
        } else {
            pa_own_inc(vr, e.val);
        }
        pa_dict_set(dst, e.key, e.val);
    }
}

void pa_dict_update(PyAdamasDict* dst, PyAdamasDict* src) {
    pilot_dict_update_impl(dst, src, PILOT_UPD_RAW);
}
MARK(pa_dict_update);

void pa_dict_update_f64(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    pilot_dict_update_impl(dst, src, PILOT_UPD_FLOAT);
}
MARK(pa_dict_update_f64);

void pa_dict_update_i2f(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    pilot_dict_update_impl(dst, src, PILOT_UPD_I2F);
}
MARK(pa_dict_update_i2f);

void pa_dict_update_none(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    pilot_dict_update_impl(dst, src, PILOT_UPD_NONE);
}
MARK(pa_dict_update_none);

void pa_dict_update_bool(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    pilot_dict_update_impl(dst, src, PILOT_UPD_BOOL);
}
MARK(pa_dict_update_bool);

PyAdamasDict* pa_dict_copy(PyAdamasDict* src) {
    PyAdamasDict* out = pa_dict_new(src->key_kind, src->key_own, src->val_own,
                                    src->hash_slot, src->eq_slot);
    PA_PIN_SCOPE(out);
    out->default_factory = src->default_factory;
    out->flags |= (src->flags & DICT_F_MARKS);
    out->saw_heap = src->saw_heap;
    pilot_dict_reserve(out, src->len);
    for (int32_t i = src->head; i >= 0; i = src->entries[i].next) {
        PyAdamasDictEntry e = src->entries[i];
        pa_own_inc(src->key_own, e.key);
        pa_own_inc(src->val_own, e.val);
        pa_dict_set(out, e.key, e.val);
    }
    PA_PIN_RELEASE(out);
    return out;
}
MARK(pa_dict_copy);

PyAdamasDict* pa_dict_from_pairs(PyAdamasList* src, int64_t key_kind, int64_t key_own,
                                 int64_t val_own, int64_t hash_slot, int64_t eq_slot) {
    PyAdamasDict* d = pa_dict_new(key_kind, key_own, val_own, hash_slot, eq_slot);
    pa_gc_pin(d);
    pilot_dict_reserve(d, src->len);
    for (int64_t i = 0; i < src->len; ++i) {
        PyAdamasList* pair = (PyAdamasList*)(uintptr_t)src->data[i];
        if (!pair || pair->len != 2)
            pa_raise_c("ValueError", "dictionary update sequence element has wrong length");
        int64_t k = pair->data[0], v = pair->data[1];
        pa_own_inc(key_own, k);
        pa_own_inc(val_own, v);
        pa_dict_set(d, k, v);
    }
    pa_gc_unpin(d);
    return d;
}
MARK(pa_dict_from_pairs);

PyAdamasDict* pa_set_from_list(PyAdamasList* src, int64_t key_kind, int64_t key_own,
                               int64_t hash_slot, int64_t eq_slot) {
    int sk = src->elem_kind == 3 ? 2 : list_own_kind(src->elem_kind);
    if (sk > key_own) key_own = sk;
    PyAdamasDict* d = pa_dict_new(key_kind, key_own, 0, hash_slot, eq_slot);
    pa_gc_pin(d);
    pilot_dict_reserve(d, src->len);
    for (int64_t i = 0; i < src->len; ++i) {
        int64_t k = src->data[i];
        pa_own_inc(key_own, k);
        pa_dict_set(d, k, 0);
    }
    pa_gc_unpin(d);
    return d;
}
MARK(pa_set_from_list);

int64_t pa_dict_pop_dynamic(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box) {
    int64_t v;
    if (pilot_dict_take(d, key, &v)) return box < 0 ? v : pa_dynamic_scalar(v, box);
    pa_rc_inc_unknown(fallback);
    return fallback;
}
MARK(pa_dict_pop_dynamic);

int64_t pa_dict_pop(PyAdamasDict* d, int64_t key, int64_t has_default, int64_t def) {
    int64_t v;
    if (!pilot_dict_take(d, key, &v)) {
        if (has_default) return def;
        pa_raise_c("KeyError", "key not found");
    }
    if (has_default) pa_own_dec(d->val_own, def);
    return v;
}
MARK(pa_dict_pop);

PyAdamasList* pa_dict_popitem(PyAdamasDict* d) {
    if (d->len == 0) pa_raise_c("KeyError", "popitem(): dictionary is empty");
    int64_t e = (int64_t)d->tail;
    PyAdamasDictEntry ent = d->entries[e];
    int tk = (d->key_own == 1 && d->val_own == 1)
                 ? 1
                 : ((d->key_own == 0 && d->val_own == 0) ? 0 : 2);
    PyAdamasList* tup = pa_list_new(2, tk);
    pa_own_inc(d->key_own, ent.key);
    pa_list_append(tup, ent.key, 2);
    pa_own_inc(d->val_own, ent.val);
    pa_list_append(tup, ent.val, 2);
    pa_own_dec(d->key_own, ent.key);
    pa_own_dec(d->val_own, ent.val);
    pilot_dict_erase(d, e);
    return tup;
}
MARK(pa_dict_popitem);

int64_t pa_dict_pop_last(PyAdamasDict* d) {
    if (d->len == 0) pa_raise_c("KeyError", "pop from an empty set");
    int64_t e = (int64_t)d->tail;
    int64_t key = d->entries[e].key;
    pilot_dict_erase(d, e);
    return key;
}
MARK(pa_dict_pop_last);

void pa_dict_remove(PyAdamasDict* d, int64_t key, int64_t missing_ok) {
    int64_t v;
    if (!pilot_dict_take(d, key, &v)) {
        if (!missing_ok) pa_raise_c("KeyError", "key not found");
        return;
    }
    d->version++;
    pa_own_dec(d->val_own, v);
}
MARK(pa_dict_remove);

int64_t pa_dict_version(PyAdamasDict* d) { return d ? d->version : 0; }
MARK(pa_dict_version);

void pa_dict_clear(PyAdamasDict* d) {
    if (d->len == 0 && d->itomb == 0) {
        d->saw_heap = 0;
        return;
    }
    const int no_rc = (d->key_own == 0 && d->val_own == 0) ||
                      (d->key_own == 2 && d->val_own == 2 && !d->saw_heap);
    const int32_t old_head = d->head;
    if ((int64_t)d->len * 16 <= d->icap && d->itomb == 0) {
        int64_t n = 0;
        for (int32_t e = d->head; e >= 0; e = d->entries[e].next) {
            int64_t s = kernel_rt_dict_lookup_slot((const uint32_t*)d->index, d->icap,
                                                   (uint64_t)d->entries[e].hash, e);
            if (s < 0) panic_c("dict index corrupted");
            d->order[n++] = (int32_t)s;
        }
        for (int64_t i = 0; i < n; ++i) d->index[d->order[i]] = 0;
    } else {
        memset(d->index, 0, sizeof(int32_t) * (size_t)d->icap);
    }
    d->saw_heap = 0;
    d->version++;
    d->len = 0;
    d->ord_len = 0;
    d->itomb = 0;
    d->head = -1;
    d->tail = -1;
    if (no_rc) {
        d->nent = 0;
        d->free_head = -1;
        return;
    }
    for (int32_t e = old_head; e >= 0; ) {
        int32_t next = d->entries[e].next;
        pa_own_dec(d->key_own, d->entries[e].key);
        pa_own_dec(d->val_own, d->entries[e].val);
        d->entries[e].key = d->free_head;
        d->free_head = e;
        e = next;
    }
}
MARK(pa_dict_clear);

void pa_dict_bump(PyAdamasDict* d, int64_t key, int64_t def, int64_t delta) {
    int64_t h = pilot_dict_hash_key(d, key);
    int64_t e = pilot_dict_lookup(d, key, h);
    if (e >= 0) {
        int64_t old = d->entries[e].val;
        int64_t nv = old + delta;
        if (!d->saw_heap && d->val_own == 2 && pa_unknown_is_heap(nv)) d->saw_heap = 1;
        d->entries[e].val = nv;
        pa_own_dec(d->val_own, old);
        return;
    }
    pa_own_inc(d->key_own, key);
    pa_dict_set(d, key, def + delta);
}
MARK(pa_dict_bump);
