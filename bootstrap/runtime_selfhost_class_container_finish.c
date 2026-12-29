/* Dynamic container wrappers closing runtime/rt_class_container.c (8/8 exports). */
#include "rt_internal.h"
#include <stdint.h>
#include <string.h>

extern int64_t kernel_rt_any_iter_plan(int64_t v, int64_t is_heap, int64_t heap_kind);
extern int64_t kernel_rt_any_index_plan(int64_t v, int64_t is_heap, int64_t heap_kind);
extern int64_t kernel_rt_any_len_plan(int64_t v, int64_t is_heap, int64_t heap_kind);
extern int64_t kernel_rt_any_contains_plan(int64_t hay, int64_t is_heap, int64_t heap_kind);
extern int64_t kernel_rt_any_setindex_plan(int64_t v, int64_t is_heap, int64_t heap_kind);
extern int64_t kernel_rt_any_delindex_plan(int64_t v, int64_t is_heap, int64_t heap_kind);
extern int64_t kernel_rt_any_iter_list_t_plan(int64_t v, int64_t tag, int64_t heap_kind);
extern int64_t kernel_rt_any_dict_items_plan(int64_t v, int64_t tag, int64_t is_heap,
                                             int64_t heap_kind);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline int64_t pilot_heap_kind(int64_t v) {
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return (int64_t)h->kind;
}

PyAdamasList* pa_any_iter_list(int64_t v) {
    int64_t is_heap = pa_unknown_is_heap(v) ? 1 : 0;
    int64_t kind = is_heap ? pilot_heap_kind(v) : -1;
    int64_t act = kernel_rt_any_iter_plan(v, is_heap, kind);
    switch (act) {
        case 1:
            pa_raise_c("TypeError", "'NoneType' object is not iterable");
        case 2:
            pa_raise_c("TypeError", "'int' object is not iterable");
        case 3:
            pa_rc_inc((void*)(uintptr_t)v);
            return (PyAdamasList*)(uintptr_t)v;
        case 4:
            return pa_str_to_list((PyAdamasStr*)(uintptr_t)v);
        case 5:
            return pa_dict_keys((PyAdamasDict*)(uintptr_t)v);
        case 6:
            return pa_builtin_iter_list((void*)(uintptr_t)v);
        case 7:
            pa_raise_c("TypeError", "'NoneType' object is not iterable");
        case 8:
            pa_raise_c("TypeError", "'bool' object is not iterable");
        case 9:
            pa_raise_c("TypeError", "'int' object is not iterable");
        default:
            pa_raise_c("TypeError", "object is not iterable");
    }
    return NULL;
}
MARK(pa_any_iter_list);

int64_t pa_any_index(int64_t v, int64_t i) {
    int64_t is_heap = pa_unknown_is_heap(v) ? 1 : 0;
    int64_t kind = is_heap ? pilot_heap_kind(v) : -1;
    int64_t act = kernel_rt_any_index_plan(v, is_heap, kind);
    switch (act) {
        case 1:
            pa_raise_c("TypeError", "'NoneType' object is not subscriptable");
        case 2:
            pa_raise_c("TypeError", "'int' object is not subscriptable");
        case 3: {
            int64_t e = pa_list_get((PyAdamasList*)(uintptr_t)v, i);
            pa_rc_inc_unknown(e);
            return e;
        }
        case 4: {
            PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
            int64_t e = pa_list_get(l, i);
            if (l->elem_kind == 4) {
                double d;
                memcpy(&d, &e, sizeof d);
                return pa_any_from_f64(d);
            }
            pa_rc_inc_unknown(e);
            return e;
        }
        case 5: {
            int64_t e = pa_dict_get_numeric((PyAdamasDict*)(uintptr_t)v, i);
            pa_rc_inc_unknown(e);
            return e;
        }
        case 6:
            return (int64_t)(uintptr_t)pa_str_char_at((PyAdamasStr*)(uintptr_t)v, i);
        case 7:
            pa_raise_c("TypeError", "'NoneType' object is not subscriptable");
        case 8:
            pa_raise_c("TypeError", "'bool' object is not subscriptable");
        case 9:
            pa_raise_c("TypeError", "'int' object is not subscriptable");
        case 10: {
            int64_t out = 0;
            if (pa_dyn_call_getitem(v, i, &out)) return out;
            pa_raise_c("TypeError", "object is not subscriptable");
        }
        default:
            pa_raise_c("TypeError", "object is not subscriptable");
    }
    return 0;
}
MARK(pa_any_index);

int64_t pa_any_len(int64_t v) {
    int64_t is_heap = pa_unknown_is_heap(v) ? 1 : 0;
    int64_t kind = is_heap ? pilot_heap_kind(v) : -1;
    int64_t act = kernel_rt_any_len_plan(v, is_heap, kind);
    switch (act) {
        case 1:
            pa_raise_c("TypeError", "object of type 'NoneType' has no len()");
        case 2:
            pa_raise_c("TypeError", "object of type 'int' has no len()");
        case 3:
            return ((PyAdamasList*)(uintptr_t)v)->len;
        case 4:
            return ((PyAdamasList*)(uintptr_t)v)->len;
        case 5:
            return ((PyAdamasDict*)(uintptr_t)v)->len;
        case 6:
            return ((PyAdamasStr*)(uintptr_t)v)->pub;
        case 7:
            return pa_range_len((PyAdamasRange*)(uintptr_t)v);
        case 8:
            pa_raise_c("TypeError", "object of type 'NoneType' has no len()");
        case 9:
            pa_raise_c("TypeError", "object of type 'bool' has no len()");
        case 10:
            pa_raise_c("TypeError", "object of type 'int' has no len()");
        default:
            pa_raise_c("TypeError", "object has no len()");
    }
    return 0;
}
MARK(pa_any_len);

int64_t pa_any_contains(int64_t hay, int64_t needle) {
    int64_t is_heap = pa_unknown_is_heap(hay) ? 1 : 0;
    int64_t kind = is_heap ? pilot_heap_kind(hay) : -1;
    int64_t act = kernel_rt_any_contains_plan(hay, is_heap, kind);
    switch (act) {
        case 1:
            pa_raise_c("TypeError", "argument of type 'NoneType' is not iterable");
        case 2:
            pa_raise_c("TypeError", "argument of type 'int' is not iterable");
        case 3:
        case 4:
            return pa_list_contains((PyAdamasList*)(uintptr_t)hay, needle, 3);
        case 5: {
            PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)hay;
            if (d->key_kind == 1) {
                if (pa_unknown_is_heap(needle) &&
                    pilot_heap_kind(needle) == PYADAMAS_RC_STR)
                    return pa_dict_contains_str(d, needle);
                return 0;
            }
            return pa_dict_contains_numeric(d, needle);
        }
        case 6:
            if (!pa_unknown_is_heap(needle) || pilot_heap_kind(needle) != PYADAMAS_RC_STR)
                pa_raise_c("TypeError", "'in <str>' requires a string as left operand");
            return pa_str_contains((PyAdamasStr*)(uintptr_t)hay,
                                   (PyAdamasStr*)(uintptr_t)needle);
        case 7:
            if (pa_unknown_is_heap(needle))
                pa_raise_c("TypeError", "'in <range>' requires an integer as left operand");
            return pa_range_contains((PyAdamasRange*)(uintptr_t)hay, needle);
        case 8:
            pa_raise_c("TypeError", "argument of type 'NoneType' is not iterable");
        case 9:
            pa_raise_c("TypeError", "argument of type 'bool' is not iterable");
        case 10:
            pa_raise_c("TypeError", "argument of type 'int' is not iterable");
        default:
            pa_raise_c("TypeError", "argument is not a container");
    }
    return 0;
}
MARK(pa_any_contains);

int64_t pa_any_setindex(int64_t v, int64_t k, int64_t val) {
    int64_t is_heap = pa_unknown_is_heap(v) ? 1 : 0;
    int64_t kind = is_heap ? pilot_heap_kind(v) : -1;
    int64_t act = kernel_rt_any_setindex_plan(v, is_heap, kind);
    switch (act) {
        case 1:
            pa_raise_c("TypeError", "'NoneType' object does not support item assignment");
        case 2:
            pa_raise_c("TypeError", "'int' object does not support item assignment");
        case 3:
            pa_raise_c("TypeError", "'tuple' object does not support item assignment");
        case 4: {
            PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
            int64_t i = k;
            if (i < 0) i += l->len;
            if (i < 0 || i >= l->len)
                pa_raise_c("IndexError", "list assignment index out of range");
            if (l->elem_kind == 4) {
                double d = pa_any_to_f64(val);
                int64_t bits;
                memcpy(&bits, &d, sizeof bits);
                pa_list_set(l, i, bits, 4);
                return 0;
            }
            pa_list_set(l, i, val, pa_unknown_is_heap(val));
            return 0;
        }
        case 5: {
            PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)v;
            int kh = pa_unknown_is_heap(k) ? 1 : 0;
            int kk = (int)d->key_kind;
            int64_t kbox = 0;
            if (kh && kk == 0 && pa_any_int_box_value(k, &kbox)) kh = 0;
            if (kk == 1) {
                PyAdamasRc* hk = kh ? (PyAdamasRc*)(uintptr_t)
                    ((uint64_t)k - (uint64_t)PYADAMAS_RC_HDR) : NULL;
                if (!hk || hk->kind != PYADAMAS_RC_STR)
                    pa_raise_c("TypeError", "dict keys must be str");
            } else if (kk == 0 || kk == 2) {
                if (kh) pa_raise_c("TypeError", "dict keys have the wrong type");
            }
            if (d->val_own == 0 && pa_unknown_is_heap(val))
                pa_raise_c("TypeError", "dict values have the wrong type");
            pa_dict_set(d, k, val);
            return 0;
        }
        case 6:
            pa_raise_c("TypeError", "'str' object does not support item assignment");
        case 7:
            pa_raise_c("TypeError", "'NoneType' object does not support item assignment");
        case 8:
            pa_raise_c("TypeError", "'bool' object does not support item assignment");
        case 9:
            pa_raise_c("TypeError", "'int' object does not support item assignment");
        default:
            pa_raise_c("TypeError", "object does not support item assignment");
    }
    return 0;
}
MARK(pa_any_setindex);

int64_t pa_any_delindex(int64_t v, int64_t k) {
    int64_t is_heap = pa_unknown_is_heap(v) ? 1 : 0;
    int64_t kind = is_heap ? pilot_heap_kind(v) : -1;
    int64_t act = kernel_rt_any_delindex_plan(v, is_heap, kind);
    switch (act) {
        case 1:
            pa_raise_c("TypeError", "'NoneType' object doesn't support item deletion");
        case 2:
            pa_raise_c("TypeError", "'int' object doesn't support item deletion");
        case 3:
            pa_raise_c("TypeError", "'tuple' object doesn't support item deletion");
        case 4: {
            PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
            int64_t i = k;
            if (i < 0) i += l->len;
            if (i < 0 || i >= l->len)
                pa_raise_c("IndexError", "list assignment index out of range");
            pa_list_del_index(l, i);
            return 0;
        }
        case 5: {
            PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)v;
            if (!pa_dict_contains(d, k)) {
                PyAdamasStr* rs = pa_repr_any(k);
                pa_raise_c("KeyError", rs ? rs->data : "key not found");
            }
            pa_dict_remove(d, k, 0);
            return 0;
        }
        case 6:
            pa_raise_c("TypeError", "'str' object doesn't support item deletion");
        case 7:
            pa_raise_c("TypeError", "'NoneType' object doesn't support item deletion");
        case 8:
            pa_raise_c("TypeError", "'bool' object doesn't support item deletion");
        case 9:
            pa_raise_c("TypeError", "'int' object doesn't support item deletion");
        default:
            pa_raise_c("TypeError", "object doesn't support item deletion");
    }
    return 0;
}
MARK(pa_any_delindex);

PyAdamasList* pa_any_iter_list_t(int64_t v, int64_t tag) {
    int64_t kind = -1;
    if (tag == PA_TAG_HEAP) kind = pilot_heap_kind(v);
    int64_t act = kernel_rt_any_iter_list_t_plan(v, tag, kind);
    switch (act) {
        case 1:
            pa_rc_inc((void*)(uintptr_t)v);
            return (PyAdamasList*)(uintptr_t)v;
        case 2:
            return pa_dict_keys((PyAdamasDict*)(uintptr_t)v);
        case 3:
            return pa_str_to_list((PyAdamasStr*)(uintptr_t)v);
        case 5:
            pa_raise_c("TypeError", "'NoneType' object is not iterable");
        case 6:
            return pa_any_iter_list(v);
        case 7:
            pa_raise_c("TypeError", "'bool' object is not iterable");
        case 8:
            pa_raise_c("TypeError", "'int' object is not iterable");
        case 9:
            pa_raise_c("TypeError", "'float' object is not iterable");
        default:
            pa_raise_c("TypeError", "object is not iterable");
    }
    return NULL;
}
MARK(pa_any_iter_list_t);

PyAdamasList* pa_any_dict_items(int64_t v, int64_t tag) {
    int64_t is_heap = pa_unknown_is_heap(v) ? 1 : 0;
    int64_t kind = -1;
    if ((tag == PA_TAG_HEAP || (tag == PA_TAG_UNK && is_heap != 0)) && is_heap)
        kind = pilot_heap_kind(v);
    int64_t act = kernel_rt_any_dict_items_plan(v, tag, is_heap, kind);
    if (act == 1) return pa_dict_items((PyAdamasDict*)(uintptr_t)v);
    pa_raise_c("TypeError", "object is not a dict");
    return NULL;
}
MARK(pa_any_dict_items);
