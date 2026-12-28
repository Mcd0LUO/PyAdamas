/* Pure leaf-kernel wrappers for class metadata, super lookup, inline cache hits,
   and dynamic int-container guards. Static registries and slow paths fall back to C. */
#include "rt_internal.h"
#include <stddef.h>
#include <stdio.h>
#include <string.h>

_Static_assert(sizeof(PyAdamasDictEntry) == 32 &&
               offsetof(PyAdamasDictEntry, key) == 8 &&
               offsetof(PyAdamasDictEntry, val) == 16,
               "dict entry layout changed");

extern int64_t kernel_rt_qualname_tail(const uint8_t* s, int64_t n);
extern int64_t kernel_rt_own_has_slot(const int64_t* own, int64_t slot);
extern int64_t kernel_rt_bytes_eq_dyn(const uint8_t* a, const uint8_t* b, int64_t n);
extern int64_t kernel_rt_dyn_cache_slot(const int64_t* cache, int64_t cid);
extern int64_t kernel_rt_dyn_check_small_ints(const int64_t* words, int64_t n);
extern int64_t kernel_rt_dyn_dict_small_ints(const int64_t* entries, int64_t nent);

extern __typeof__(pa_class_name) original_pa_class_name;
extern __typeof__(pa_class_name_any) original_pa_class_name_any;
extern __typeof__(pa_class_repr) original_pa_class_repr;
extern __typeof__(pa_instance_type_name) original_pa_instance_type_name;
extern __typeof__(pa_instance_default_str) original_pa_instance_default_str;
extern __typeof__(pa_is_named_class) original_pa_is_named_class;
extern __typeof__(pa_super_lookup) original_pa_super_lookup;
extern __typeof__(pa_dyn_slot_cached) original_pa_dyn_slot_cached;
extern __typeof__(pa_dyn_fn_cached) original_pa_dyn_fn_cached;
extern __typeof__(pa_dyn_check) original_pa_dyn_check;
extern __typeof__(pa_dyn_check_dict) original_pa_dyn_check_dict;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static const int64_t* dyn_inst_vtable(void* obj) {
    if (!obj) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return NULL;
    if (h->kind != PYADAMAS_RC_INSTANCE) return NULL;
    return *(int64_t**)obj;
}

static PyAdamasClass* dyn_as_class(void* p) {
    if (!p) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (!rc_index_has(h)) return NULL;
    PyAdamasClass* c = (PyAdamasClass*)p;
    return c->magic == PYADAMAS_CLASS_MAGIC ? c : NULL;
}

PyAdamasStr* pa_class_name(void* cls) {
    PyAdamasClass* c = dyn_as_class(cls);
    if (!c || !c->name) return pa_str_none();
    const char* p = c->name->data;
    int64_t n = (int64_t)strlen(p);
    int64_t off = kernel_rt_qualname_tail((const uint8_t*)p, n);
    const char* start = p + off;
    int64_t len = off > 0 ? c->name->len - off : c->name->len;
    return str_new(start, len);
}
MARK(pa_class_name);

PyAdamasStr* pa_class_name_any(int64_t v) {
    if (v >= 65536 && pa_unknown_is_heap(v)) return pa_class_name((void*)(uintptr_t)v);
    return original_pa_class_name_any(v);
}
MARK(pa_class_name_any);

PyAdamasStr* pa_class_repr(void* cls) {
    PyAdamasClass* c = dyn_as_class(cls);
    const char* name = c && c->name ? c->name->data : "?";
    int64_t n = c && c->name ? c->name->len : 1;
    int64_t off = kernel_rt_qualname_tail((const uint8_t*)name, n);
    const char* start = name + off;
    if (off > 0 && (pa_exc_is_registered(name) || pa_exc_is_registered(start))) {
        start = name;
        off = 0;
    }
    n -= off;
    const char* pre = "<class '";
    const char* post = "'>";
    int64_t plen = 8, slen = 2;
    PyAdamasStr* s = str_alloc_raw(plen + n + slen);
    char* p = (char*)s->data;
    memcpy(p, pre, (size_t)plen);
    memcpy(p + plen, start, (size_t)n);
    memcpy(p + plen + n, post, (size_t)slen);
    return str_seal(s);
}
MARK(pa_class_repr);

PyAdamasStr* pa_instance_type_name(int64_t v) {
    if (!v || !pa_unknown_is_heap(v)) return NULL;
    const int64_t* vt = dyn_inst_vtable((void*)(uintptr_t)v);
    if (!vt) return NULL;
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    if (!mro || mro[0] < 1) return NULL;
    const int64_t* m = (const int64_t*)(uintptr_t)mro[1];
    const char* cn = m ? (const char*)(uintptr_t)m[4] : NULL;
    if (!cn) return NULL;
    int64_t n = (int64_t)strlen(cn);
    int64_t off = kernel_rt_qualname_tail((const uint8_t*)cn, n);
    return str_new(cn + off, n - off);
}
MARK(pa_instance_type_name);

PyAdamasStr* pa_instance_default_str(void* obj) {
    const int64_t* vt = dyn_inst_vtable(obj);
    const char* cn = vt ? (const char*)(uintptr_t)(vt - 10)[4] : NULL;
    const char* nm = (cn && *cn) ? cn : "object";
    if (cn) {
        int64_t n = (int64_t)strlen(cn);
        int64_t off = kernel_rt_qualname_tail((const uint8_t*)cn, n);
        if (off > 0 && cn[off]) nm = cn + off;
    }
    char buf[192];
    int n = snprintf(buf, sizeof buf, "<%s object>", nm);
    if (n < 0) n = 0;
    if (n >= (int)sizeof buf) n = (int)sizeof buf - 1;
    return str_new(buf, n);
}
MARK(pa_instance_default_str);

int64_t pa_is_named_class(void* obj, PyAdamasStr* qualname) {
    if (!qualname) return 0;
    const int64_t* vt = dyn_inst_vtable(obj);
    if (!vt) return 0;
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    if (!mro) return 0;
    int64_t n = mro[0];
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        const char* cn = m ? (const char*)(uintptr_t)m[4] : NULL;
        if (!cn) continue;
        int64_t l = (int64_t)strlen(cn);
        if (l == qualname->len &&
            kernel_rt_bytes_eq_dyn((const uint8_t*)cn, (const uint8_t*)qualname->data, l))
            return 1;
    }
    return 0;
}
MARK(pa_is_named_class);

void* pa_super_lookup(void* obj, PyAdamasStr* after_qualname, int64_t slot,
                      PyAdamasStr* name) {
    const int64_t* vt = dyn_inst_vtable(obj);
    if (!vt) {
        pa_raise_c("AttributeError", "'super' object has no attribute");
        return NULL;
    }
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    int64_t n = mro ? mro[0] : 0;
    int found = 0;
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        if (!m) continue;
        if (!found) {
            const char* cn = (const char*)(uintptr_t)m[4];
            if (after_qualname && cn && (int64_t)strlen(cn) == after_qualname->len &&
                kernel_rt_bytes_eq_dyn((const uint8_t*)cn,
                                       (const uint8_t*)after_qualname->data,
                                       after_qualname->len))
                found = 1;
            continue;
        }
        const int64_t* own = (const int64_t*)(uintptr_t)m[3];
        if (!own) continue;
        if (kernel_rt_own_has_slot(own, slot)) {
            const int64_t* ovt = (const int64_t*)(uintptr_t)m[2];
            if (ovt) return (void*)(uintptr_t)ovt[slot];
        }
    }
    char buf[192];
    if (name && name->len >= 0 && name->len < 150) {
        snprintf(buf, sizeof buf, "'super' object has no attribute '%.*s'",
                 (int)name->len, name->data);
    } else {
        snprintf(buf, sizeof buf, "'super' object has no attribute");
    }
    pa_raise_c("AttributeError", buf);
    return NULL;
}
MARK(pa_super_lookup);

int64_t pa_dyn_slot_cached(int64_t* cache, int64_t* vt, const char* name) {
    if (!cache || !vt || !name) return -1;
    const int64_t cid = (vt - 10)[7];
    int64_t slot = kernel_rt_dyn_cache_slot(cache, cid);
    if (slot >= 0) return slot;
    return original_pa_dyn_slot_cached(cache, vt, name);
}
MARK(pa_dyn_slot_cached);

void* pa_dyn_fn_cached(int64_t* cache, int64_t* vt, const char* name) {
    if (!cache || !vt || !name) return NULL;
    const int64_t cid = (vt - 10)[7];
    int64_t slot = kernel_rt_dyn_cache_slot(cache, cid);
    if (slot >= 0) return (void*)(uintptr_t)vt[slot];
    return original_pa_dyn_fn_cached(cache, vt, name);
}
MARK(pa_dyn_fn_cached);

void pa_dyn_check(void* v, int64_t kind, int64_t cid) {
    if (kind == 5 && cid == 2 && !pa_any_stats_on && v &&
        pa_unknown_is_heap((int64_t)(uintptr_t)v)) {
        PyAdamasRc* h = (PyAdamasRc*)v - 1;
        if (h->kind == PYADAMAS_RC_LIST) {
            PyAdamasList* l = (PyAdamasList*)v;
            if (l->elem_kind == 2 && kernel_rt_dyn_check_small_ints(l->data, l->len))
                return;
        }
    }
    original_pa_dyn_check(v, kind, cid);
}
MARK(pa_dyn_check);

void pa_dyn_check_dict(void* v, int64_t kk, int64_t kc, int64_t vk, int64_t vc) {
    if (v && kk == 5 && kc == 2 && vk == 5 && vc == 2 && !pa_any_stats_on) {
        PyAdamasDict* d = (PyAdamasDict*)v;
        if (!d->packed_keys && d->key_kind == 3 && d->val_own == 2 && d->len == d->nent) {
            if (kernel_rt_dyn_dict_small_ints((const int64_t*)d->entries, d->nent))
                return;
        }
    }
    original_pa_dyn_check_dict(v, kk, kc, vk, vc);
}
MARK(pa_dyn_check_dict);
