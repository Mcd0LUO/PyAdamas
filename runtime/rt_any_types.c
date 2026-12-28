// Dynamic tag ownership, Optional conversions and runtime type predicates.
#include "rt_internal.h"

/* Side-channel for unknown parameter tags across calls; callees consume and
   clear both fields and ignore them on length mismatch. */
PA_MT_TLS int64_t pa_ptag_in;
PA_MT_TLS int64_t pa_ptag_len;

int64_t pa_any_load_tag(int64_t v) {
    if (!pa_unknown_is_heap(v)) return PA_TAG_INT;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind == PYADAMAS_RC_CPYFLOAT) return PA_TAG_FBOX;
    if (h->kind == PYADAMAS_RC_STR) return PA_TAG_STR;
    if (h->kind == PYADAMAS_RC_BIGINT) return PA_TAG_BIG;
    return PA_TAG_HEAP;
}

/* Only the legacy boundary probes untyped words. A known tag is authoritative. */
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

static int dyn_has_reference(PaDynamic value) {
    switch (value.tag) {
        case PA_TAG_FBOX: case PA_TAG_STR: case PA_TAG_HEAP: case PA_TAG_TUPLE:
        case PA_TAG_SET: case PA_TAG_BYTES: case PA_TAG_CLASS: case PA_TAG_BIG:
            return value.v != 0;
        default: return 0;
    }
}

PaDynamic pa_dyn_retain(PaDynamic value) {
    if (dyn_has_reference(value)) pa_rc_inc((void*)(uintptr_t)value.v);
    return value;
}

PaDynamic pa_dyn_move(PaDynamic* slot) {
    PaDynamic value = *slot;
    *slot = (PaDynamic){0, PA_TAG_NONE};
    return value;
}

void pa_dyn_release(PaDynamic* slot) {
    PaDynamic value = pa_dyn_move(slot);
    if (dyn_has_reference(value)) pa_rc_dec((void*)(uintptr_t)value.v);
}

static int64_t pa_dyn_none_slot;
static int64_t pa_dyn_false_slot;
static int64_t pa_dyn_true_slot;

static int64_t dyn_singleton(int64_t* slot, int64_t kind, int64_t payload) {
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

int64_t pa_dyn_none(void) {
    return dyn_singleton(&pa_dyn_none_slot, PYADAMAS_RC_JSONNULL, 0);
}

int64_t pa_dyn_bool(int64_t b) {
    if (b) return dyn_singleton(&pa_dyn_true_slot, PYADAMAS_RC_JSONBOOL, 1);
    return dyn_singleton(&pa_dyn_false_slot, PYADAMAS_RC_JSONBOOL, 0);
}

int64_t pa_dyn_is_bool(int64_t v, int64_t want) {
    if (pa_nanbox_is_imm(v)) return pa_nanbox_imm_payload(v) == (want ? 2 : 1) ? 1 : 0;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_JSONBOOL) return 0;
    return (*(int64_t*)(uintptr_t)v != 0 ? 1 : 0) == (want ? 1 : 0) ? 1 : 0;
}

int64_t pa_dyn_from_optional(int64_t v) {
    return v == 0 ? pa_dyn_none() : v;
}

/* Tag-preserving variant for type-tagged builds: static -> unknown passes
   tuple/set/bytes/class tags through (their heap headers share LIST/DICT/STR
   kinds). Returns {value, tag}; a null static pointer becomes the canonical
   None singleton with HEAP tag so pa_dyn_borrow normalizes it to NONE. */
PaAnyPair pa_dyn_from_optional_t(int64_t v, int64_t tag) {
    PaAnyPair r;
    r.v = v == 0 ? pa_dyn_none() : v;
    r.tag = v == 0 ? PA_TAG_HEAP : tag;
    return r;
}

int64_t pa_dyn_to_optional(int64_t v) {
    return pa_any_is_none(v) ? 0 : v;
}

/* The caller takes one share. Singleton values need no retain. */
int64_t pa_dyn_box_optional(int64_t v, int64_t want_bool) {
    if (pa_any_is_none(v)) return pa_dyn_none();
    return want_bool ? pa_dyn_bool(pa_truth_unknown(v)) : pa_any_from_f64(pa_any_to_f64(v));
}

/* Legacy scalar entry points remain linkable by previously generated code. */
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

double pa_dyn_to_optional_f64(int64_t v) {
    if (pa_any_is_none(v)) {
        pa_raise_c("TypeError",
                   "cannot convert None to Optional[float]: 0.0 is the static null sentinel; keep the value as object/unknown or use a tagged container");
        return 0.0;
    }
    return pa_any_to_f64(v);
}

static int64_t pa_dyn_is_tagged_none(int64_t v) {
    PyAdamasRc* h;
    if (!pa_unknown_is_heap(v)) return 0;
    h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_JSONNULL;
}

/* Reject tagged None boxes before converting containers into numeric Optional
   slots whose static empty sentinel collides with 0/False/0.0. */
int64_t pa_dyn_optional_container_guard(
        int64_t container, int64_t is_dict,
        int64_t check_keys, int64_t check_values) {
    if (container == 0) return 0;
    if (is_dict) {
        PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)container;
        if (d->len <= 0 || d->entries == NULL) return 0;
        if ((check_values && d->val_own != 0) ||
            (check_keys && d->key_own != 0)) {
            int64_t i;
            for (i = 0; i < d->nent; ++i) {
                PyAdamasDictEntry* e = &d->entries[i];
                if (e->hash == 0) continue;
                if (check_keys && d->key_own != 0 &&
                    pa_dyn_is_tagged_none(e->key)) {
                    pa_raise_c("TypeError",
                        "cannot convert a tagged dynamic None in a container key to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements");
                    return 0;
                }
                if (check_values && d->val_own != 0 &&
                    pa_dyn_is_tagged_none(e->val)) {
                    pa_raise_c("TypeError",
                        "cannot convert a tagged dynamic None in a container value to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements");
                    return 0;
                }
            }
        }
        return 0;
    }

    PyAdamasList* l = (PyAdamasList*)(uintptr_t)container;
    if (l->len <= 0 || l->data == NULL) return 0;
    if (l->elem_kind == 0 || l->elem_kind == 4) return 0;
    if (!check_values) return 0;
    int64_t i;
    for (i = 0; i < l->len; ++i) {
        if (pa_dyn_is_tagged_none(l->data[i])) {
            pa_raise_c("TypeError",
                "cannot convert a tagged dynamic None in a container element to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep list[object]/list[unknown] or explicitly validate and convert elements");
            return 0;
        }
    }
    return 0;
}

/* Only None and str may enter Optional[str]; integer 0 must not masquerade as NULL. */
int64_t pa_dyn_to_optional_str(int64_t v) {
    if (pa_any_is_none(v)) return 0;
    if (!pa_any_is_str(v)) {
        pa_raise_c("TypeError", "expected str or None when converting to Optional[str]");
        return 0;
    }
    return v;
}

int64_t pa_any_is_none(int64_t v) {
    if (pa_nanbox_is_imm(v)) return pa_nanbox_imm_payload(v) == 0 ? 1 : 0;
    if (pa_dyn_none_slot != 0 && v == pa_dyn_none_slot) return 1;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_JSONNULL ? 1 : 0;
}

/* Runtime type codes and isinstance predicates.
   - Exact tags (NONE/BOOL/FBOX/STR/BYTES/TUPLE/SET/CLASS) resolve directly.
   - tag==HEAP inspects the object header kind.
   - tag==UNK runs the heap probe first, then inspects header kind.
   Known boundary: untagged heap values loaded from containers/fields share
   header kinds (tuple/list -> LIST, set/dict -> DICT, bytes/ASCII str -> STR);
   untagged non-heap values report INT. */
enum {
    PA_TYPE_NONE   = 0,
    PA_TYPE_BOOL   = 1,
    PA_TYPE_INT    = 2,
    PA_TYPE_FLOAT  = 3,
    PA_TYPE_STR    = 4,
    PA_TYPE_BYTES  = 5,
    PA_TYPE_LIST   = 6,
    PA_TYPE_DICT   = 7,
    PA_TYPE_TUPLE  = 8,
    PA_TYPE_SET    = 9,
    PA_TYPE_OBJECT = 10,
    PA_TYPE_CLASS  = 11,
    PA_TYPE_OTHER  = 12,
    PA_TYPE_BIG    = 13,
};

static int64_t any_type_from_heap(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_STR: return PA_TYPE_STR;
        case PYADAMAS_RC_LIST: return PA_TYPE_LIST;
        case PYADAMAS_RC_DICT: return PA_TYPE_DICT;
        case PYADAMAS_RC_CPYFLOAT: return PA_TYPE_FLOAT;
        case PYADAMAS_RC_BIGINT: return PA_TYPE_BIG;
        case PYADAMAS_RC_OBJ_DATETIME: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TIMEDELTA: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_PATH: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_DEQUE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_FILE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_AWAIT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TIMEOUT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_COMPLEX: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_EXCVALUE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TB: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_RANDOM: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_MATCH: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_REGEX: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_PROC: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_POPEN: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_EVENT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_LOCK: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_QUEUE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TASKGROUP: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TEMPLATE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_INTERP: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_VT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_CHAN: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_SEM: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_INSTANCE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_JSONNULL: return PA_TYPE_NONE;
        case PYADAMAS_RC_JSONBOOL: return PA_TYPE_BOOL;
        case PYADAMAS_RC_ANYINT: return PA_TYPE_INT;
        case PYADAMAS_RC_OBJ_GEN:
            return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_CLASS: {
            /* Only payloads matching PYADAMAS_CLASS_MAGIC are class objects. */
            if (h->size >= (int64_t)sizeof(PyAdamasClass)) {
                PyAdamasClass* c = (PyAdamasClass*)(uintptr_t)v;
                if (c->magic == PYADAMAS_CLASS_MAGIC) return PA_TYPE_CLASS;
            }
            return PA_TYPE_OBJECT;
        }
        default: return PA_TYPE_OBJECT;
    }
}

int64_t pa_any_type(int64_t v, int64_t tag) {
    switch (tag) {
        case PA_TAG_NONE: return PA_TYPE_NONE;
        case PA_TAG_BOOL: return PA_TYPE_BOOL;
        case PA_TAG_INT: return PA_TYPE_INT;
        case PA_TAG_FRAW: case PA_TAG_FBOX: return PA_TYPE_FLOAT;
        case PA_TAG_STR: return PA_TYPE_STR;
        case PA_TAG_BYTES: return PA_TYPE_BYTES;
        case PA_TAG_TUPLE: return PA_TYPE_TUPLE;
        case PA_TAG_SET: return PA_TYPE_SET;
        case PA_TAG_CLASS: return PA_TYPE_CLASS;
        case PA_TAG_BIG: return PA_TYPE_BIG;
        case PA_TAG_HEAP: return any_type_from_heap(v);
        default: /* PA_TAG_UNK */
            if (pa_nanbox_is_imm(v))
                return pa_nanbox_imm_payload(v) == 0 ? PA_TYPE_NONE : PA_TYPE_BOOL;
            if (!pa_unknown_is_heap(v)) return PA_TYPE_INT;
            return any_type_from_heap(v);
    }
}

PyAdamasStr* pa_any_type_name(int64_t v) {
    if (v >= 65536 && pa_unknown_is_heap(v) && pa_is_slice((void*)(uintptr_t)v))
        return str_new("slice", 5);
    int64_t t = pa_any_type(v, PA_TAG_UNK);
    if (t == PA_TYPE_CLASS) return pa_class_name_any(v);
    if (t == PA_TYPE_OBJECT) {
        PyAdamasStr* nm = pa_instance_type_name(v);
        if (nm) return nm;
        return str_new("object", 6);
    }
    const char* n = "object";
    switch (t) {
        case PA_TYPE_NONE: n = "NoneType"; break;
        case PA_TYPE_BOOL: n = "bool"; break;
        case PA_TYPE_INT: n = "int"; break;
        case PA_TYPE_FLOAT: n = "float"; break;
        case PA_TYPE_STR: n = "str"; break;
        case PA_TYPE_BYTES: n = "bytes"; break;
        case PA_TYPE_LIST: n = "list"; break;
        case PA_TYPE_DICT: n = "dict"; break;
        case PA_TYPE_TUPLE: n = "tuple"; break;
        case PA_TYPE_SET: n = "set"; break;
        case PA_TYPE_BIG: n = "int"; break;
        default: n = "object"; break;
    }
    return str_new(n, (int64_t)strlen(n));
}

int64_t pa_any_type_is(int64_t v, int64_t tag, int64_t code) {
    if (code == PA_TYPE_OBJECT) return 1;
    int64_t t;
    if (tag == PA_TAG_UNK) {
        if (pa_nanbox_is_imm(v))
            t = pa_nanbox_imm_payload(v) == 0 ? PA_TYPE_NONE : PA_TYPE_BOOL;
        else if (pa_nanbox_is_int(v)) t = PA_TYPE_INT;
        else if (!pa_unknown_is_heap(v)) t = PA_TYPE_INT;
        else t = any_type_from_heap(v);
    } else {
        t = pa_any_type(v, tag);
    }
    if (code == PA_TYPE_INT) return t == PA_TYPE_INT || t == PA_TYPE_BOOL || t == PA_TYPE_BIG;
    return t == code ? 1 : 0;
}
