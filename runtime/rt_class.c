#include "rt_internal.h"


/* Instance = [vtable][field0][field1]...; zero-initialized so unset fields are None/0/False.
   Codegen writes the vtable pointer and generates dtor for heap fields. */
void* pa_obj_new(int64_t size, void (*dtor)(void*), void (*release)(void*)) {
    if (size < 8) panic_c("object size too small");
    return rc_alloc(size, dtor, release, PYADAMAS_RC_INSTANCE);
}

/* Value struct: C-layout scalar payload behind RC header (distinct RC kind, no dtor/release). */
void* pa_struct_new(int64_t size) {
    if (size < 1) panic_c("struct size must be positive");
    return rc_alloc(size, NULL, NULL, PYADAMAS_RC_STRUCT);
}

void* pa_struct_copy(void* src, int64_t size) {
    void* dst = pa_struct_new(size);
    memcpy(dst, src, (size_t)size);
    return dst;
}

/* Runtime class check (safe on arbitrary unknown words via registry probe).
   10-word metadata before vtable: MRO table, cid, vtable, own_slots, qualname,
   dict_off, dunder_table, cross-module class id, dtor, gcrel. */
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


/* Unknown-domain dunder dispatch: meta[7] -> [__eq__, __lt__, __hash__, __del__, __str__, __repr__]. */
void* pa_instance_dunder_fn(void* obj, int64_t which) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt || which < 0 || which > 5) return NULL;  /* 3=__del__ 4=__str__ 5=__repr__ */
    const int64_t* tab = (const int64_t*)(uintptr_t)(vt - 10)[6];
    if (!tab) return NULL;
    int64_t slot = tab[which];
    if (slot < 0) return NULL;
    return (void*)(uintptr_t)vt[slot];
}

/* Return owned __repr__ (prefer_repr=1) or __str__/__repr__ (0), or NULL for default <Name object>. */
PyAdamasStr* pa_instance_str(void* obj, int64_t prefer_repr) {
    void* fn = pa_instance_dunder_fn(obj, prefer_repr ? 5 : 4);
    if (fn) return ((PyAdamasStr* (*)(void*))fn)(obj);
    if (!prefer_repr) {
        fn = pa_instance_dunder_fn(obj, 5);
        if (fn) return ((PyAdamasStr* (*)(void*))fn)(obj);
    }
    return NULL;
}

/* Unknown-domain instance truthiness: __bool__, then __len__ != 0, else True. */
int64_t pa_instance_truth(void* obj) {
    void* fn = pa_dyn_lookup(obj, "__bool__");
    if (fn) return ((int64_t (*)(void*))fn)(obj) != 0;
    fn = pa_dyn_lookup(obj, "__len__");
    if (fn) return ((int64_t (*)(void*))fn)(obj) > 0;  /* matches static Cmp Gt 0 */
    return 1;
}

/* Default <Name object> using the final segment of the qualified name. */
PyAdamasStr* pa_instance_default_str(void* obj) {
    const int64_t* vt = inst_vtable(obj);
    const char* cn = vt ? (const char*)(uintptr_t)(vt - 10)[4] : NULL;
    const char* nm = (cn && *cn) ? cn : "object";
    if (cn) {
        const char* dot = strrchr(cn, '.');
        if (dot && dot[1]) nm = dot + 1;
    }
    char buf[192];
    int n = snprintf(buf, sizeof buf, "<%s object>", nm);
    if (n < 0) n = 0;
    if (n >= (int)sizeof buf) n = (int)sizeof buf - 1;
    return str_new(buf, n);
}

/* Return runtime class id (meta[1]), or -1 if not a class instance. */
int64_t pa_obj_class_id(void* obj) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return -1;
    return (vt - 10)[1];   /* meta[1] is cid */
}


/* Cross-module class identity check via FNV-1a 64 hash of qualname (meta[8]). */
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
/* Match cross-module class by qualified name (cids are module-local). */
int64_t pa_is_named_class(void* obj, PyAdamasStr* qualname) {
    if (!qualname) return 0;
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return 0;
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    if (!mro) return 0;
    int64_t n = mro[0];
    for (int64_t i = 1; i <= n; ++i) {
        const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
        const char* cn = m ? (const char*)(uintptr_t)m[4] : NULL;
        if (!cn) continue;
        size_t l = strlen(cn);
        if (l == (size_t)qualname->len &&
            memcmp(cn, qualname->data, l) == 0)
            return 1;
    }
    return 0;
}


static PyAdamasClass* as_class(void* p) {
    if (!p) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (!rc_index_has(h)) return NULL;
    PyAdamasClass* c = (PyAdamasClass*)p;
    return c->magic == PYADAMAS_CLASS_MAGIC ? c : NULL;
}

void class_destroy(void* p) {
    PyAdamasClass* c = (PyAdamasClass*)p;
    if (c->name) pa_rc_dec(c->name);
}

/* Release name string on GC shutdown (indexed leaf strings are not on the GC heap chain). */
void class_gc_release(void* p) {
    PyAdamasClass* c = (PyAdamasClass*)p;
    if (c->name) pa_gc_unref_child(c->name);
}

void* pa_class_new(int64_t cid, int64_t ctor, int64_t* vtable, PyAdamasStr* name) {
    PyAdamasClass* c = (PyAdamasClass*)rc_alloc((int64_t)sizeof(PyAdamasClass),
                                                class_destroy, class_gc_release,
                                                PYADAMAS_RC_OBJ_CLASS);
    c->magic = PYADAMAS_CLASS_MAGIC;
    c->cid = cid;
    c->ctor = ctor;
    c->vtable = vtable;
    c->name = name;  /* takes caller ref */
    return c;
}

int64_t pa_class_cid(void* cls) {
    PyAdamasClass* c = as_class(cls);
    return c ? c->cid : -1;
}

int64_t pa_class_ctor(void* cls) {
    PyAdamasClass* c = as_class(cls);
    return c ? c->ctor : 0;
}

void* pa_class_method(void* cls, int64_t slot) {
    PyAdamasClass* c = as_class(cls);
    if (!c || !c->vtable || slot < 0) return NULL;
    return (void*)(uintptr_t)c->vtable[slot];
}

/* Mapping from class id (cid) to class name.
   @classmethod receivers arrive as either a small integer cid (direct static
   calls) or a heap class-object pointer (dynamic dispatch). Values >= 64KB
   are treated as heap pointers; smaller values index g_cid_names. Entries hold
   an owning reference released by pa_gc_shutdown. */
static PyAdamasStr** g_cid_names = NULL;
static int64_t g_cid_names_cap = 0;

void pa_class_register_name(int64_t cid, PyAdamasStr* name) {
    if (cid < 0 || !name) return;
    if (cid >= g_cid_names_cap) {
        int64_t cap = g_cid_names_cap ? g_cid_names_cap : 8;
        while (cap <= cid) cap <<= 1;
        PyAdamasStr** p = (PyAdamasStr**)realloc(g_cid_names, sizeof(PyAdamasStr*) * (size_t)cap);
        if (!p) return;
        g_cid_names = p;
        for (int64_t i = g_cid_names_cap; i < cap; ++i) g_cid_names[i] = NULL;
        g_cid_names_cap = cap;
    }
    if (!g_cid_names[cid]) {
        pa_rc_inc(name);
        g_cid_names[cid] = name;
    }
}

PyAdamasStr* pa_instance_type_name(int64_t v) {
    if (!v || !pa_unknown_is_heap(v)) return NULL;
    const int64_t* vt = inst_vtable((void*)(uintptr_t)v);
    if (!vt) return NULL;
    const int64_t* meta = vt - 10;
    const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
    if (!mro || mro[0] < 1) return NULL;
    const int64_t* m = (const int64_t*)(uintptr_t)mro[1];
    const char* cn = m ? (const char*)(uintptr_t)m[4] : NULL;
    if (!cn) return NULL;
    const char* dot = strrchr(cn, '.');
    const char* start = dot ? dot + 1 : cn;
    return str_new(start, (int64_t)strlen(start));
}

PyAdamasStr* pa_class_name_any(int64_t v) {
    if (v >= 65536 && pa_unknown_is_heap(v)) return pa_class_name((void*)(uintptr_t)v);
    if (v < 0 || v >= g_cid_names_cap || !g_cid_names[v]) return pa_str_none();
    PyAdamasStr* name = g_cid_names[v];
    const char* p = name->data;
    const char* dot = NULL;
    for (const char* q = p; *q; ++q)
        if (*q == '.') dot = q;
    const char* start = dot ? dot + 1 : p;
    int64_t len = dot ? name->len - (int64_t)(start - p) : name->len;
    return str_new(start, len);
}

void pa_class_names_shutdown(void) {
    if (!g_cid_names) return;
    for (int64_t i = 0; i < g_cid_names_cap; ++i)
        if (g_cid_names[i]) pa_rc_dec(g_cid_names[i]);
    free(g_cid_names);
    g_cid_names = NULL;
    g_cid_names_cap = 0;
}

PyAdamasStr* pa_class_name(void* cls) {
    PyAdamasClass* c = as_class(cls);
    if (!c || !c->name) return pa_str_none();
    /* __name__ returns the last segment of the qualified name. */
    const char* p = c->name->data;
    const char* dot = NULL;
    for (const char* q = p; *q; ++q)
        if (*q == '.') dot = q;
    const char* start = dot ? dot + 1 : p;
    int64_t len = dot ? c->name->len - (int64_t)(start - p) : c->name->len;
    /* Always returns a new owned string. */
    return str_new(start, len);
}

PyAdamasStr* pa_class_repr(void* cls) {
    PyAdamasClass* c = as_class(cls);
    const char* name = c && c->name ? c->name->data : "?";
    int64_t n = c && c->name ? c->name->len : 1;
    /* repr shows short name, except custom exception classes show full qualified name. */
    const char* start = name;
    for (int64_t i = 0; i < n; ++i)
        if (name[i] == '.') start = name + i + 1;
    if (start != name && (pa_exc_is_registered(name) || pa_exc_is_registered(start)))
        start = name;   /* full qualified name */
    n -= (int64_t)(start - name);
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

int64_t pa_isinstance_class(void* obj, void* cls) {
    PyAdamasClass* c = as_class(cls);
    if (!c) {
        /* Compare class name string (e.g. from type(x)). */
        if (pa_is_str(cls)) {
            PyAdamasStr* s = (PyAdamasStr*)cls;
            return pa_is_named_class(obj, s);
        }
        return 0;
    }
    /* Match by qualified name because cids are module-local. */
    if (c->name) return pa_is_named_class(obj, c->name);
    if (c->cid >= 0) return pa_isinstance(obj, c->cid);
    return 0;
}

/* super(): locate first class after `after` in MRO that declares the slot; match by qualname. */
void* pa_super_lookup(void* obj, PyAdamasStr* after_qualname, int64_t slot,
                      PyAdamasStr* name) {
    const int64_t* vt = inst_vtable(obj);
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
            if (after_qualname && cn && strlen(cn) == (size_t)after_qualname->len &&
                memcmp(cn, after_qualname->data, (size_t)after_qualname->len) == 0)
                found = 1;
            continue;
        }
        const int64_t* own = (const int64_t*)(uintptr_t)m[3];
        if (!own) continue;
        int64_t k = own[0];
        for (int64_t j = 1; j <= k; ++j) {
            if (own[j] != slot) continue;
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

int64_t pa_is_exc(void* obj, PyAdamasStr* type) {
    if (!obj || !type) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    /* Match rich exception instances by short class name via exc_is_a when language-gaps gate is active. */
    if (h->kind == PYADAMAS_RC_INSTANCE) {
        const int64_t* vt = *(const int64_t**)obj;
        if (!vt) return 0;
        const int64_t* meta = vt - 10;
        const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
        if (!mro || mro[0] < 1) return 0;
        const int64_t* m = (const int64_t*)(uintptr_t)mro[1];
        const char* cn = m ? (const char*)(uintptr_t)m[4] : NULL;
        if (!cn) return 0;
        const char* base = strrchr(cn, '.');
        base = base ? base + 1 : cn;
        char want[128];
        int64_t n = type->len;
        if (n < 0 || n >= (int64_t)sizeof(want)) return 0;
        memcpy(want, type->data, (size_t)n);
        want[n] = '\0';
        return exc_is_a(pa_exc_is_registered(cn) ? cn : base, want) ? 1 : 0;
    }
    if (h->kind != PYADAMAS_RC_OBJ_EXCVALUE || h->size < (int64_t)sizeof(PyAdamasExcValue)) return 0;
    PyAdamasExcValue* v = (PyAdamasExcValue*)obj;
    if (v->magic != PYADAMAS_EXCVAL_MAGIC) return 0;
    char want[128];
    int64_t n = type->len;
    if (n < 0 || n >= (int64_t)sizeof(want)) return 0;
    memcpy(want, type->data, (size_t)n);
    want[n] = '\0';
    return exc_is_a(v->type, want) ? 1 : 0;
}

int64_t pa_is_seq(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    return h->kind == PYADAMAS_RC_LIST ? 1 : 0;
}

int64_t pa_is_dict(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    return h->kind == PYADAMAS_RC_DICT ? 1 : 0;
}

/* Check unknown word for str/complex after verifying payload kind in RC registry. */
int64_t pa_str_eq_unknown(void* obj, PyAdamasStr* s) {
    if (!obj || !s) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_STR) return 0;
    return pa_str_eq((PyAdamasStr*)obj, s);
}

int64_t pa_complex_eq_unknown(void* obj, PyAdamasComplex* c) {
    if (!obj || !c) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_OBJ_COMPLEX ||
        h->size < (int64_t)sizeof(PyAdamasComplex))
        return 0;
    PyAdamasComplex* x = (PyAdamasComplex*)obj;
    if (x->magic != PYADAMAS_COMPLEX_MAGIC) return 0;
    return pa_complex_eq(x, c);
}

int64_t pa_is_str(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h)) return 0;
    return h->kind == PYADAMAS_RC_STR ? 1 : 0;
}

/* Dynamic attributes: optional dict[str, unknown] slot at meta[6] (vt[-5]), lazily allocated on setattr. */
static void** attr_slot(void* obj) {
    const int64_t* vt = inst_vtable(obj);
    if (!vt) return NULL;
    // 10-word metadata block sits at vt[-10..-1]; dict_off (word 6) is at vt[-5].
    int64_t off = vt[-5];
    if (off <= 0) return NULL;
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

int64_t pa_attr_get(void* obj, PyAdamasStr* name, int64_t dflt) {
    PyAdamasDict* d = attr_dict(obj);
    if (!d || !name) return dflt;
    return pa_dict_get_or(d, (int64_t)(uintptr_t)name, dflt);
}

/* Borrowed dynamic attribute dict for vars() (may be NULL). */
PyAdamasDict* pa_attr_dict_view(void* obj) {
    return attr_dict(obj);
}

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

int64_t pa_is_complex(void* obj) {
    if (!obj) return 0;
    PyAdamasRc* h = (PyAdamasRc*)obj - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_OBJ_COMPLEX ||
        h->size < (int64_t)sizeof(PyAdamasComplex))
        return 0;
    return ((PyAdamasComplex*)obj)->magic == PYADAMAS_COMPLEX_MAGIC ? 1 : 0;
}
