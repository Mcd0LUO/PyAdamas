/* Set algebra and key conversion wrappers closing runtime/rt_dict_set.c (9/9). */
#include "rt_internal.h"
#include <stdint.h>
#include <string.h>

extern int64_t kernel_rt_set_key_type_ok(int64_t got_code, int64_t is_heap, int64_t want_code);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

void pa_set_convert_keys(PyAdamasDict* dst, PyAdamasDict* src, int64_t flags) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    for (int32_t i = src->head; i >= 0; i = src->entries[i].next) {
        int64_t key = src->entries[i].key;
        if (flags < 0) {
            double value = pa_any_to_f64(key);
            memcpy(&key, &value, sizeof value);
        } else {
            key = pa_dynamic_scalar(key, flags);
        }
        pa_dict_set(dst, key, 0);
    }
}
MARK(pa_set_convert_keys);

void pa_set_check_keys(PyAdamasDict* set, int64_t code) {
    for (int64_t i = set->head; i >= 0; i = set->entries[i].next) {
        int64_t k = set->entries[i].key;
        int64_t got = pa_any_type(k, PA_TAG_UNK);
        int64_t is_heap = (code == 2) ? pa_unknown_is_heap(k) : 0;
        if (!kernel_rt_set_key_type_ok(got, is_heap, code))
            pa_raise_c("TypeError", "set element does not match target type");
    }
}
MARK(pa_set_check_keys);

void pa_set_intersect_update(PyAdamasDict* s, PyAdamasDict* t) {
    if (s == t) return;
    PyAdamasList* ks = pa_dict_keys(s);
    if (!ks) return;
    pa_gc_pin(ks);
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (!pa_dict_contains(t, k)) pa_dict_remove(s, k, 1);
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
}
MARK(pa_set_intersect_update);

void pa_set_difference_update(PyAdamasDict* s, PyAdamasDict* t) {
    if (s == t) {
        pa_dict_clear(s);
        return;
    }
    PyAdamasList* ks = pa_dict_keys(s);
    if (!ks) return;
    pa_gc_pin(ks);
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (pa_dict_contains(t, k)) pa_dict_remove(s, k, 1);
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
}
MARK(pa_set_difference_update);

void pa_set_symdiff_update(PyAdamasDict* s, PyAdamasDict* t) {
    if (s == t) {
        pa_dict_clear(s);
        return;
    }
    PyAdamasList* ks = pa_dict_keys(t);
    if (!ks) return;
    pa_gc_pin(ks);
    int ko = (int)s->key_own;
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (pa_dict_contains(s, k)) {
            pa_dict_remove(s, k, 1);
        } else {
            pa_own_inc(ko, k);
            pa_dict_set(s, k, 0);
        }
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
}
MARK(pa_set_symdiff_update);

PyAdamasDict* pa_set_union(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_copy(a);
    pa_gc_pin(out);
    pa_dict_update(out, b);
    pa_gc_unpin(out);
    return out;
}
MARK(pa_set_union);

PyAdamasDict* pa_set_intersection(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_new(a->key_kind, a->key_own, 0, a->hash_slot, a->eq_slot);
    pa_gc_pin(out);
    PyAdamasList* ks = pa_dict_keys(a);
    pa_gc_pin(ks);
    int ko = (int)a->key_own;
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (!pa_dict_contains(b, k)) continue;
        pa_own_inc(ko, k);
        pa_dict_set(out, k, 0);
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
    pa_gc_unpin(out);
    return out;
}
MARK(pa_set_intersection);

PyAdamasDict* pa_set_difference(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_copy(a);
    pa_gc_pin(out);
    pa_set_difference_update(out, b);
    pa_gc_unpin(out);
    return out;
}
MARK(pa_set_difference);

PyAdamasDict* pa_set_symdiff(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_copy(a);
    pa_gc_pin(out);
    pa_set_symdiff_update(out, b);
    pa_gc_unpin(out);
    return out;
}
MARK(pa_set_symdiff);
