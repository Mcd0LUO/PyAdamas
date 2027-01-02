/* Dynamic tag ownership, Optional conversions, and type predicates closing
   runtime/rt_any_types.c (20/20 exports). */
#include "rt_internal.h"
#include <stdint.h>
#include <string.h>

extern int64_t kernel_rt_any_type_from_kind(int64_t kind, int64_t is_class_obj);
extern int64_t kernel_rt_any_type_from_tag(int64_t tag);
extern int64_t kernel_rt_any_type_is_match(int64_t t, int64_t code);
extern int64_t kernel_rt_dyn_has_ref(int64_t tag, int64_t v);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

/* Tag side-channel globals shared with generated call sites. */
PA_MT_TLS int64_t pa_ptag_in;
PA_MT_TLS int64_t pa_ptag_len;

enum {
    PILOT_TYPE_NONE   = 0,
    PILOT_TYPE_BOOL   = 1,
    PILOT_TYPE_INT    = 2,
    PILOT_TYPE_FLOAT  = 3,
    PILOT_TYPE_STR    = 4,
    PILOT_TYPE_BYTES  = 5,
    PILOT_TYPE_LIST   = 6,
    PILOT_TYPE_DICT   = 7,
    PILOT_TYPE_TUPLE  = 8,
    PILOT_TYPE_SET    = 9,
    PILOT_TYPE_OBJECT = 10,
    PILOT_TYPE_CLASS  = 11,
    PILOT_TYPE_BIG    = 13,
};

static int64_t pilot_dyn_none_slot;
static int64_t pilot_dyn_false_slot;
static int64_t pilot_dyn_true_slot;

static int64_t pilot_dyn_singleton(int64_t* slot, int64_t kind, int64_t payload) {
    if (__builtin_expect(*slot != 0, 1)) return *slot;
    int64_t* p = (int64_t*)rc_alloc_leaf(sizeof(int64_t), NULL, NULL, kind);
    if (!p) panic_c("out of memory");
    *p = payload;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)(uintptr_t)p -
                                              (uint64_t)PYADAMAS_RC_HDR);
    h->rc = PYADAMAS_RC_IMMORTAL;
    *slot = (int64_t)(uintptr_t)p;
    return *slot;
}

int64_t pa_any_load_tag(int64_t v) {
    if (!pa_unknown_is_heap(v)) return PA_TAG_INT;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind == PYADAMAS_RC_CPYFLOAT) return PA_TAG_FBOX;
    if (h->kind == PYADAMAS_RC_STR) return PA_TAG_STR;
    if (h->kind == PYADAMAS_RC_BIGINT) return PA_TAG_BIG;
    return PA_TAG_HEAP;
}
MARK(pa_any_load_tag);

PaDynamic pa_dyn_borrow(int64_t v, int64_t tag) {
    if (tag == PA_TAG_UNK) tag = pa_any_load_tag(v);
    if (tag == PA_TAG_HEAP && v) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
        if (h->kind == PYADAMAS_RC_ANYINT) return (PaDynamic){*(int64_t*)(uintptr_t)v, PA_TAG_INT};
        if (h->kind == PYADAMAS_RC_JSONBOOL) return (PaDynamic){*(int64_t*)(uintptr_t)v, PA_TAG_BOOL};
        if (h->kind == PYADAMAS_RC_JSONNULL) return (PaDynamic){0, PA_TAG_NONE};
    }
    return (PaDynamic){v, tag};
}
MARK(pa_dyn_borrow);

PaDynamic pa_dyn_retain(PaDynamic value) {
    if (kernel_rt_dyn_has_ref(value.tag, value.v)) pa_rc_inc((void*)(uintptr_t)value.v);
    return value;
}
MARK(pa_dyn_retain);

PaDynamic pa_dyn_move(PaDynamic* slot) {
    PaDynamic value = *slot;
    *slot = (PaDynamic){0, PA_TAG_NONE};
    return value;
}
MARK(pa_dyn_move);

void pa_dyn_release(PaDynamic* slot) {
    PaDynamic value = pa_dyn_move(slot);
    if (kernel_rt_dyn_has_ref(value.tag, value.v)) pa_rc_dec((void*)(uintptr_t)value.v);
}
MARK(pa_dyn_release);

int64_t pa_dyn_none(void) {
    return pilot_dyn_singleton(&pilot_dyn_none_slot, PYADAMAS_RC_JSONNULL, 0);
}
MARK(pa_dyn_none);

int64_t pa_dyn_bool(int64_t b) {
    if (b) return pilot_dyn_singleton(&pilot_dyn_true_slot, PYADAMAS_RC_JSONBOOL, 1);
    return pilot_dyn_singleton(&pilot_dyn_false_slot, PYADAMAS_RC_JSONBOOL, 0);
}
MARK(pa_dyn_bool);

int64_t pa_dyn_is_bool(int64_t v, int64_t want) {
    if (pa_nanbox_is_imm(v)) return pa_nanbox_imm_payload(v) == (want ? 2 : 1) ? 1 : 0;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_JSONBOOL) return 0;
    return (*(int64_t*)(uintptr_t)v != 0 ? 1 : 0) == (want ? 1 : 0) ? 1 : 0;
}
MARK(pa_dyn_is_bool);

int64_t pa_dyn_from_optional(int64_t v) {
    return v == 0 ? pa_dyn_none() : v;
}
MARK(pa_dyn_from_optional);

PaAnyPair pa_dyn_from_optional_t(int64_t v, int64_t tag) {
    PaAnyPair r;
    r.v = v == 0 ? pa_dyn_none() : v;
    r.tag = v == 0 ? PA_TAG_HEAP : tag;
    return r;
}
MARK(pa_dyn_from_optional_t);

int64_t pa_any_is_none(int64_t v) {
    if (pa_nanbox_is_imm(v)) return pa_nanbox_imm_payload(v) == 0 ? 1 : 0;
    if (pilot_dyn_none_slot != 0 && v == pilot_dyn_none_slot) return 1;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_JSONNULL ? 1 : 0;
}
MARK(pa_any_is_none);

int64_t pa_dyn_to_optional(int64_t v) {
    if (v == 0) return 0;
    if (pa_nanbox_is_imm(v)) return pa_nanbox_imm_payload(v) == 0 ? 0 : v;
    if (pilot_dyn_none_slot != 0 && v == pilot_dyn_none_slot) return 0;
    return v;
}
MARK(pa_dyn_to_optional);

int64_t pa_dyn_box_optional(int64_t v, int64_t want_bool) {
    if (pa_any_is_none(v)) return pa_dyn_none();
    return want_bool ? pa_dyn_bool(pa_truth_unknown(v)) : pa_any_from_f64(pa_any_to_f64(v));
}
MARK(pa_dyn_box_optional);

int64_t pa_dyn_to_optional_scalar(int64_t v, int64_t want_bool) {
    if (want_bool == 2) return pa_any_is_none(v) ? pa_dyn_none() : pa_any_to_i64(v);
    if (pa_any_is_none(v)) {
        pa_raise_c("TypeError",
                   want_bool
                       ? "cannot convert None to Optional[bool]: False is the static null sentinel; keep the value as object/unknown or use a tagged container"
                       : "cannot convert None to Optional[int]: 0 is the static null sentinel; keep the value as object/unknown or use a tagged container");
        return 0;
    }
    return want_bool ? pa_truth_unknown(v) : pa_any_to_i64(v);
}
MARK(pa_dyn_to_optional_scalar);

double pa_dyn_to_optional_f64(int64_t v) {
    if (pa_any_is_none(v)) {
        pa_raise_c("TypeError",
                   "cannot convert None to Optional[float]: 0.0 is the static null sentinel; keep the value as object/unknown or use a tagged container");
        return 0.0;
    }
    return pa_any_to_f64(v);
}
MARK(pa_dyn_to_optional_f64);

static inline int64_t pilot_is_tagged_none(int64_t v) {
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_JSONNULL;
}

int64_t pa_dyn_optional_container_guard(int64_t container, int64_t is_dict,
                                        int64_t check_keys, int64_t check_values) {
    if (container == 0) return 0;
    if (is_dict) {
        PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)container;
        if (d->len <= 0 || d->entries == NULL) return 0;
        if ((check_values && d->val_own != 0) || (check_keys && d->key_own != 0)) {
            for (int64_t i = 0; i < d->nent; ++i) {
                PyAdamasDictEntry* e = &d->entries[i];
                if (e->hash == 0) continue;
                if (check_keys && d->key_own != 0 && pilot_is_tagged_none(e->key)) {
                    pa_raise_c("TypeError",
                        "cannot convert a tagged dynamic None in a container key to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements");
                    return 0;
                }
                if (check_values && d->val_own != 0 && pilot_is_tagged_none(e->val)) {
                    pa_raise_c("TypeError",
                        "cannot convert a tagged dynamic None in a container value to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements");
                    return 0;
                }
            }
        }
        return 0;
    }
    PyAdamasList* l = (PyAdamasList*)(uintptr_t)container;
    if (l->len <= 0 || l->data == NULL || l->elem_kind == 0 || l->elem_kind == 4 || !check_values)
        return 0;
    for (int64_t i = 0; i < l->len; ++i) {
        if (pilot_is_tagged_none(l->data[i])) {
            pa_raise_c("TypeError",
                "cannot convert a tagged dynamic None in a container element to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep list[object]/list[unknown] or explicitly validate and convert elements");
            return 0;
        }
    }
    return 0;
}
MARK(pa_dyn_optional_container_guard);

int64_t pa_dyn_to_optional_str(int64_t v) {
    if (pa_any_is_none(v)) return 0;
    if (!pa_any_is_str(v)) {
        pa_raise_c("TypeError", "expected str or None when converting to Optional[str]");
        return 0;
    }
    return v;
}
MARK(pa_dyn_to_optional_str);

static inline int64_t pilot_type_from_heap(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    int64_t is_cls = 0;
    if (h->kind == PYADAMAS_RC_OBJ_CLASS && h->size >= (int64_t)sizeof(PyAdamasClass)) {
        is_cls = (((PyAdamasClass*)(uintptr_t)v)->magic == PYADAMAS_CLASS_MAGIC) ? 1 : 0;
    }
    return kernel_rt_any_type_from_kind((int64_t)h->kind, is_cls);
}

int64_t pa_any_type(int64_t v, int64_t tag) {
    int64_t direct = kernel_rt_any_type_from_tag(tag);
    if (direct >= 0) return direct;
    if (tag == PA_TAG_HEAP) return pilot_type_from_heap(v);
    if (pa_nanbox_is_imm(v))
        return pa_nanbox_imm_payload(v) == 0 ? PILOT_TYPE_NONE : PILOT_TYPE_BOOL;
    if (!pa_unknown_is_heap(v)) return PILOT_TYPE_INT;
    return pilot_type_from_heap(v);
}
MARK(pa_any_type);

PyAdamasStr* pa_any_type_name(int64_t v) {
    if (v >= 65536 && pa_unknown_is_heap(v) && pa_is_slice((void*)(uintptr_t)v))
        return str_new("slice", 5);
    int64_t t = pa_any_type(v, PA_TAG_UNK);
    if (t == PILOT_TYPE_CLASS) return pa_class_name_any(v);
    if (t == PILOT_TYPE_OBJECT) {
        PyAdamasStr* nm = pa_instance_type_name(v);
        return nm ? nm : str_new("object", 6);
    }
    const char* n = "object";
    switch (t) {
        case PILOT_TYPE_NONE: n = "NoneType"; break;
        case PILOT_TYPE_BOOL: n = "bool"; break;
        case PILOT_TYPE_INT: n = "int"; break;
        case PILOT_TYPE_FLOAT: n = "float"; break;
        case PILOT_TYPE_STR: n = "str"; break;
        case PILOT_TYPE_BYTES: n = "bytes"; break;
        case PILOT_TYPE_LIST: n = "list"; break;
        case PILOT_TYPE_DICT: n = "dict"; break;
        case PILOT_TYPE_TUPLE: n = "tuple"; break;
        case PILOT_TYPE_SET: n = "set"; break;
        case PILOT_TYPE_BIG: n = "int"; break;
        default: n = "object"; break;
    }
    return str_new(n, (int64_t)strlen(n));
}
MARK(pa_any_type_name);

int64_t pa_any_type_is(int64_t v, int64_t tag, int64_t code) {
    if (code == PILOT_TYPE_OBJECT) return 1;
    int64_t t;
    if (tag == PA_TAG_UNK) {
        if (pa_nanbox_is_imm(v))
            t = pa_nanbox_imm_payload(v) == 0 ? PILOT_TYPE_NONE : PILOT_TYPE_BOOL;
        else if (pa_nanbox_is_int(v) || !pa_unknown_is_heap(v))
            t = PILOT_TYPE_INT;
        else
            t = pilot_type_from_heap(v);
    } else {
        t = pa_any_type(v, tag);
    }
    return kernel_rt_any_type_is_match(t, code);
}
MARK(pa_any_type_is);
