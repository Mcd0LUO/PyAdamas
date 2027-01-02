/* Dynamic dispatch, inline caches and attribute wrappers closing runtime/rt_dyn.c
   (16/16 remaining exports; class_dyn keeps pa_dyn_slot_cached/pa_dyn_fn_cached). */
// rt_dyn.c - dynamic dispatch, inline caches, and dynamic attribute access
//
// Each class registers its name-to-slot and field tables keyed by stable class
// id (vtable meta[-3], i.e. (vt - 10)[7]); lookups walk the MRO chain.
#include "rt_dyn_internal.h"
#include <stdint.h>
extern int64_t kernel_rt_dyn_method_shape_ok(int64_t flags, int64_t min_args,
                                             int64_t max_args, int64_t has_wrapper);
extern int64_t kernel_rt_dyn_field_kind(int64_t flags);
extern int64_t kernel_rt_dyn_field_type(int64_t word);
extern int64_t kernel_rt_dyn_field_off(int64_t word);
extern int64_t kernel_rt_dyn_name_ok(int64_t len);
extern int64_t kernel_rt_dyn_site_ok(int64_t site, int64_t max_sites);
extern int64_t kernel_rt_dyn_dunder_slot(int64_t cid);

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PA_DYN_MAX_TABLES 1024
#define PA_DYN_MAX_SITES 4096
#define PA_DYN_NAME_STRIDE 6

static const int64_t* g_dyn_tables[PA_DYN_MAX_TABLES];
static int g_dyn_ntables;

// Arity table for fallback callable checks: [n, (code, positional_argc) * n].
#define PA_DYN_MAX_ARITY_TABLES 256
static const int64_t* g_arity_tables[PA_DYN_MAX_ARITY_TABLES];
static int g_arity_ntables;

// 2-way polymorphic call-site cache returning &code (layout: {code, env=0}).
typedef struct {
    int64_t cid0, code0, env0;
    int64_t cid1, code1, env1;
} PaDynSite;
static PA_MT_TLS PaDynSite g_dyn_sites[PA_DYN_MAX_SITES];

static int dyn_dbg(void) {
    static PA_MT_TLS int on = -1;
    if (on < 0) on = getenv("PYADAMAS_DEBUG_DYN") != NULL;
    return on;
}

void pa_dyn_register_arity(const int64_t* tbl) {
    if (!tbl) return;
    if (g_arity_ntables >= PA_DYN_MAX_ARITY_TABLES) return;
    g_arity_tables[g_arity_ntables++] = tbl;
    if (dyn_dbg())
        fprintf(stderr, "[dyn] register arity table #%d funcs=%lld\n", g_arity_ntables,
                (long long)tbl[0]);
}

// Returns positional arity for code, or -1 if unknown.
static int64_t dyn_arity_of_code(int64_t code) {
    if (!code) return -1;
    for (int i = 0; i < g_arity_ntables; ++i) {
        const int64_t* t = g_arity_tables[i];
        int64_t n = t[0];
        for (int64_t k = 0; k < n; ++k) {
            if (t[1 + 2 * k] == code) return t[2 + 2 * k];
        }
    }
    return -1;
}

// Static table layout:
//   registry: [n, (stable_id, names_ptr, fields_ptr) * n]
//   names:    [m, (name_cstr, slot, flags, min_args, max_args, wrapper) * m]
//   fields:   [m, (name_cstr, packed_offset_and_type) * m]
void pa_dyn_register_meta(const int64_t* tbl) {
    if (!tbl) return;
    if (g_dyn_ntables >= PA_DYN_MAX_TABLES) return;
    g_dyn_tables[g_dyn_ntables++] = tbl;
    if (dyn_dbg())
        fprintf(stderr, "[dyn] register table #%d classes=%lld\n", g_dyn_ntables,
                (long long)tbl[0]);
}

static const int64_t* names_of(int64_t stable_id) {
    for (int i = 0; i < g_dyn_ntables; ++i) {
        const int64_t* t = g_dyn_tables[i];
        int64_t n = t[0];
        for (int64_t k = 0; k < n; ++k) {
            if (t[1 + 3 * k] == stable_id) return (const int64_t*)(uintptr_t)t[2 + 3 * k];
        }
    }
    if (dyn_dbg()) fprintf(stderr, "[dyn] names_of id=%lld not found (tables=%d)\n", (long long)stable_id, g_dyn_ntables);
    return NULL;
}

static const int64_t* fields_of(int64_t stable_id) {
    for (int i = 0; i < g_dyn_ntables; ++i) {
        const int64_t* t = g_dyn_tables[i];
        int64_t n = t[0];
        for (int64_t k = 0; k < n; ++k) {
            if (t[1 + 3 * k] == stable_id) return (const int64_t*)(uintptr_t)t[3 + 3 * k];
        }
    }
    return NULL;
}

static const int64_t* find_entry(const int64_t* vt, const char* name) {
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    if (!mro) return NULL;
    int64_t n = mro[0];
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        if (!m) continue;

        const int64_t* tab = names_of(m[7]);
        if (!tab) continue;
        int64_t cnt = tab[0];
        for (int64_t k = 0; k < cnt; ++k) {
            const int64_t* e = tab + 1 + PA_DYN_NAME_STRIDE * k;
            const char* nm = (const char*)(uintptr_t)e[0];
            if (nm && strcmp(nm, name) == 0) return e;
        }
    }
    return NULL;
}

static int64_t slot_in_vtable(const int64_t* vt, const char* name) {
    const int64_t* e = find_entry(vt, name);
    return e ? e[1] : -1;
}

int64_t pa_dyn_slot_in_vtable(int64_t* vt, const char* name) {
    if (!vt || !name) return -1;
    return slot_in_vtable(vt, name);
}

// Per-site monomorphic cache: cache[0] = stable class id, cache[1] = slot.
static int64_t pilot_impl_slot_cached(int64_t* cache, int64_t* vt, const char* name) {
    if (!cache || !vt || !name) return -1;
    const int64_t cid = (vt - 10)[7];
    if (cid != 0 && cache[0] == cid) return cache[1];
    int64_t slot = slot_in_vtable(vt, name);
    if (slot >= 0) {
        cache[0] = cid;
        cache[1] = slot;
    }
    if (dyn_dbg())
        fprintf(stderr, "[dyn] cached %s cid=%lld slot=%lld\n", name, (long long)cid,
                (long long)slot);
    return slot;
}

static void* pilot_impl_fn_cached(int64_t* cache, int64_t* vt, const char* name) {
    int64_t slot = pilot_impl_slot_cached(cache, vt, name);
    if (slot < 0) return NULL;
    return (void*)(uintptr_t)vt[slot];
}

static int64_t* dyn_instance_vt(void* obj, const char* what) {
    if (!obj) dyn_fail("TypeError", "%s: invalid receiver", what);
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE)
        dyn_fail("TypeError", "%s: receiver is not an instance", what);
    int64_t* vt = *(int64_t**)obj;
    if (!vt) dyn_fail("TypeError", "%s: receiver has no vtable", what);
    return vt;
}

typedef int64_t (*DynMethod1)(void*, PyAdamasStr*);
typedef double (*DynMethod1F)(void*, PyAdamasStr*);

static int dyn_dict_hit(void* obj, PyAdamasStr* name, int64_t* out) {
    if (!pa_attr_has(obj, name)) return 0;
    *out = pa_attr_get(obj, name, 0);
    return 1;
}

// Entry flags: bit0 float arg, bit1 float return, bits2..5 unsupported.
static int64_t dyn_call_getattr_entry(void* obj, PyAdamasStr* name_s, const int64_t* e) {
    const int64_t slot = e[1];
    const int64_t flags = e[2];
    const int64_t min_args = e[3];
    const int64_t max_args = e[4];
    const int64_t wrapper = e[5];
    if ((flags & 60) || min_args != 1 || max_args != 1)
        dyn_fail("AttributeError",
                 "dynamic attribute access: unsupported __getattr__ signature; "
                 "declare it as (self, name: str)");
    if (flags & 3) {
        if (!(flags & 2) || !wrapper)
            dyn_fail("AttributeError",
                     "dynamic attribute access: unsupported __getattr__ signature; "
                     "declare it as (self, name: str)");
        int64_t (*w)(void*, int64_t) = (int64_t (*)(void*, int64_t))(uintptr_t)wrapper;
        return w(obj, (int64_t)(uintptr_t)name_s);
    }
    int64_t* vt = *(int64_t**)obj;
    int64_t (*fn)(void*, PyAdamasStr*) =
        (int64_t (*)(void*, PyAdamasStr*))(uintptr_t)vt[slot];
    if (!fn)
        dyn_fail("AttributeError", "dynamic attribute access: missing __getattr__");
    return fn(obj, name_s);
}

// Cache __getattr__/__getattribute__ entries by stable class id (0 = uncached).
#define PA_DYN_DUNDER_CACHE 128
typedef struct {
    int64_t cid;
    int64_t getattr_e;
    int64_t getattribute_e;
} PaDynDunder;
static PA_MT_TLS PaDynDunder g_dunder_cache[PA_DYN_DUNDER_CACHE];

static void dyn_dunders_of(int64_t* vt, const int64_t** ge, const int64_t** go) {
    const int64_t cid = (vt - 10)[7];
    if (cid != 0) {
        PaDynDunder* c = &g_dunder_cache[(uint64_t)kernel_rt_dyn_dunder_slot(cid)];
        if (c->cid == cid) {
            *ge = (const int64_t*)(uintptr_t)c->getattr_e;
            *go = (const int64_t*)(uintptr_t)c->getattribute_e;
            return;
        }
    }
    *ge = find_entry(vt, "__getattr__");
    *go = find_entry(vt, "__getattribute__");
    if (cid != 0) {
        PaDynDunder* c = &g_dunder_cache[(uint64_t)kernel_rt_dyn_dunder_slot(cid)];
        c->cid = cid;
        c->getattr_e = (int64_t)(uintptr_t)*ge;
        c->getattribute_e = (int64_t)(uintptr_t)*go;
    }
}

int64_t pa_dyn_attr_get(void* obj, PyAdamasStr* name_s, int64_t slot) {
    if (!obj || !name_s) dyn_fail("TypeError", "dynamic attribute access: invalid receiver");
    int64_t* vt = dyn_instance_vt(obj, "dynamic attribute access");
    if (slot < 0) dyn_fail("AttributeError", "dynamic attribute access: no __getattr__ slot");
    int64_t v = 0;
    if (dyn_dict_hit(obj, name_s, &v)) {
        pa_rc_inc_unknown(v);   // return owned ref
        return v;
    }
    DynMethod1 fn = (DynMethod1)(uintptr_t)vt[slot];
    if (!fn) dyn_fail("AttributeError", "dynamic attribute access: missing __getattr__");
    return fn(obj, name_s);
}

int64_t pa_dyn_attr_get_f(void* obj, PyAdamasStr* name_s, int64_t slot) {
    if (!obj || !name_s) dyn_fail("TypeError", "dynamic attribute access: invalid receiver");
    int64_t* vt = dyn_instance_vt(obj, "dynamic attribute access");
    if (slot < 0) dyn_fail("AttributeError", "dynamic attribute access: no __getattr__ slot");
    int64_t v = 0;
    double d;
    if (dyn_dict_hit(obj, name_s, &v)) {
        d = pa_any_to_f64(v);
    } else {
        DynMethod1F fn = (DynMethod1F)(uintptr_t)vt[slot];
        if (!fn) dyn_fail("AttributeError", "dynamic attribute access: missing __getattr__");
        d = fn(obj, name_s);
    }
    int64_t bits;
    memcpy(&bits, &d, sizeof bits);
    return bits;
}

// Copy PyAdamasStr (not guaranteed NUL-terminated) into a caller stack buffer.
static const char* dyn_name_cstr(PyAdamasStr* name_s, char* buf) {
    if (!name_s || !name_s->data || !kernel_rt_dyn_name_ok(name_s->len)) return NULL;
    size_t nl = (size_t)name_s->len;
    memcpy(buf, name_s->data, nl);
    buf[nl] = 0;
    return buf;
}

static int64_t* dyn_check_receiver(void* obj) {
    if (!obj) dyn_fail("TypeError", "dynamic attribute access: invalid receiver");
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE)
        dyn_fail("TypeError", "dynamic attribute access: receiver is not an instance");
    int64_t* vt = *(int64_t**)obj;
    if (!vt) dyn_fail("TypeError", "dynamic attribute access: receiver has no vtable");
    return vt;
}

#define PA_DYN_KIND_NORMAL 0
#define PA_DYN_FLAG_KIND_SHIFT 6

// Returns 0 for unsupported method shapes (varargs, defaults, >5 args, non-normal kind).
static int64_t dyn_make_bound_method(void* obj, const int64_t* e, int64_t* vt,
                                     const char* name) {
    const int64_t flags = e[2];
    const int64_t min_args = e[3];
    const int64_t max_args = e[4];
    const int64_t wrapper = e[5];
    const int64_t slot = e[1];
    if (!kernel_rt_dyn_method_shape_ok(flags, min_args, max_args, wrapper ? 1 : 0))
        return 0;
    int64_t impl = wrapper ? wrapper : vt[slot];
    if (!impl) return 0;
    PyAdamasList* self_cell = pa_list_new(1, 1);
    if (!self_cell) dyn_fail("TypeError", "bound method value: out of memory");
    pa_rc_temp(self_cell);
    PyAdamasList* meta = pa_list_new(3, 0);
    if (!meta) dyn_fail("TypeError", "bound method value: out of memory");
    pa_rc_temp(meta);
    pa_rc_inc(obj);
    pa_list_append(self_cell, (int64_t)(uintptr_t)obj, 1);
    pa_list_append(meta, impl, 0);
    pa_list_append(meta, max_args, 0);
    pa_list_append(meta, flags, 0);
    void* clos = pa_closure_new((int64_t)(uintptr_t)pa_dyn_boundm_tramp, 2);
    pa_rc_temp(clos);
    ((int64_t*)clos)[2] = (int64_t)(uintptr_t)self_cell;
    ((int64_t*)clos)[3] = (int64_t)(uintptr_t)meta;
    pa_rc_temp_take(self_cell);
    pa_rc_temp_take(meta);
    pa_rc_temp_take(clos);
    if (dyn_dbg())
        fprintf(stderr, "[dyn] getattr method %s -> bound closure (argc=%lld)\n", name,
                (long long)max_args);
    return (int64_t)(uintptr_t)clos;
}

static int64_t dyn_callable_arity(int64_t cv) {
    const int64_t* clos = (const int64_t*)(uintptr_t)cv;
    const int64_t code = clos[0];
    if (code == (int64_t)(uintptr_t)pa_dyn_boundm_tramp) {
        const PyAdamasList* meta = (const PyAdamasList*)(uintptr_t)clos[3];
        return (meta && meta->len >= 2) ? meta->data[1] : -1;
    }
    return dyn_arity_of_code(code);
}

// High 8 bits hold static field type (0 other, 1 int, 2 float, 3 bool); low 56 bits hold offset.
#define PA_DYN_FIELD_OFF_MASK 0x00FFFFFFFFFFFFFFLL
static int dyn_field_type(int64_t word) {
    return (int)kernel_rt_dyn_field_type(word);
}

// Resolution order: __getattribute__ -> property getter -> instance dict -> fields -> bound method -> __getattr__.
// Returns an owned ref in *out when returning 1.
static int dyn_attr_chain(void* obj, PyAdamasStr* name_s, const char* name,
                          int64_t* out) {
    int64_t* vt = *(int64_t**)obj;
    const int64_t* ge = NULL;
    const int64_t* go = NULL;
    dyn_dunders_of(vt, &ge, &go);
    if (go) {
        *out = dyn_call_getattr_entry(obj, name_s, go);
        return 1;
    }
    const int64_t* me = find_entry(vt, name);
    if (me) {
        if (kernel_rt_dyn_field_kind(me[2]) == 3) {
            int64_t impl = me[5] ? me[5] : vt[me[1]];
            if (!impl) return 0;
            int64_t (*getter)(int64_t) = (int64_t (*)(int64_t))(uintptr_t)impl;
            *out = getter((int64_t)(uintptr_t)obj);
            return 1;
        }
    }
    int64_t dv = 0;
    if (dyn_dict_hit(obj, name_s, &dv)) {
        pa_rc_inc_unknown(dv);
        *out = dv;
        return 1;
    }
    const int64_t* mro = (const int64_t*)(uintptr_t)(vt - 10)[0];
    if (mro) {
        int64_t n = mro[0];
        for (int64_t i = 1; i <= n; ++i) {
            const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
            if (!m) continue;
            const int64_t* ft = fields_of(m[7]);
            if (!ft) continue;
            int64_t cnt = ft[0];
            for (int64_t k = 0; k < cnt; ++k) {
                const char* nm = (const char*)(uintptr_t)ft[1 + 2 * k];
                if (!nm || strcmp(nm, name) != 0) continue;
                const int64_t word = ft[2 + 2 * k];
                const int64_t off = kernel_rt_dyn_field_off(word);
                const int ftype = dyn_field_type(word);
                int64_t v = *(int64_t*)((char*)obj + off);
                if (ftype == 2) {
                    double d;
                    memcpy(&d, &v, sizeof d);
                    v = pa_any_from_f64(d);
                } else if (ftype == 3) {
                    v = pa_dyn_bool(v != 0);
                } else {
                    pa_rc_inc_unknown(v);
                }
                if (dyn_dbg())
                    fprintf(stderr, "[dyn] getattr %s off=%lld -> %lld\n", name,
                            (long long)off, (long long)v);
                *out = v;
                return 1;
            }
        }
    }
    if (me) {
        int64_t bm = dyn_make_bound_method(obj, me, vt, name);
        if (bm) {
            *out = bm;
            return 1;
        }
    }
    if (ge) {
        *out = dyn_call_getattr_entry(obj, name_s, ge);
        return 1;
    }
    return 0;
}

static _Noreturn void dyn_attr_missing(void* obj, const char* name) {
    const char* cn = NULL;
    if (obj) {
        PyAdamasRc* h = (PyAdamasRc*)obj - 1;
        if (rc_index_has(h) && h->kind == PYADAMAS_RC_INSTANCE) {
            int64_t* vt = *(int64_t**)obj;
            if (vt) cn = (const char*)(uintptr_t)(vt - 10)[4];
        }
    }
    if (cn) {
        const char* dot = strrchr(cn, '.');
        if (dot && dot[1]) cn = dot + 1;
    }
    char buf[512];
    if (cn && name)
        snprintf(buf, sizeof buf, "'%s' object has no attribute '%s'", cn, name);
    else
        snprintf(buf, sizeof buf, "object has no attribute '%s'", name ? name : "?");
    dyn_fail("AttributeError", buf);
}

// Returns 1 on hit (*out owned), 0 if kind unsupported, -1 if attribute missing.
static int dyn_native_attr(void* obj, int kind, const char* name, int64_t* out) {
    if (kind != PYADAMAS_RC_OBJ_PATH) return 0;
    PyAdamasPath* p = (PyAdamasPath*)obj;
    if (strcmp(name, "parent") == 0) {
        *out = (int64_t)(uintptr_t)pa_path_parent(p);
        return 1;
    }
    if (strcmp(name, "name") == 0) {
        *out = (int64_t)(uintptr_t)pa_path_name(p);
        return 1;
    }
    if (strcmp(name, "stem") == 0) {
        *out = (int64_t)(uintptr_t)pa_path_stem(p);
        return 1;
    }
    if (strcmp(name, "suffix") == 0) {
        *out = (int64_t)(uintptr_t)pa_path_suffix(p);
        return 1;
    }
    if (strcmp(name, "parts") == 0) {
        *out = (int64_t)(uintptr_t)pa_path_parts(p);
        return 1;
    }
    return -1;
}

static int dyn_heap_kind(void* obj) {
    if (!obj) return -1;
    if ((uint64_t)obj < 65536) return -1;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return -1;
    return (int)h->kind;
}

int64_t pa_dyn_get_attr(void* obj, PyAdamasStr* name_s) {
    char name_buf[256];
    const char* name = dyn_name_cstr(name_s, name_buf);
    if (!obj || !name) dyn_fail("TypeError", "dynamic attribute access: invalid receiver");
    // Single rc-index probe shared by instance validation and native dispatch.
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h))
        dyn_fail("TypeError", "dynamic attribute access: receiver is not an instance");
    if (h->kind != PYADAMAS_RC_INSTANCE) {
        int64_t nv = 0;
        const int nr = dyn_native_attr(obj, (int)h->kind, name, &nv);
        if (nr > 0) return nv;
        if (nr < 0)
            dyn_fail("AttributeError", "'pathlib.Path' object has no attribute '%s'", name);
        dyn_fail("AttributeError",
                 "dynamic attribute '%s' is not supported on this native object yet", name);
    }
    if (!*(int64_t**)obj)
        dyn_fail("TypeError", "dynamic attribute access: receiver has no vtable");
    int64_t v = 0;
    if (dyn_attr_chain(obj, name_s, name, &v)) return v;
    dyn_fail("AttributeError",
             "dynamic attribute '%s' not found (only plain fields/methods are supported "
             "dynamically; add a type annotation or isinstance narrowing)", name);
}

// get_attr_or/need return owned refs (including an extra inc on dflt).
int64_t pa_dyn_get_attr_or(void* obj, PyAdamasStr* name_s, int64_t dflt) {
    char name_buf[256];
    const char* name = dyn_name_cstr(name_s, name_buf);
    if (!name) dyn_fail("TypeError", "getattr(): attribute name must be a string");
    int64_t v = 0;
    if (obj) {
        dyn_check_receiver(obj);
        if (dyn_attr_chain(obj, name_s, name, &v)) return v;
    }
    pa_rc_inc_unknown(dflt);
    return dflt;
}

int64_t pa_dyn_get_attr_need(void* obj, PyAdamasStr* name_s) {
    char name_buf[256];
    const char* name = dyn_name_cstr(name_s, name_buf);
    if (!name) dyn_fail("TypeError", "getattr(): attribute name must be a string");
    int64_t v = 0;
    if (obj) {
        dyn_check_receiver(obj);
        if (dyn_attr_chain(obj, name_s, name, &v)) return v;
    }
    dyn_attr_missing(obj, name);
}

int64_t pa_dyn_has_attr(void* obj, PyAdamasStr* name_s) {
    char name_buf[256];
    const char* name = dyn_name_cstr(name_s, name_buf);
    if (!name) dyn_fail("TypeError", "hasattr(): attribute name must be a string");
    if (!obj) return 0;
    int64_t* vt = dyn_check_receiver(obj);
    const int64_t* ge = NULL;
    const int64_t* go = NULL;
    dyn_dunders_of(vt, &ge, &go);
    if (go) return 1;
    if (pa_attr_has(obj, name_s)) return 1;
    const int64_t* mro = (const int64_t*)(uintptr_t)(vt - 10)[0];
    if (mro) {
        int64_t n = mro[0];
        for (int64_t i = 1; i <= n; ++i) {
            const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
            if (!m) continue;
            const int64_t* ft = fields_of(m[7]);
            if (!ft) continue;
            int64_t cnt = ft[0];
            for (int64_t k = 0; k < cnt; ++k) {
                const char* nm = (const char*)(uintptr_t)ft[1 + 2 * k];
                if (nm && strcmp(nm, name) == 0) return 1;
            }
        }
    }
    if (find_entry(vt, name)) return 1;
    if (ge) return 1;
    return 0;
}

void pa_dyn_set_attr(void* obj, PyAdamasStr* name_s, int64_t value) {
    char name_buf[256];
    const char* name = NULL;
    if (name_s && name_s->data && kernel_rt_dyn_name_ok(name_s->len)) {
        size_t nl = (size_t)name_s->len;
        memcpy(name_buf, name_s->data, nl);
        name_buf[nl] = 0;
        name = name_buf;
    }
    if (!obj || !name) dyn_fail("TypeError", "dynamic attribute write: invalid receiver");
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE)
        dyn_fail("TypeError", "dynamic attribute write: receiver is not an instance");
    int64_t* vt = *(int64_t**)obj;
    if (!vt) dyn_fail("TypeError", "dynamic attribute write: receiver has no vtable");
    char setname[264];
    snprintf(setname, sizeof setname, "@set:%s", name);
    const int64_t* se = find_entry(vt, setname);
    if (se) {
        int64_t impl = se[5] ? se[5] : vt[se[1]];
        if (!impl) dyn_fail("AttributeError", "property '%s' has no setter", name);
        int64_t (*setter)(int64_t, int64_t) = (int64_t (*)(int64_t, int64_t))(uintptr_t)impl;
        setter((int64_t)(uintptr_t)obj, value);
        return;
    }
    const int64_t* pe = find_entry(vt, name);
    if (pe && kernel_rt_dyn_field_kind(pe[2]) == 3)
        dyn_fail("AttributeError", "property '%s' has no setter", name);
    const int64_t* mro = (const int64_t*)(uintptr_t)(vt - 10)[0];
    if (mro) {
        int64_t n = mro[0];
        for (int64_t i = 1; i <= n; ++i) {
            const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
            if (!m) continue;
            const int64_t* ft = fields_of(m[7]);
            if (!ft) continue;
            int64_t cnt = ft[0];
            for (int64_t k = 0; k < cnt; ++k) {
                const char* nm = (const char*)(uintptr_t)ft[1 + 2 * k];
                if (!nm || strcmp(nm, name) != 0) continue;
                const int64_t word = ft[2 + 2 * k];
                const int64_t off = kernel_rt_dyn_field_off(word);
                const int ftype = dyn_field_type(word);
                int64_t* slot = (int64_t*)((char*)obj + off);
                // Convert unknown values to the scalar field representation so
                // CPYFLOAT pointers are never stored into double slots.
                if (ftype == 2) {
                    double d = pa_any_to_f64(value);
                    int64_t bits;
                    memcpy(&bits, &d, sizeof bits);
                    if (*slot != bits) *slot = bits;
                    if (dyn_dbg())
                        fprintf(stderr, "[dyn] setattr %s off=%lld (float)\n", name,
                                (long long)off);
                    return;
                }
                if (ftype == 1) {
                    // Release old slot via unknown path in case it held a BigInt.
                    int64_t iv = pa_any_to_i64(value);
                    int64_t old = *slot;
                    if (old != iv) {
                        *slot = iv;
                        pa_rc_dec_unknown(old);
                    }
                    return;
                }
                if (ftype == 3) {
                    int64_t bv = pa_truth_unknown(value);
                    if (*slot != bv) *slot = bv;
                    return;
                }
                int64_t old = *slot;
                if (old == value) return;
                pa_rc_track(obj);
                pa_rc_inc_unknown(value);
                *slot = value;
                pa_rc_dec_unknown(old);
                pa_gc_write_barrier(value);
                if (dyn_dbg())
                    fprintf(stderr, "[dyn] setattr %s off=%lld\n", name, (long long)off);
                return;
            }
        }
    }
    pa_attr_set(obj, name_s, value);
}

// Only accept heap closures; zero-capture static functions are not in rc_index.
static int dyn_value_is_closure(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_CLOSURE;
}

// Returns 1 if callable (*out owned), 0 if missing, -1 if non-callable.
static int dyn_callable_lookup(void* obj, PyAdamasStr* name_s, int64_t* out) {
    int64_t* vt = *(int64_t**)obj;
    const int64_t* ge = NULL;
    const int64_t* go = NULL;
    dyn_dunders_of(vt, &ge, &go);
    int64_t v = 0;
    int got = 0;
    if (go) {
        v = dyn_call_getattr_entry(obj, name_s, go);
        got = 1;
    } else {
        int64_t dv = 0;
        if (dyn_dict_hit(obj, name_s, &dv)) {
            pa_rc_inc_unknown(dv);
            v = dv;
            got = 1;
        } else if (ge) {
            v = dyn_call_getattr_entry(obj, name_s, ge);
            got = 1;
        }
    }
    if (!got) return 0;
    if (!dyn_value_is_closure(v)) {
        pa_rc_dec_unknown(v);
        return -1;
    }
    *out = v;
    return 1;
}

// Wraps target in a drop-self adapter closure (takes target ownership).
static int64_t dyn_make_adapter(int64_t adapter_code, int64_t target) {
    PyAdamasList* cell = pa_list_new(1, 2);
    pa_rc_temp(cell);
    pa_list_append(cell, target, 2);
    void* clos = pa_closure_new(adapter_code, 1);
    ((int64_t*)clos)[2] = (int64_t)(uintptr_t)cell;
    pa_rc_temp_take(cell);
    return (int64_t)(uintptr_t)clos;
}

static int64_t dyn_path_positional(void* obj, const char* name, int64_t argc);
int64_t pa_dyn_resolve_site(int64_t site, void* obj, PyAdamasStr* name_s, int64_t argc,
                            int64_t adapter_code) {
    char name_buf[256];
    const char* name = NULL;
    if (name_s && name_s->data && kernel_rt_dyn_name_ok(name_s->len)) {
        size_t nl = (size_t)name_s->len;
        memcpy(name_buf, name_s->data, nl);
        name_buf[nl] = 0;
        name = name_buf;
    }
    if (!kernel_rt_dyn_site_ok(site, PA_DYN_MAX_SITES))
        dyn_fail("TypeError", "dynamic method call: too many call sites");
    if (!obj || !name) dyn_fail("TypeError", "dynamic method call: invalid receiver");
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h))
        dyn_fail("TypeError", "dynamic method call: receiver is not an instance");
    if (h->kind != PYADAMAS_RC_INSTANCE) {
        if (h->kind == PYADAMAS_RC_OBJ_PATH)
            return dyn_path_positional(obj, name, argc);
        dyn_fail("TypeError", "dynamic method call: receiver is not an instance");
    }
    int64_t* vt = *(int64_t**)obj;
    if (!vt) dyn_fail("TypeError", "dynamic method call: receiver has no vtable");
    const int64_t cid = (vt - 10)[7];
    PaDynSite* sp = &g_dyn_sites[site];
    if (sp->code0 != 0 && sp->cid0 == cid) {
        if (dyn_dbg()) fprintf(stderr, "[dyn] site %lld hit0 %s\n", (long long)site, name);
        return (int64_t)(uintptr_t)&sp->code0;
    }
    if (sp->code1 != 0 && sp->cid1 == cid) {
        if (dyn_dbg()) fprintf(stderr, "[dyn] site %lld hit1 %s\n", (long long)site, name);
        return (int64_t)(uintptr_t)&sp->code1;
    }
    const int64_t* e = find_entry(vt, name);
    if (!e) {
        int64_t cv = 0;
        int r = dyn_callable_lookup(obj, name_s, &cv);
        if (r > 0) {
            if (adapter_code) {
                const int64_t target_arity = dyn_callable_arity(cv);
                if (target_arity >= 0 && target_arity != argc) {
                    pa_rc_dec_unknown(cv);
                    dyn_fail("TypeError",
                             "dynamic method call: attribute '%s' resolved to a callable "
                             "taking %lld positional argument(s), got %lld",
                             name, (long long)target_arity, (long long)argc);
                }
                pa_rc_temp((void*)(uintptr_t)cv);
                int64_t clos = dyn_make_adapter(adapter_code, cv);
                pa_rc_temp_take((void*)(uintptr_t)cv);
                /* Keep adapter closure on temp stack until statement boundary. */
                pa_rc_temp((void*)(uintptr_t)clos);
                if (dyn_dbg())
                    fprintf(stderr, "[dyn] site %lld fallback->closure %s\n",
                            (long long)site, name);
                return clos;
            }
            pa_rc_dec_unknown(cv);
            dyn_fail("TypeError",
                     "dynamic method call: attribute '%s' resolved to a callable value, "
                     "but this call site has no adapter", name);
        }
        if (r < 0)
            dyn_fail("TypeError",
                     "dynamic method call: attribute '%s' is not callable", name);
        dyn_fail("AttributeError",
                 "dynamic method call: method '%s' not found on receiver class", name);
    }
    const int64_t flags = e[2];
    const int64_t max_args = e[4];
    const int64_t wrapper = e[5];
    if ((flags & 60) || ((flags & 3) && !wrapper)) {
        dyn_fail("TypeError",
                 "dynamic method call: method '%s' has a signature that cannot be called "
                 "dynamically yet; add a type annotation or isinstance narrowing",
                 name);
    }
    if (argc != max_args)
        dyn_fail("TypeError",
                 "dynamic method call: method '%s' expects %lld positional argument(s), got %lld",
                 name, (long long)max_args, (long long)argc);
    int64_t slot = e[1];
    int64_t fn = wrapper ? wrapper : vt[slot];
    if (!fn) dyn_fail("TypeError", "dynamic method call: method '%s' has no implementation", name);
    if (sp->code0 == 0) {
        sp->cid0 = cid;
        sp->code0 = fn;
        sp->env0 = 0;
        if (dyn_dbg())
            fprintf(stderr, "[dyn] site %lld miss->slot0 %s cid=%lld slot=%lld\n",
                    (long long)site, name, (long long)cid, (long long)slot);
        return (int64_t)(uintptr_t)&sp->code0;
    }
    sp->cid1 = cid;
    sp->code1 = fn;
    sp->env1 = 0;
    if (dyn_dbg())
        fprintf(stderr, "[dyn] site %lld miss->slot1 %s cid=%lld slot=%lld\n",
                (long long)site, name, (long long)cid, (long long)slot);
    return (int64_t)(uintptr_t)&sp->code1;
}

// kwnames is 0x1f-delimited; vals holds npos positional args followed by nkw keyword values.
#define DYN_KW_MAX 4

static int64_t dyn_heap_ptr(int64_t v) {
    if (!pa_unknown_is_heap(v)) return 0;
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    return v;
}

static PyAdamasStr* dyn_kw_str(int64_t v, const char* method, const char* param,
                               int allow_none) {
    if (!v) {
        if (allow_none) return NULL;
        dyn_fail("TypeError", "dynamic method call '%s': missing required argument '%s'",
                 method, param);
    }
    const int64_t pv = dyn_heap_ptr(v);
    if (pv) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)pv - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_STR) return (PyAdamasStr*)(uintptr_t)pv;
    }
    dyn_fail("TypeError", "dynamic method call '%s': argument '%s' must be str", method,
             param);
    return NULL;
}

static int dyn_str_is(const PyAdamasStr* s, const char* lit) {
    const size_t n = strlen(lit);
    return s && s->len == (int64_t)n && s->data && memcmp(s->data, lit, n) == 0;
}

static void dyn_check_text_kw(const char* method, PyAdamasStr* enc, PyAdamasStr* errs) {
    if (enc && !(dyn_str_is(enc, "utf-8") || dyn_str_is(enc, "utf8") ||
                 dyn_str_is(enc, "UTF-8"))) {
        dyn_fail("TypeError",
                 "dynamic method call '%s': only encoding=\"utf-8\" is supported "
                 "(pyadamas reads/writes UTF-8 without transcoding)",
                 method);
    }
    if (errs && !(dyn_str_is(errs, "strict") || dyn_str_is(errs, "replace") ||
                  dyn_str_is(errs, "ignore"))) {
        dyn_fail("TypeError",
                 "dynamic method call '%s': errors= must be one of "
                 "'strict'/'replace'/'ignore'",
                 method);
    }
}

static int64_t dyn_kw_bind(const char* method, const char* const* params, int nparams,
                           int64_t npos, const PyAdamasList* vals, int64_t nkw,
                           const char* kwnames, int64_t* out) {
    if (npos > nparams) {
        dyn_fail("TypeError",
                 "dynamic method call '%s' takes at most %d positional argument(s), "
                 "got %lld",
                 method, nparams, (long long)npos);
    }
    int64_t filled = 0;
    for (int64_t i = 0; i < npos; ++i) {
        out[i] = vals->data[i];
        filled |= (int64_t)1 << i;
    }
    const char* p = kwnames;
    int64_t remain = p ? (int64_t)strlen(p) : 0;
    for (int64_t k = 0; k < nkw; ++k) {
        if (!p || remain <= 0)
            dyn_fail("TypeError", "dynamic method call '%s': missing keyword name", method);
        const char* seg = p;
        while (remain > 0 && *p != 0x1f) {
            ++p;
            --remain;
        }
        const size_t seglen = (size_t)(p - seg);
        int idx = -1;
        for (int j = 0; j < nparams; ++j) {
            if (strlen(params[j]) == seglen && memcmp(params[j], seg, seglen) == 0) {
                idx = j;
                break;
            }
        }
        if (idx < 0) {
            char nm[64];
            const size_t nl = seglen < sizeof nm - 1 ? seglen : sizeof nm - 1;
            memcpy(nm, seg, nl);
            nm[nl] = 0;
            dyn_fail("TypeError",
                     "dynamic method call '%s' got an unexpected keyword argument '%s'",
                     method, nm);
        }
        if ((filled >> idx) & 1)
            dyn_fail("TypeError",
                     "dynamic method call '%s' got multiple values for argument '%s'",
                     method, params[idx]);
        out[idx] = vals->data[npos + k];
        filled |= (int64_t)1 << idx;
        if (remain > 0) {
            ++p;
            --remain;
        }
    }
    return filled;
}

static int64_t dyn_path_call_kw(PyAdamasPath* p, const char* method, int64_t npos,
                                PyAdamasList* vals, int64_t nkw, const char* kwnames) {
    static const char* const kMkdirParams[] = {"mode", "parents", "exist_ok"};
    static const char* const kWriteParams[] = {"data", "encoding", "errors"};
    static const char* const kReadParams[] = {"encoding", "errors"};
    if (strcmp(method, "mkdir") == 0) {
        int64_t a[DYN_KW_MAX] = {0, 0, 0, 0};
        const int64_t filled =
            dyn_kw_bind(method, kMkdirParams, 3, npos, vals, nkw, kwnames, a);
        const int64_t mode = (filled & 1) ? pa_any_to_i64(a[0]) : 0777;
        const int64_t parents = (filled & 2) ? pa_truth_unknown(a[1]) : 0;
        const int64_t exist_ok = (filled & 4) ? pa_truth_unknown(a[2]) : 0;
        return pa_path_mkdir(p, mode, parents, exist_ok);
    }
    if (strcmp(method, "write_text") == 0) {
        int64_t a[DYN_KW_MAX] = {0, 0, 0, 0};
        const int64_t filled =
            dyn_kw_bind(method, kWriteParams, 3, npos, vals, nkw, kwnames, a);
        PyAdamasStr* data = dyn_kw_str((filled & 1) ? a[0] : 0, method, "data", 0);
        PyAdamasStr* enc = (filled & 2) ? dyn_kw_str(a[1], method, "encoding", 1) : NULL;
        PyAdamasStr* errs = (filled & 4) ? dyn_kw_str(a[2], method, "errors", 1) : NULL;
        dyn_check_text_kw(method, enc, errs);
        return pa_path_write_text(p, data, enc, errs);
    }
    if (strcmp(method, "read_text") == 0) {
        int64_t a[DYN_KW_MAX] = {0, 0, 0, 0};
        const int64_t filled =
            dyn_kw_bind(method, kReadParams, 2, npos, vals, nkw, kwnames, a);
        PyAdamasStr* enc = (filled & 1) ? dyn_kw_str(a[0], method, "encoding", 1) : NULL;
        PyAdamasStr* errs = (filled & 2) ? dyn_kw_str(a[1], method, "errors", 1) : NULL;
        dyn_check_text_kw(method, enc, errs);
        return (int64_t)(uintptr_t)pa_path_read_text(p, enc, errs);
    }
    dyn_fail("TypeError",
             "dynamic method call: 'pathlib.Path.%s' with keyword arguments is not "
             "supported yet; add a type annotation or isinstance narrowing",
             method);
    return 0;
}

int64_t pa_dyn_call_kw(void* obj, PyAdamasStr* name_s, int64_t npos, int64_t nkw,
                       PyAdamasList* vals, PyAdamasStr* kwnames) {
    char name_buf[256];
    const char* name = dyn_name_cstr(name_s, name_buf);
    if (!obj || !name) dyn_fail("TypeError", "dynamic method call: invalid receiver");
    if (!vals || npos < 0 || nkw < 0 || vals->len != npos + nkw)
        dyn_fail("TypeError", "dynamic method call: invalid argument list");
    char kw_buf[512];
    const char* kw = NULL;
    if (kwnames) {
        if (kwnames->len < 0 || kwnames->len >= (int64_t)(sizeof kw_buf) || !kwnames->data)
            dyn_fail("TypeError", "dynamic method call: invalid keyword name list");
        memcpy(kw_buf, kwnames->data, (size_t)kwnames->len);
        kw_buf[kwnames->len] = 0;
        kw = kw_buf;
    }
    if (nkw > 0 && !kw)
        dyn_fail("TypeError", "dynamic method call: missing keyword names");
    const int kind = dyn_heap_kind(obj);
    if (kind == PYADAMAS_RC_INSTANCE) {
        dyn_fail("TypeError",
                 "dynamic method call '%.128s' with keyword arguments on a user-defined "
                 "class is not supported yet; add a type annotation or isinstance narrowing",
                 name);
    }
    if (kind == PYADAMAS_RC_OBJ_PATH)
        return dyn_path_call_kw((PyAdamasPath*)obj, name, npos, vals, nkw, kw);
    dyn_fail("TypeError",
             "dynamic method call '%s' with keyword arguments: receiver is not a class "
             "instance or a supported native object",
             name);
    return 0;
}

int64_t pa_dyn_lookup_slot(void* obj, const char* name) {
    if (!obj || !name) return -1;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE) return -1;
    int64_t* vt = *(int64_t**)obj;
    if (!vt) return -1;
    int64_t slot = slot_in_vtable(vt, name);
    if (dyn_dbg()) fprintf(stderr, "[dyn] lookup %s -> %lld\n", name, (long long)slot);
    return slot;
}

void* pa_dyn_lookup(void* obj, const char* name) {
    if (!obj || !name) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_INSTANCE) return NULL;
    int64_t* vt = *(int64_t**)obj;
    if (!vt) return NULL;
    int64_t slot = slot_in_vtable(vt, name);
    if (slot < 0) return NULL;
    return (void*)(uintptr_t)vt[slot];
}

int pa_dyn_call_getitem(int64_t obj, int64_t idx, int64_t* out) {
    if (!obj || !pa_unknown_is_heap(obj)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)obj - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_INSTANCE) return 0;
    int64_t* vt = *(int64_t**)(uintptr_t)obj;
    if (!vt) return 0;
    const int64_t* e = find_entry(vt, "__getitem__");
    if (!e) return 0;
    const int64_t flags = e[2];
    const int64_t max_args = e[4];
    const int64_t wrapper = e[5];
    if (max_args != 1 || (flags & 60) || ((flags & 3) && !wrapper)) return 0;
    int64_t impl = wrapper ? wrapper : vt[e[1]];
    if (!impl) return 0;
    int64_t (*fn)(int64_t, int64_t) = (int64_t (*)(int64_t, int64_t))(uintptr_t)impl;
    *out = fn(obj, idx);
    return 1;
}

int pa_dyn_call_float(int64_t obj, double* out) {
    if (!obj || !pa_unknown_is_heap(obj)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)obj - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_INSTANCE) return 0;
    int64_t* vt = *(int64_t**)(uintptr_t)obj;
    if (!vt) return 0;
    const int64_t* e = find_entry(vt, "__float__");
    if (!e) return 0;
    const int64_t flags = e[2];
    const int64_t max_args = e[4];
    const int64_t wrapper = e[5];
    if (max_args != 0 || (flags & 60) || ((flags & 3) && !wrapper)) return 0;
    int64_t impl = wrapper ? wrapper : vt[e[1]];
    if (!impl) return 0;
    int64_t (*fn)(int64_t) = (int64_t (*)(int64_t))(uintptr_t)impl;
    int64_t w = fn(obj);
    if (w == obj) return 0;
    double dv = pa_any_to_f64(w);
    pa_rc_dec_unknown(w);
    *out = dv;
    return 1;
}

// Dispatch positional methods on native Path receivers through the same bound
// trampoline closure used for user methods (captures: [self, method info]).
// Unsupported method names still raise TypeError explicitly.
//
// Implementations are called with self plus up to 5 unknown machine words;
// 0-argument native entries are reused directly, and 1-argument entries that
// require conversion go through thin wrappers below.

static int64_t dyn_path_m_glob(int64_t self, int64_t a0) {
    return (int64_t)(uintptr_t)pa_path_glob(
        (PyAdamasPath*)(uintptr_t)self, dyn_kw_str(a0, "glob", "pattern", 0));
}
static int64_t dyn_path_m_rglob(int64_t self, int64_t a0) {
    return (int64_t)(uintptr_t)pa_path_rglob(
        (PyAdamasPath*)(uintptr_t)self, dyn_kw_str(a0, "rglob", "pattern", 0));
}
static int64_t dyn_path_m_with_suffix(int64_t self, int64_t a0) {
    return (int64_t)(uintptr_t)pa_path_with_suffix(
        (PyAdamasPath*)(uintptr_t)self, dyn_kw_str(a0, "with_suffix", "suffix", 0));
}
static int64_t dyn_path_m_with_name(int64_t self, int64_t a0) {
    return (int64_t)(uintptr_t)pa_path_with_name(
        (PyAdamasPath*)(uintptr_t)self, dyn_kw_str(a0, "with_name", "name", 0));
}
static int64_t dyn_path_m_write_text(int64_t self, int64_t a0) {
    return pa_path_write_text((PyAdamasPath*)(uintptr_t)self,
                              dyn_kw_str(a0, "write_text", "data", 0), NULL, NULL);
}
static int64_t dyn_path_m_relative_to(int64_t self, int64_t a0) {
    PyAdamasStr* s = pa_any_path_str(a0);
    pa_rc_temp(s);
    PyAdamasPath* r = pa_path_relative_to((PyAdamasPath*)(uintptr_t)self, s);
    pa_rc_temp_take(s);
    pa_rc_dec(s);
    return (int64_t)(uintptr_t)r;
}
static int64_t dyn_path_m_read_text0(int64_t self, int64_t a0) {
    (void)a0;
    return (int64_t)(uintptr_t)pa_path_read_text((PyAdamasPath*)(uintptr_t)self, NULL, NULL);
}

typedef int64_t (*PaDynPathFn)(int64_t, int64_t);
typedef struct {
    const char* name;
    int argc;
    PaDynPathFn fn;
} PaDynPathMethod;

static const PaDynPathMethod g_path_methods[] = {
    {"exists", 0, (PaDynPathFn)(uintptr_t)pa_path_exists},
    {"is_file", 0, (PaDynPathFn)(uintptr_t)pa_path_is_file},
    {"is_dir", 0, (PaDynPathFn)(uintptr_t)pa_path_is_dir},
    {"is_absolute", 0, (PaDynPathFn)(uintptr_t)pa_path_is_absolute},
    {"read_bytes", 0, (PaDynPathFn)(uintptr_t)pa_path_read_bytes},
    {"iterdir", 0, (PaDynPathFn)(uintptr_t)pa_path_iterdir},
    {"resolve", 0, (PaDynPathFn)(uintptr_t)pa_path_resolve},
    {"absolute", 0, (PaDynPathFn)(uintptr_t)pa_path_absolute},
    {"touch", 0, (PaDynPathFn)(uintptr_t)pa_path_touch},
    {"read_text", 0, dyn_path_m_read_text0},
    {"glob", 1, dyn_path_m_glob},
    {"rglob", 1, dyn_path_m_rglob},
    {"with_suffix", 1, dyn_path_m_with_suffix},
    {"with_name", 1, dyn_path_m_with_name},
    {"write_text", 1, dyn_path_m_write_text},
    {"relative_to", 1, dyn_path_m_relative_to},
};

static int64_t dyn_make_native_bound(int64_t impl, void* obj, int64_t argc) {
    PyAdamasList* self_cell = pa_list_new(1, 1);
    if (!self_cell) dyn_fail("TypeError", "native bound method: out of memory");
    pa_rc_temp(self_cell);
    PyAdamasList* meta = pa_list_new(3, 0);
    if (!meta) dyn_fail("TypeError", "native bound method: out of memory");
    pa_rc_temp(meta);
    pa_rc_inc(obj);
    pa_list_append(self_cell, (int64_t)(uintptr_t)obj, 1);
    pa_list_append(meta, impl, 0);
    pa_list_append(meta, argc, 0);
    pa_list_append(meta, 0, 0);
    void* clos = pa_closure_new((int64_t)(uintptr_t)pa_dyn_boundm_tramp, 2);
    pa_rc_temp(clos);
    ((int64_t*)clos)[2] = (int64_t)(uintptr_t)self_cell;
    ((int64_t*)clos)[3] = (int64_t)(uintptr_t)meta;
    /* Keep closure on temp stack because pa_dyn_resolve_site borrows it to the call site. */
    pa_rc_temp_take(self_cell);
    pa_rc_temp_take(meta);
    return (int64_t)(uintptr_t)clos;
}

static int64_t dyn_path_positional(void* obj, const char* name, int64_t argc) {
    for (size_t i = 0; i < sizeof g_path_methods / sizeof g_path_methods[0]; ++i) {
        const PaDynPathMethod* m = &g_path_methods[i];
        if (strcmp(m->name, name) != 0) continue;
        if (m->argc != argc) {
            dyn_fail("TypeError",
                     "dynamic method call: 'pathlib.Path.%s' expects %d positional "
                     "argument(s), got %lld",
                     name, m->argc, (long long)argc);
        }
        return dyn_make_native_bound((int64_t)(uintptr_t)m->fn, obj, argc);
    }
    dyn_fail("TypeError",
             "dynamic method call: 'pathlib.Path.%s' is not supported dynamically yet; "
             "add a type annotation or isinstance narrowing",
             name);
    return 0;
}

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

int64_t pa_dyn_slot_cached(int64_t* cache, int64_t* vt, const char* name) {
    if (!cache || !vt || !name) return -1;
    const int64_t cid = (vt - 10)[7];
    if (cid != 0 && cache[0] == cid) return cache[1];
    int64_t slot = slot_in_vtable(vt, name);
    if (slot >= 0) {
        cache[0] = cid;
        cache[1] = slot;
    }
    if (dyn_dbg())
        fprintf(stderr, "[dyn] cached %s cid=%lld slot=%lld\n", name, (long long)cid,
                (long long)slot);
    return slot;
}

void* pa_dyn_fn_cached(int64_t* cache, int64_t* vt, const char* name) {
    int64_t slot = pa_dyn_slot_cached(cache, vt, name);
    if (slot < 0) return NULL;
    return (void*)(uintptr_t)vt[slot];
}

typedef int64_t (*PaDynBoundFn1)(int64_t);
typedef int64_t (*PaDynBoundFn2)(int64_t, int64_t);
typedef int64_t (*PaDynBoundFn3)(int64_t, int64_t, int64_t);
typedef int64_t (*PaDynBoundFn4)(int64_t, int64_t, int64_t, int64_t);
typedef int64_t (*PaDynBoundFn5)(int64_t, int64_t, int64_t, int64_t, int64_t);
typedef int64_t (*PaDynBoundFn6)(int64_t, int64_t, int64_t, int64_t, int64_t, int64_t);

static int64_t dyn_boundm_dispatch(int64_t impl, int64_t self, int64_t argc,
                                   int64_t a0, int64_t a1, int64_t a2, int64_t a3,
                                   int64_t a4) {
    switch (argc) {
        case 0: return ((PaDynBoundFn1)(uintptr_t)impl)(self);
        case 1: return ((PaDynBoundFn2)(uintptr_t)impl)(self, a0);
        case 2: return ((PaDynBoundFn3)(uintptr_t)impl)(self, a0, a1);
        case 3: return ((PaDynBoundFn4)(uintptr_t)impl)(self, a0, a1, a2);
        case 4: return ((PaDynBoundFn5)(uintptr_t)impl)(self, a0, a1, a2, a3);
        default: return ((PaDynBoundFn6)(uintptr_t)impl)(self, a0, a1, a2, a3, a4);
    }
}

#if defined(_WIN32)
/* Win64 passes arg 5 (a4) at 40(%rsp) and arg 6 (env) at 48(%rsp) on entry
   to pa_dyn_boundm_body; forward %r10 (closure env) through a tiny SEH frame
   so the caller does not need stack space for arg 6. */
int64_t pa_dyn_boundm_tramp(int64_t, int64_t, int64_t, int64_t, int64_t, int64_t);
__asm__(
    ".text\n"
    ".globl pa_dyn_boundm_tramp\n"
    "pa_dyn_boundm_tramp:\n"
    "\t.seh_proc pa_dyn_boundm_tramp\n"
    "\tsubq $56, %rsp\n"
    "\t.seh_stackalloc 56\n"
    "\t.seh_endprologue\n"
    "\tmovq 96(%rsp), %rax\n"
    "\tmovq %rax, 32(%rsp)\n"
    "\tmovq %r10, 40(%rsp)\n"
    "\tcall pa_dyn_boundm_body\n"
    "\taddq $56, %rsp\n"
    "\tret\n"
    "\t.seh_endproc\n");
#else
__attribute__((naked)) int64_t pa_dyn_boundm_tramp(int64_t, int64_t, int64_t, int64_t,
                                                   int64_t, int64_t) {
    __asm__ __volatile__("movq %r10, %r9");
    __asm__ __volatile__("jmp pa_dyn_boundm_body");
}
#endif

__attribute__((used)) static int64_t pa_dyn_boundm_body(int64_t a0, int64_t a1, int64_t a2, int64_t a3,
                                  int64_t a4, uintptr_t env) {
    if (!env) dyn_fail("TypeError", "bound method value: missing closure environment");
    int64_t* clos = (int64_t*)env;
    PyAdamasList* self_cell = (PyAdamasList*)(uintptr_t)clos[2];
    PyAdamasList* meta = (PyAdamasList*)(uintptr_t)clos[3];
    const int64_t self = self_cell->data[0];
    const int64_t impl = meta->data[0];
    const int64_t argc = meta->data[1];
    const int64_t mflags = meta->data[2];
    const int64_t want_f64 = pa_dyn_ret_f64;
    if (want_f64) pa_dyn_ret_f64 = 0;
    const int64_t boxret = pa_dyn_boxret;
    if (boxret) pa_dyn_boxret = 0;
    const int64_t argbox = pa_dyn_argbox;
    if (argbox) pa_dyn_argbox = 0;
    int64_t args[5] = {a0, a1, a2, a3, a4};
    int64_t boxes[5];
    int nbox = 0;
    if (!boxret && !want_f64) {
        int64_t argmask = (mflags >> 8) & 0x1F;
        for (int j = 0; j < 5; ++j) {
            if (!((argmask >> j) & 1)) continue;
            int64_t bits = args[j];
            double d;
            memcpy(&d, &bits, sizeof d);
            int64_t box = pa_any_from_f64(d);
            boxes[nbox++] = box;
            args[j] = box;
        }
    }
    int64_t r = dyn_boundm_dispatch(impl, self, argc, args[0], args[1], args[2], args[3],
                                    args[4]);
    for (int j = 0; j < nbox; ++j) pa_rc_dec_unknown(boxes[j]);
    if (want_f64 || (!boxret && (mflags & 2))) {
        double d = pa_any_to_f64(r);
        pa_rc_dec_unknown(r);
        int64_t bits;
        memcpy(&bits, &d, sizeof bits);
        return bits;
    }
    return r;
}
MARK(pa_dyn_attr_get);
MARK(pa_dyn_attr_get_f);
MARK(pa_dyn_fn_cached);
MARK(pa_dyn_slot_cached);
MARK(pa_dyn_call_float);
MARK(pa_dyn_call_getitem);
MARK(pa_dyn_call_kw);
MARK(pa_dyn_get_attr);
MARK(pa_dyn_get_attr_need);
MARK(pa_dyn_get_attr_or);
MARK(pa_dyn_has_attr);
MARK(pa_dyn_lookup);
MARK(pa_dyn_lookup_slot);
MARK(pa_dyn_register_arity);
MARK(pa_dyn_register_meta);
MARK(pa_dyn_resolve_site);
MARK(pa_dyn_set_attr);
MARK(pa_dyn_slot_in_vtable);
