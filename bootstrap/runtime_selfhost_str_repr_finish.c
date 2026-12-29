/* Remaining repr/str_any wrappers closing runtime/rt_str_repr.c (8/8 exports). */
#include "rt_internal.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_repr_any_kind_class(int64_t kind);
extern int64_t kernel_rt_repr_tuple_need_comma(int64_t length);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

typedef struct {
    char* p;
    size_t n, cap;
} PilotReprBuf;

static void pr_put(PilotReprBuf* b, const char* p, size_t n) {
    if (b->n + n + 1 > b->cap) {
        size_t cap = b->cap ? b->cap : 64;
        while (b->n + n + 1 > cap) cap *= 2;
        char* q = (char*)realloc(b->p, cap);
        if (!q) panic_c("out of memory");
        b->p = q;
        b->cap = cap;
    }
    if (n > 0) memcpy(b->p + b->n, p, n);
    b->n += n;
    b->p[b->n] = 0;
}

static inline void pr_cstr(PilotReprBuf* b, const char* s) { pr_put(b, s, strlen(s)); }

static void pr_any_into(PilotReprBuf* b, int64_t v);

static void pr_dict_into(PilotReprBuf* b, PyAdamasDict* d) {
    pr_cstr(b, "{");
    for (int64_t i = 0; i < d->len; ++i) {
        if (i) pr_cstr(b, ", ");
        pr_any_into(b, pa_dict_key_at(d, i));
        pr_cstr(b, ": ");
        pr_any_into(b, pa_dict_val_at(d, i));
    }
    pr_cstr(b, "}");
}

static void pr_any_into(PilotReprBuf* b, int64_t v) {
    if (pa_nanbox_on) {
        uint64_t t = (uint64_t)v >> 48;
        if (t == PA_NANBOX_INT_TAG) {
            PyAdamasStr* s = pa_str_from_i64(pa_nanbox_untag_int(v));
            pr_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        if (t == PA_NANBOX_PTR_TAG) v = pa_nanbox_untag_ptr(v);
        else if (t == PA_NANBOX_IMM_TAG) {
            int64_t p = pa_nanbox_imm_payload(v);
            PyAdamasStr* s = p == 0 ? pa_str_from_none() : pa_str_from_bool(p == 2 ? 1 : 0);
            pr_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
    }
    if (!pa_unknown_is_heap(v)) {
        PyAdamasStr* s = pa_str_from_i64(v);
        pr_put(b, s->data, (size_t)s->len);
        pa_rc_dec(s);
        return;
    }
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    int64_t cls = kernel_rt_repr_any_kind_class((int64_t)h->kind);
    switch (cls) {
        case 1: {
            PyAdamasStr* s = pa_repr_str((PyAdamasStr*)(uintptr_t)v);
            pr_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        case 2: {
            PyAdamasStr* s = pa_big_str((PyAdamasBig*)(uintptr_t)v);
            pr_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        case 3: {
            PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
            pr_cstr(b, "[");
            if (l->elem_kind == 4) {
                for (int64_t i = 0; i < l->len; ++i) {
                    if (i) pr_cstr(b, ", ");
                    double d;
                    memcpy(&d, &l->data[i], sizeof d);
                    char tmp[64];
                    format_double(tmp, sizeof tmp, d);
                    pr_cstr(b, tmp);
                }
            } else {
                for (int64_t i = 0; i < l->len; ++i) {
                    if (i) pr_cstr(b, ", ");
                    pr_any_into(b, l->data[i]);
                }
            }
            pr_cstr(b, "]");
            return;
        }
        case 4: pr_dict_into(b, (PyAdamasDict*)(uintptr_t)v); return;
        case 5: {
            double d;
            memcpy(&d, (void*)(uintptr_t)v, sizeof d);
            char tmp[64];
            format_double(tmp, sizeof tmp, d);
            pr_cstr(b, tmp);
            return;
        }
        case 6: pr_cstr(b, "None"); return;
        case 7: pr_cstr(b, *(int64_t*)(uintptr_t)v ? "True" : "False"); return;
        case 8: {
            PyAdamasStr* s = pa_str_from_i64(*(int64_t*)(uintptr_t)v);
            pr_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        case 9: {
            PyAdamasStr* s = pa_instance_str((void*)(uintptr_t)v, 1);
            if (!s) s = pa_instance_default_str((void*)(uintptr_t)v);
            pr_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        default: {
            if (pa_is_class_obj((void*)(uintptr_t)v)) {
                PyAdamasStr* s = pa_class_repr((void*)(uintptr_t)v);
                pr_put(b, s->data, (size_t)s->len);
                pa_rc_dec(s);
                return;
            }
            if (pa_lang_gaps_rt && h->kind == PYADAMAS_RC_OBJ_EXCVALUE &&
                ((PyAdamasExcValue*)(uintptr_t)v)->magic == PYADAMAS_EXCVAL_MAGIC) {
                PyAdamasExcValue* ev = (PyAdamasExcValue*)(uintptr_t)v;
                pr_cstr(b, ev->type);
                pr_cstr(b, "(");
                int64_t n = ev->args ? ev->args->len : 0;
                if (n == 1) {
                    PyAdamasStr* a0 = (PyAdamasStr*)(uintptr_t)ev->args->data[0];
                    if (a0 && a0->len == 0) n = 0;
                }
                for (int64_t i = 0; i < n; ++i) {
                    if (i) pr_cstr(b, ", ");
                    PyAdamasStr* r = pa_repr_str((PyAdamasStr*)(uintptr_t)ev->args->data[i]);
                    pr_put(b, r->data, (size_t)r->len);
                    pa_rc_dec(r);
                }
                pr_cstr(b, ")");
                return;
            }
            PyAdamasStr* s = pa_str_from_i64(v);
            pr_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
    }
}

PyAdamasStr* pa_repr_any(int64_t v) {
    PilotReprBuf b = {NULL, 0, 0};
    pr_cstr(&b, "");
    pr_any_into(&b, v);
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}
MARK(pa_repr_any);

PyAdamasStr* pa_repr_set(void* s) {
    PilotReprBuf b = {NULL, 0, 0};
    PyAdamasDict* d = (PyAdamasDict*)s;
    if (!d || d->len == 0) pr_cstr(&b, "set()");
    else {
        pr_cstr(&b, "{");
        for (int64_t i = 0; i < d->len; ++i) {
            if (i) pr_cstr(&b, ", ");
            pr_any_into(&b, pa_dict_key_at(d, i));
        }
        pr_cstr(&b, "}");
    }
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}
MARK(pa_repr_set);

static void pr_tuple_into(PilotReprBuf* b, PyAdamasList* t) {
    pr_cstr(b, "(");
    for (int64_t i = 0; i < t->len; ++i) {
        if (i) pr_cstr(b, ", ");
        pr_any_into(b, t->data[i]);
    }
    if (kernel_rt_repr_tuple_need_comma(t->len)) pr_cstr(b, ",");
    pr_cstr(b, ")");
}

PyAdamasStr* pa_repr_any_t(int64_t v, int64_t tag) {
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    PilotReprBuf b = {NULL, 0, 0};
    pr_cstr(&b, "");
    switch (tag) {
        case PA_TAG_NONE: pr_cstr(&b, "None"); break;
        case PA_TAG_BOOL: pr_cstr(&b, v ? "True" : "False"); break;
        case PA_TAG_INT: {
            PyAdamasStr* s = pa_str_from_i64(v);
            pr_put(&b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            break;
        }
        case PA_TAG_FRAW: {
            double d;
            memcpy(&d, &v, sizeof d);
            char tmp[64];
            format_double(tmp, sizeof tmp, d);
            pr_cstr(&b, tmp);
            break;
        }
        case PA_TAG_FBOX: {
            double d;
            memcpy(&d, (void*)(uintptr_t)v, sizeof d);
            char tmp[64];
            format_double(tmp, sizeof tmp, d);
            pr_cstr(&b, tmp);
            break;
        }
        case PA_TAG_STR: {
            PyAdamasStr* s = pa_repr_str((PyAdamasStr*)(uintptr_t)v);
            pr_put(&b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            break;
        }
        case PA_TAG_BYTES: {
            PyAdamasStr* s = pa_repr_bytes((PyAdamasStr*)(uintptr_t)v);
            pr_put(&b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            break;
        }
        case PA_TAG_TUPLE: pr_tuple_into(&b, (PyAdamasList*)(uintptr_t)v); break;
        case PA_TAG_SET: {
            PyAdamasStr* s = pa_repr_set((void*)(uintptr_t)v);
            pr_put(&b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            break;
        }
        case PA_TAG_CLASS: {
            PyAdamasStr* s = pa_class_repr((void*)(uintptr_t)v);
            pr_put(&b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            break;
        }
        default: pr_any_into(&b, v); break;
    }
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}
MARK(pa_repr_any_t);

void pa_print_any_repr_t(int64_t v, int64_t tag) {
    PyAdamasStr* s = pa_repr_any_t(v, tag);
    pa_print_str(s);
    pa_rc_dec(s);
}
MARK(pa_print_any_repr_t);

PyAdamasStr* pa_repr_dict_any(PyAdamasDict* d) {
    PilotReprBuf b = {NULL, 0, 0};
    pr_cstr(&b, "");
    pr_dict_into(&b, d);
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}
MARK(pa_repr_dict_any);

PyAdamasStr* pa_repr_tuple(PyAdamasList* t, int64_t kind) {
    PilotReprBuf b = {NULL, 0, 0};
    pr_cstr(&b, "(");
    for (int64_t i = 0; i < t->len; ++i) {
        if (i) pr_cstr(&b, ", ");
        int64_t v = t->data[i];
        PyAdamasStr* s;
        if (kind == 1) { double f; memcpy(&f, &v, sizeof f); s = pa_str_from_f64(f); }
        else if (kind == 2) s = pa_repr_str((PyAdamasStr*)(uintptr_t)v);
        else if (kind == 3) s = pa_str_from_bool(v);
        else if (kind == 4) s = pa_str_from_none();
        else s = pa_str_from_i64(v);
        pr_put(&b, s->data, (size_t)s->len);
        pa_rc_dec(s);
    }
    if (kernel_rt_repr_tuple_need_comma(t->len)) pr_cstr(&b, ",");
    pr_cstr(&b, ")");
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}
MARK(pa_repr_tuple);

PyAdamasStr* pa_str_any(int64_t v) {
    if (pa_nanbox_on) {
        uint64_t t = (uint64_t)v >> 48;
        if (t == PA_NANBOX_INT_TAG) return pa_str_from_i64(pa_nanbox_untag_int(v));
        if (t == PA_NANBOX_PTR_TAG) v = pa_nanbox_untag_ptr(v);
        else if (t == PA_NANBOX_IMM_TAG) {
            int64_t p = pa_nanbox_imm_payload(v);
            return p == 0 ? pa_str_from_none() : pa_str_from_bool(p == 2 ? 1 : 0);
        }
    }
    if (pa_any_is_none(v)) return pa_str_from_none();
    if (v > 4096) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (pa_unknown_is_heap(v) && h->kind == PYADAMAS_RC_BIGINT)
            return pa_big_str((PyAdamasBig*)(uintptr_t)v);
        if (rc_index_has(h)) {
            if (h->kind == PYADAMAS_RC_STR) {
                pa_rc_inc((void*)(uintptr_t)v);
                return (PyAdamasStr*)(uintptr_t)v;
            }
            if (h->kind == PYADAMAS_RC_JSONNULL) return pa_str_from_none();
            if (h->kind == PYADAMAS_RC_JSONBOOL) return pa_str_from_bool(*(int64_t*)(uintptr_t)v != 0);
            if (h->kind == PYADAMAS_RC_OBJ_PATH) return pa_path_str((PyAdamasPath*)(uintptr_t)v);
            if (h->kind == PYADAMAS_RC_CPYFLOAT) {
                double d;
                memcpy(&d, (void*)(uintptr_t)v, sizeof d);
                return pa_str_from_f64(d);
            }
            if (h->kind == PYADAMAS_RC_ANYINT) return pa_str_from_i64(*(int64_t*)(uintptr_t)v);
            if (h->kind == PYADAMAS_RC_LIST || h->kind == PYADAMAS_RC_DICT) return pa_repr_any(v);
            if (pa_is_class_obj((void*)(uintptr_t)v)) return pa_class_repr((void*)(uintptr_t)v);
        }
        if (pa_lang_gaps_rt && pa_unknown_is_heap(v)) {
            PyAdamasRc* h2 = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
            if (h2->kind == PYADAMAS_RC_OBJ_EXCVALUE &&
                ((PyAdamasExcValue*)(uintptr_t)v)->magic == PYADAMAS_EXCVAL_MAGIC)
                return pa_exc_value_str((PyAdamasExcValue*)(uintptr_t)v);
        }
    }
    return pa_str_from_i64(v);
}
MARK(pa_str_any);
