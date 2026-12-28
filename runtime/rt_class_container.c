// Iteration, indexing and membership for dynamically typed containers.
#include "rt_internal.h"

/* Materialize unknown iterable into an owned list[unknown] (zero-copy +1 for list/tuple,
   code points for str, keys for dict/set). Bytes share str representation. */
PyAdamasList* pa_any_iter_list(int64_t v) {
    if (!pa_unknown_is_heap(v)) {
        if (v == 0) pa_raise_c("TypeError", "'NoneType' object is not iterable");
        pa_raise_c("TypeError", "'int' object is not iterable");
    }
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_LIST:
            pa_rc_inc((void*)(uintptr_t)v);
            return (PyAdamasList*)(uintptr_t)v;
        case PYADAMAS_RC_STR:
            return pa_str_to_list((PyAdamasStr*)(uintptr_t)v);
        case PYADAMAS_RC_DICT:
            return pa_dict_keys((PyAdamasDict*)(uintptr_t)v);
        case PYADAMAS_RC_OBJ_GEN:
            return pa_builtin_iter_list((void*)(uintptr_t)v);
        /* Dynamic JSON null/bool boxes are not iterable. */
        case PYADAMAS_RC_JSONNULL:
            pa_raise_c("TypeError", "'NoneType' object is not iterable");
            return NULL;
        case PYADAMAS_RC_JSONBOOL:
            pa_raise_c("TypeError", "'bool' object is not iterable");
            return NULL;
        case PYADAMAS_RC_ANYINT:
            pa_raise_c("TypeError", "'int' object is not iterable");
            return NULL;
        default:
            pa_raise_c("TypeError", "object is not iterable");
            return NULL;
    }
}


/* Dynamic subscript load: probe heap kind (list/tuple/dict/str), return owned ref.
   Words < 65536 raise TypeError; untracked scalar tuples fall back to raw list layout. */
int64_t pa_any_index(int64_t v, int64_t i) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST: {
                PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
                int64_t e = pa_list_get(l, i);
                /* Box unboxed doubles from list[float] into CPYFLOAT when crossing into unknown domain. */
                if (l->elem_kind == 4) {
                    double d;
                    memcpy(&d, &e, sizeof d);
                    return pa_any_from_f64(d);
                }
                pa_rc_inc_unknown(e);
                return e;
            }
            case PYADAMAS_RC_DICT: {
                int64_t e = pa_dict_get_numeric((PyAdamasDict*)(uintptr_t)v, i);
                pa_rc_inc_unknown(e);
                return e;
            }
            case PYADAMAS_RC_STR:
                return (int64_t)(uintptr_t)pa_str_char_at((PyAdamasStr*)(uintptr_t)v, i);
            case PYADAMAS_RC_JSONNULL:
                pa_raise_c("TypeError", "'NoneType' object is not subscriptable");
                return 0;
            case PYADAMAS_RC_JSONBOOL:
                pa_raise_c("TypeError", "'bool' object is not subscriptable");
                return 0;
            case PYADAMAS_RC_ANYINT:
                pa_raise_c("TypeError", "'int' object is not subscriptable");
                return 0;
            case PYADAMAS_RC_INSTANCE: {
                int64_t out = 0;
                if (pa_dyn_call_getitem(v, i, &out)) return out;
                pa_raise_c("TypeError", "object is not subscriptable");
                return 0;
            }
            default:
                pa_raise_c("TypeError", "object is not subscriptable");
                return 0;
        }
    }
    /* Non-heap probe: words < 65536 are int/None/bool (TypeError); larger words may be
       untracked kind-0 scalar tuples and fall back to PyAdamasList layout. */
    if (v == 0) pa_raise_c("TypeError", "'NoneType' object is not subscriptable");
    if (v < 65536) pa_raise_c("TypeError", "'int' object is not subscriptable");
    int64_t e = pa_list_get((PyAdamasList*)(uintptr_t)v, i);
    pa_rc_inc_unknown(e);
    return e;
}


/* Dynamic len(unknown): probe heap kind (list/tuple/dict/str/range); words < 65536 raise TypeError. */
int64_t pa_any_len(int64_t v) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST:
                return ((PyAdamasList*)(uintptr_t)v)->len;
            case PYADAMAS_RC_DICT:
                /* PyAdamasDict.len is also at offset 0. */
                return ((PyAdamasDict*)(uintptr_t)v)->len;
            case PYADAMAS_RC_STR:
                /* Use pub (+0, code-point count), not byte length (+8), matching static IrOp::Len. */
                return ((PyAdamasStr*)(uintptr_t)v)->pub;
            case PYADAMAS_RC_RANGE:
                return pa_range_len((PyAdamasRange*)(uintptr_t)v);
            case PYADAMAS_RC_JSONNULL:
                pa_raise_c("TypeError", "object of type 'NoneType' has no len()");
                return 0;
            case PYADAMAS_RC_JSONBOOL:
                pa_raise_c("TypeError", "object of type 'bool' has no len()");
                return 0;
            case PYADAMAS_RC_ANYINT:
                pa_raise_c("TypeError", "object of type 'int' has no len()");
                return 0;
            default:
                /* Reject other heap kinds without a direct length contract. */
                pa_raise_c("TypeError", "object has no len()");
                return 0;
        }
    }
    if (v == 0) pa_raise_c("TypeError", "object of type 'NoneType' has no len()");
    if (v < 65536) pa_raise_c("TypeError", "object of type 'int' has no len()");
    return ((PyAdamasList*)(uintptr_t)v)->len;
}

/* Dynamic `in` check matching CPython semantics (str needle for str, keys for dict/set,
   values for list/tuple, ints for range); other types raise TypeError. */
int64_t pa_any_contains(int64_t hay, int64_t needle) {
    if (pa_unknown_is_heap(hay)) {
        PyAdamasRc* h =
            (PyAdamasRc*)(uintptr_t)((uint64_t)hay - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST:
                /* kind 3 (unknown): compare via list_value_eq */
                return pa_list_contains((PyAdamasList*)(uintptr_t)hay, needle, 3);
            case PYADAMAS_RC_DICT: {
                PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)hay;
                if (d->key_kind == 1) {
                    /* Static str key domain: reject non-str needles instead of hashing arbitrary words. */
                    if (pa_unknown_is_heap(needle) &&
                        ((PyAdamasRc*)(uintptr_t)((uint64_t)needle -
                                                  (uint64_t)PYADAMAS_RC_HDR))->kind ==
                            PYADAMAS_RC_STR)
                        return pa_dict_contains_str(d, needle);
                    return 0;
                }
                return pa_dict_contains_numeric(d, needle);
            }
            case PYADAMAS_RC_STR:
                if (!pa_unknown_is_heap(needle) ||
                    ((PyAdamasRc*)(uintptr_t)((uint64_t)needle -
                                              (uint64_t)PYADAMAS_RC_HDR))->kind !=
                        PYADAMAS_RC_STR)
                    pa_raise_c("TypeError",
                               "'in <str>' requires a string as left operand");
                return pa_str_contains((PyAdamasStr*)(uintptr_t)hay,
                                       (PyAdamasStr*)(uintptr_t)needle);
            case PYADAMAS_RC_RANGE:
                if (pa_unknown_is_heap(needle))
                    pa_raise_c("TypeError",
                               "'in <range>' requires an integer as left operand");
                return pa_range_contains((PyAdamasRange*)(uintptr_t)hay, needle);
            case PYADAMAS_RC_JSONNULL:
                pa_raise_c("TypeError", "argument of type 'NoneType' is not iterable");
                return 0;
            case PYADAMAS_RC_JSONBOOL:
                pa_raise_c("TypeError", "argument of type 'bool' is not iterable");
                return 0;
            case PYADAMAS_RC_ANYINT:
                pa_raise_c("TypeError", "argument of type 'int' is not iterable");
                return 0;
            default:
                pa_raise_c("TypeError", "argument is not a container");
                return 0;
        }
    }
    /* Non-heap: small ints/None raise TypeError; untracked scalar tuples fall back to list layout. */
    if (hay == 0) pa_raise_c("TypeError", "argument of type 'NoneType' is not iterable");
    if (hay < 65536) pa_raise_c("TypeError", "argument of type 'int' is not iterable");
    return pa_list_contains((PyAdamasList*)(uintptr_t)hay, needle, 3);
}

/* Dynamic subscript store/delete: probe heap kind (list/dict); tuple rejection is emitted
   statically where known because tuple and list share RC_LIST. */
int64_t pa_any_setindex(int64_t v, int64_t k, int64_t val) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST: {
                PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
                int64_t i = k;
                if (i < 0) i += l->len;
                if (i < 0 || i >= l->len)
                    pa_raise_c("IndexError", "list assignment index out of range");
                /* Preserve elem_kind 4 (unboxed doubles) on store: convert numeric values to raw double bits
                   and reject non-numerics with TypeError so existing doubles are never mixed with heap pointers. */
                if (l->elem_kind == 4) {
                    double d = pa_any_to_f64(val);   /* raises TypeError for non-numeric */
                    int64_t bits;
                    memcpy(&bits, &d, sizeof bits);
                    /* Pass heap=4 (not 0) so pa_list_store_kind does not widen kind 4 to mixed kind 2. */
                    pa_list_set(l, i, bits, 4);
                    return 0;
                }
                pa_list_set(l, i, val, pa_unknown_is_heap(val));
                return 0;
            }
            case PYADAMAS_RC_DICT: {
                PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)v;
                /* Validate key/value kinds against static dict key_kind/val_own before mutating;
                   mismatch raises TypeError instead of dereferencing wrong-kind words. */
                int kh = pa_unknown_is_heap(k) ? 1 : 0;
                int kk = (int)d->key_kind;
                int64_t kbox = 0;
                if (kh && kk == 0 && pa_any_int_box_value(k, &kbox)) kh = 0;
                if (kk == 1) {
                    PyAdamasRc* hk = kh
                        ? (PyAdamasRc*)(uintptr_t)((uint64_t)k - (uint64_t)PYADAMAS_RC_HDR)
                        : NULL;
                    if (!hk || hk->kind != PYADAMAS_RC_STR)
                        pa_raise_c("TypeError", "dict keys must be str");
                } else if (kk == 0 || kk == 2) {
                    if (kh)
                        pa_raise_c("TypeError", "dict keys have the wrong type");
                }
                /* Reject heap values in scalar val_own==0 dicts (and vice versa). */
                if (d->val_own == 0 && pa_unknown_is_heap(val))
                    pa_raise_c("TypeError", "dict values have the wrong type");
                pa_dict_set(d, k, val);
                return 0;
            }
            case PYADAMAS_RC_STR:
                pa_raise_c("TypeError", "'str' object does not support item assignment");
                return 0;
            case PYADAMAS_RC_JSONNULL:
                pa_raise_c("TypeError", "'NoneType' object does not support item assignment");
                return 0;
            case PYADAMAS_RC_JSONBOOL:
                pa_raise_c("TypeError", "'bool' object does not support item assignment");
                return 0;
            case PYADAMAS_RC_ANYINT:
                pa_raise_c("TypeError", "'int' object does not support item assignment");
                return 0;
            default:
                pa_raise_c("TypeError", "object does not support item assignment");
                return 0;
        }
    }
    if (v == 0)
        pa_raise_c("TypeError", "'NoneType' object does not support item assignment");
    if (v < 65536) pa_raise_c("TypeError", "'int' object does not support item assignment");
    /* Untracked scalar tuple: raise tuple TypeError. */
    pa_raise_c("TypeError", "'tuple' object does not support item assignment");
    return 0;
}

int64_t pa_any_delindex(int64_t v, int64_t k) {
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_LIST: {
                PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
                int64_t i = k;
                if (i < 0) i += l->len;
                if (i < 0 || i >= l->len)
                    pa_raise_c("IndexError", "list assignment index out of range");
                pa_list_del_index(l, i);
                return 0;
            }
            case PYADAMAS_RC_DICT: {
                PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)v;
                if (!pa_dict_contains(d, k)) {
                    /* KeyError message uses key repr (CPython semantics). */
                    PyAdamasStr* rs = pa_repr_any(k);
                    pa_raise_c("KeyError", rs ? rs->data : "key not found");
                }
                pa_dict_remove(d, k, 0);
                return 0;
            }
            case PYADAMAS_RC_STR:
                pa_raise_c("TypeError", "'str' object doesn't support item deletion");
                return 0;
            case PYADAMAS_RC_JSONNULL:
                pa_raise_c("TypeError", "'NoneType' object doesn't support item deletion");
                return 0;
            case PYADAMAS_RC_JSONBOOL:
                pa_raise_c("TypeError", "'bool' object doesn't support item deletion");
                return 0;
            case PYADAMAS_RC_ANYINT:
                pa_raise_c("TypeError", "'int' object doesn't support item deletion");
                return 0;
            default:
                pa_raise_c("TypeError", "object doesn't support item deletion");
                return 0;
        }
    }
    if (v == 0) pa_raise_c("TypeError", "'NoneType' object doesn't support item deletion");
    if (v < 65536) pa_raise_c("TypeError", "'int' object doesn't support item deletion");
    pa_raise_c("TypeError", "'tuple' object doesn't support item deletion");
    return 0;
}
/* Tagged iteration helper: precise tags avoid RC-index probing (including untracked scalar tuples).
   Falls back to pa_any_iter_list when tag is UNK. */
PyAdamasList* pa_any_iter_list_t(int64_t v, int64_t tag) {
    switch (tag) {
        case PA_TAG_TUPLE: {
            pa_rc_inc((void*)(uintptr_t)v);
            return (PyAdamasList*)(uintptr_t)v;
        }
        case PA_TAG_SET:
            return pa_dict_keys((PyAdamasDict*)(uintptr_t)v);
        case PA_TAG_STR:
        case PA_TAG_BYTES:
            return pa_str_to_list((PyAdamasStr*)(uintptr_t)v);
        case PA_TAG_HEAP: {
            PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
            switch (h->kind) {
                case PYADAMAS_RC_LIST:
                    pa_rc_inc((void*)(uintptr_t)v);
                    return (PyAdamasList*)(uintptr_t)v;
                case PYADAMAS_RC_DICT:
                    return pa_dict_keys((PyAdamasDict*)(uintptr_t)v);
                case PYADAMAS_RC_STR:
                    return pa_str_to_list((PyAdamasStr*)(uintptr_t)v);
                case PYADAMAS_RC_ANYINT:
                    pa_raise_c("TypeError", "'int' object is not iterable");
                    return NULL;
                default:
                    pa_raise_c("TypeError", "object is not iterable");
                    return NULL;
            }
        }
        case PA_TAG_NONE:
            pa_raise_c("TypeError", "'NoneType' object is not iterable");
            return NULL;
        case PA_TAG_UNK:
            return pa_any_iter_list(v);
        default:
            /* non-iterable scalar/class/big tags */
            if (tag == PA_TAG_BOOL)
                pa_raise_c("TypeError", "'bool' object is not iterable");
            else if (tag == PA_TAG_INT)
                pa_raise_c("TypeError", "'int' object is not iterable");
            else if (tag == PA_TAG_FRAW || tag == PA_TAG_FBOX)
                pa_raise_c("TypeError", "'float' object is not iterable");
            else
                pa_raise_c("TypeError", "object is not iterable");
            return NULL;
    }
}

/* Materialize unknown dict into (key, value) pairs (for dynamic pprint). */
PyAdamasList* pa_any_dict_items(int64_t v, int64_t tag) {
    PyAdamasDict* d = NULL;
    if (tag == PA_TAG_HEAP) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_DICT) d = (PyAdamasDict*)(uintptr_t)v;
    } else if (tag == PA_TAG_UNK) {
        if (pa_unknown_is_heap(v)) {
            PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
            if (h->kind == PYADAMAS_RC_DICT) d = (PyAdamasDict*)(uintptr_t)v;
        }
    } else if (tag >= PA_TAG_FBOX && tag <= PA_TAG_STR) {
        /* FBOX/STR and other non-dict heap tags cannot be dicts. */
    }
    if (!d) {
        pa_raise_c("TypeError", "object is not a dict");
        return NULL;
    }
    return pa_dict_items(d);
}
