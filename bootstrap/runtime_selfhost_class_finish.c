/* Remaining class/instance/attribute wrappers closing runtime/rt_class.c (34/34 exports). */
#include "rt_internal.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>

extern int64_t kernel_rt_class_size_ok(int64_t size, int64_t min_size);
extern int64_t kernel_rt_class_slot_valid(int64_t slot);
extern int64_t kernel_rt_class_dunder_slot_ok(int64_t which);
extern int64_t kernel_rt_class_name_cap_next(int64_t cur_cap, int64_t cid);
extern int64_t kernel_rt_class_tail_off(const uint8_t* s, int64_t n);
extern int64_t kernel_rt_class_attr_off_ok(int64_t off);
extern int64_t kernel_rt_class_kind_eq(int64_t kind, int64_t want);
extern int64_t kernel_rt_class_exc_len_ok(int64_t n);
extern int64_t kernel_rt_class_mro_len_ok(int64_t n);
extern int64_t kernel_rt_class_reg_ok(int64_t cid, int64_t has_name);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

void* pa_obj_new(int64_t size, void (*dtor)(void*), void (*release)(void*)) {
    if (!kernel_rt_class_size_ok(size, 8)) panic_c("object size too small");
    return rc_alloc(size, dtor, release, PYADAMAS_RC_INSTANCE);
}
MARK(pa_obj_new);

void* pa_struct_new(int64_t size) {
    if (!kernel_rt_class_size_ok(size, 1)) panic_c("struct size must be positive");
    return rc_alloc(size, NULL, NULL, PYADAMAS_RC_STRUCT);
}
MARK(pa_struct_new);

void* pa_struct_copy(void* src, int64_t size) {
    void* dst = pa_struct_new(size);
    memcpy(dst, src, (size_t)size);
    return dst;
}
MARK(pa_struct_copy);

static const int64_t* inst_vtable(void* obj) {
    if (!obj) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return NULL;
    if (h->kind != PYADAMAS_RC_INSTANCE) return NULL;
    return *(int64_t**)obj;
}

int64_t pa_isinstance(void* obj, int64_t class_id) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return 0;
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    if (!mro) return 0;
    int64_t n = mro[0];
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        if (m && m[1] == class_id) return 1;
    }
    return 0;
}
MARK(pa_isinstance);

void* pa_instance_dunder_fn(void* obj, int64_t which) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt || !kernel_rt_class_dunder_slot_ok(which)) return NULL;
    const int64_t* tab = (const int64_t*)(uintptr_t)(vt - 10)[6];
    if (!tab) return NULL;
    int64_t slot = tab[which];
    if (slot < 0) return NULL;
    return (void*)(uintptr_t)vt[slot];
}
MARK(pa_instance_dunder_fn);

PyAdamasStr* pa_instance_str(void* obj, int64_t prefer_repr) {
    void* fn = pa_instance_dunder_fn(obj, prefer_repr ? 5 : 4);
    if (fn) return ((PyAdamasStr* (*)(void*))fn)(obj);
    if (!prefer_repr) {
        fn = pa_instance_dunder_fn(obj, 5);
        if (fn) return ((PyAdamasStr* (*)(void*))fn)(obj);
    }
    return NULL;
}
MARK(pa_instance_str);

int64_t pa_instance_truth(void* obj) {
    void* fn = pa_dyn_lookup(obj, "__bool__");
    if (fn) return ((int64_t (*)(void*))fn)(obj) != 0;
    fn = pa_dyn_lookup(obj, "__len__");
    if (fn) return ((int64_t (*)(void*))fn)(obj) > 0;
    return 1;
}
MARK(pa_instance_truth);

int64_t pa_obj_class_id(void* obj) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return -1;
    return (vt - 10)[1];
}
MARK(pa_obj_class_id);

int64_t pa_is_instance_of(void* obj, int64_t cid) {
    if (!cid) return 0;
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return 0;
    const int64_t* mro = (const int64_t*)(uintptr_t)(vt - 10)[0];
    if (!mro) return 0;
    int64_t n = mro[0];
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        if (m && m[7] == cid) return 1;
    }
    return 0;
}
MARK(pa_is_instance_of);

static PyAdamasClass* as_class(void* p) {
    if (!p) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (!rc_index_has(h)) return NULL;
    PyAdamasClass* c = (PyAdamasClass*)p;
    return c->magic == PYADAMAS_CLASS_MAGIC ? c : NULL;
}

static void pilot_class_destroy(void* p) {
    PyAdamasClass* c = (PyAdamasClass*)p;
    if (c->name) pa_rc_dec(c->name);
}

static void pilot_class_gc_release(void* p) {
    PyAdamasClass* c = (PyAdamasClass*)p;
    if (c->name) pa_gc_unref_child(c->name);
}

void* pa_class_new(int64_t cid, int64_t ctor, int64_t* vtable, PyAdamasStr* name) {
    PyAdamasClass* c = (PyAdamasClass*)rc_alloc((int64_t)sizeof(PyAdamasClass),
                                                pilot_class_destroy, pilot_class_gc_release,
                                                PYADAMAS_RC_OBJ_CLASS);
    c->magic = PYADAMAS_CLASS_MAGIC;
    c->cid = cid;
    c->ctor = ctor;
    c->vtable = vtable;
    c->name = name;
    return c;
}
MARK(pa_class_new);

int64_t pa_class_cid(void* cls) {
    PyAdamasClass* c = as_class(cls);
    return c ? c->cid : -1;
}
MARK(pa_class_cid);

int64_t pa_class_ctor(void* cls) {
    PyAdamasClass* c = as_class(cls);
    return c ? c->ctor : 0;
}
MARK(pa_class_ctor);

void* pa_class_method(void* cls, int64_t slot) {
    PyAdamasClass* c = as_class(cls);
    if (!c || !c->vtable || !kernel_rt_class_slot_valid(slot)) return NULL;
    return (void*)(uintptr_t)c->vtable[slot];
}
MARK(pa_class_method);

static PyAdamasStr** pilot_cid_names = NULL;
static int64_t pilot_cid_names_cap = 0;

void pa_class_register_name(int64_t cid, PyAdamasStr* name) {
    if (!kernel_rt_class_reg_ok(cid, name ? 1 : 0)) return;
    if (cid >= pilot_cid_names_cap) {
        int64_t cap = kernel_rt_class_name_cap_next(pilot_cid_names_cap, cid);
        PyAdamasStr** p = (PyAdamasStr**)realloc(pilot_cid_names,
                                                 sizeof(PyAdamasStr*) * (size_t)cap);
        if (!p) return;
        pilot_cid_names = p;
        for (int64_t i = pilot_cid_names_cap; i < cap; ++i) pilot_cid_names[i] = NULL;
        pilot_cid_names_cap = cap;
    }
    if (!pilot_cid_names[cid]) {
        pa_rc_inc(name);
        pilot_cid_names[cid] = name;
    }
}
MARK(pa_class_register_name);

void pa_class_names_shutdown(void) {
    if (!pilot_cid_names) return;
    for (int64_t i = 0; i < pilot_cid_names_cap; ++i)
        if (pilot_cid_names[i]) pa_rc_dec(pilot_cid_names[i]);
    free(pilot_cid_names);
    pilot_cid_names = NULL;
    pilot_cid_names_cap = 0;
}
MARK(pa_class_names_shutdown);

PyAdamasStr* pilot_class_name_by_cid(int64_t v) {
    if (v < 0 || v >= pilot_cid_names_cap || !pilot_cid_names[v]) return pa_str_none();
    PyAdamasStr* name = pilot_cid_names[v];
    const char* p = name->data;
    int64_t off = kernel_rt_class_tail_off((const uint8_t*)p, name->len);
    return str_new(p + off, name->len - off);
}

int64_t pa_isinstance_class(void* obj, void* cls) {
    PyAdamasClass* c = as_class(cls);
    if (!c) {
        if (pa_is_str(cls)) {
            PyAdamasStr* s = (PyAdamasStr*)cls;
            return pa_is_named_class(obj, s);
        }
        return 0;
    }
    if (c->name) return pa_is_named_class(obj, c->name);
    if (c->cid >= 0) return pa_isinstance(obj, c->cid);
    return 0;
}
MARK(pa_isinstance_class);

int64_t pa_is_exc(void* obj, PyAdamasStr* type) {
    if (!obj || !type) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    if (h->kind == PYADAMAS_RC_INSTANCE) {
        const int64_t* vt = *(const int64_t**)obj;
        if (!vt) return 0;
        const int64_t* meta = vt - 10;
        const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
        if (!mro || !kernel_rt_class_mro_len_ok(mro[0])) return 0;
        const int64_t* m = (const int64_t*)(uintptr_t)mro[1];
        const char* cn = m ? (const char*)(uintptr_t)m[4] : NULL;
        if (!cn) return 0;
        const char* base = strrchr(cn, '.');
        base = base ? base + 1 : cn;
        char want[128];
        int64_t n = type->len;
        if (!kernel_rt_class_exc_len_ok(n)) return 0;
        memcpy(want, type->data, (size_t)n);
        want[n] = '\0';
        return exc_is_a(pa_exc_is_registered(cn) ? cn : base, want) ? 1 : 0;
    }
    if (h->kind != PYADAMAS_RC_OBJ_EXCVALUE ||
        h->size < (int64_t)sizeof(PyAdamasExcValue)) return 0;
    PyAdamasExcValue* v = (PyAdamasExcValue*)obj;
    if (v->magic != PYADAMAS_EXCVAL_MAGIC) return 0;
    char want[128];
    int64_t n = type->len;
    if (!kernel_rt_class_exc_len_ok(n)) return 0;
    memcpy(want, type->data, (size_t)n);
    want[n] = '\0';
    return exc_is_a(v->type, want) ? 1 : 0;
}
MARK(pa_is_exc);

int64_t pa_is_seq(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    return kernel_rt_class_kind_eq(h->kind, PYADAMAS_RC_LIST);
}
MARK(pa_is_seq);

int64_t pa_is_dict(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    return kernel_rt_class_kind_eq(h->kind, PYADAMAS_RC_DICT);
}
MARK(pa_is_dict);

int64_t pa_str_eq_unknown(void* obj, PyAdamasStr* s) {
    if (!obj || !s) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || !kernel_rt_class_kind_eq(h->kind, PYADAMAS_RC_STR)) return 0;
    return pa_str_eq((PyAdamasStr*)obj, s);
}
MARK(pa_str_eq_unknown);

int64_t pa_complex_eq_unknown(void* obj, PyAdamasComplex* c) {
    if (!obj || !c) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    if (!kernel_rt_class_kind_eq(h->kind, PYADAMAS_RC_OBJ_COMPLEX)) return 0;
    if (!kernel_rt_class_size_ok(h->size, (int64_t)sizeof(PyAdamasComplex))) return 0;
    int64_t magic = ((PyAdamasComplex*)obj)->magic;
    if (!kernel_rt_class_kind_eq(magic, PYADAMAS_COMPLEX_MAGIC)) return 0;
    return pa_complex_eq((PyAdamasComplex*)obj, c);
}
MARK(pa_complex_eq_unknown);

int64_t pa_is_str(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    return kernel_rt_class_kind_eq(h->kind, PYADAMAS_RC_STR);
}
MARK(pa_is_str);

static void** attr_slot(void* obj) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return NULL;
    int64_t off = vt[-5];
    if (!kernel_rt_class_attr_off_ok(off)) return NULL;
    return (void**)((char*)obj + off);
}

static PyAdamasDict* attr_dict(void* obj) {
    void** s = attr_slot(obj);
    return s ? (PyAdamasDict*)*s : NULL;
}

int64_t pa_attr_has(void* obj, PyAdamasStr* name) {
    PyAdamasDict* d = attr_dict(obj);
    if (!d || !name) return 0;
    return pa_dict_contains(d, (int64_t)(uintptr_t)name);
}
MARK(pa_attr_has);

int64_t pa_attr_get(void* obj, PyAdamasStr* name, int64_t dflt) {
    PyAdamasDict* d = attr_dict(obj);
    if (!d || !name) return dflt;
    return pa_dict_get_or(d, (int64_t)(uintptr_t)name, dflt);
}
MARK(pa_attr_get);

PyAdamasDict* pa_attr_dict_view(void* obj) {
    return attr_dict(obj);
}
MARK(pa_attr_dict_view);

void pa_attr_set(void* obj, PyAdamasStr* name, int64_t value) {
    void** s = attr_slot(obj);
    if (!name || !s) {
        pa_raise_c("AttributeError", "attribute assignment is not enabled for this class");
        return;
    }
    PyAdamasDict* d = (PyAdamasDict*)*s;
    if (!d) {
        d = pa_dict_new(1, 1, 2, -1, -1);
        *s = d;
    }
    pa_own_inc(1, (int64_t)(uintptr_t)name);
    pa_own_inc(2, value);
    pa_dict_set(d, (int64_t)(uintptr_t)name, value);
}
MARK(pa_attr_set);

int64_t pa_is_complex(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    if (!kernel_rt_class_kind_eq(h->kind, PYADAMAS_RC_OBJ_COMPLEX)) return 0;
    if (!kernel_rt_class_size_ok(h->size, (int64_t)sizeof(PyAdamasComplex))) return 0;
    int64_t magic = ((PyAdamasComplex*)obj)->magic;
    return kernel_rt_class_kind_eq(magic, PYADAMAS_COMPLEX_MAGIC);
}
MARK(pa_is_complex);
