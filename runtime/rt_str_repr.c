#include "rt_internal.h"

/* Tuple repr: (1, 2) with trailing comma for 1-tuples. kind: 0 int, 1 float, 2 str, 3 bool, 4 None. */
static void tuple_buf_put(char** buf, size_t* cap, size_t* len, const char* p, size_t n) {
    if (*len + n + 1 > *cap) {
        size_t nc = *cap ? *cap : 64;
        while (*len + n + 1 > nc) nc *= 2;
        char* nb = (char*)realloc(*buf, nc);
        if (!nb) panic_c("out of memory");
        *buf = nb;
        *cap = nc;
    }
    memcpy(*buf + *len, p, n);
    *len += n;
    (*buf)[*len] = 0;
}

/* Generic repr for untagged unknown values: probes heap kind; non-heap values format as int. */
typedef struct {
    char* p;
    size_t n, cap;
} AnyReprBuf;

static void ar_put(AnyReprBuf* b, const char* p, size_t n) {
    if (b->n + n + 1 > b->cap) {
        size_t cap = b->cap ? b->cap : 64;
        while (b->n + n + 1 > cap) cap *= 2;
        char* q = (char*)realloc(b->p, cap);
        if (!q) panic_c("out of memory");
        b->p = q;
        b->cap = cap;
    }
    memcpy(b->p + b->n, p, n);
    b->n += n;
    b->p[b->n] = 0;
}

static void ar_cstr(AnyReprBuf* b, const char* s) { ar_put(b, s, strlen(s)); }

static void repr_any_into(AnyReprBuf* b, int64_t v);
static void repr_any_bytes_into(AnyReprBuf* b, PyAdamasStr* s);

static void repr_any_dict_into(AnyReprBuf* b, PyAdamasDict* d) {
    ar_cstr(b, "{");
    for (int64_t i = 0; i < d->len; ++i) {
        if (i) ar_cstr(b, ", ");
        repr_any_into(b, pa_dict_key_at(d, i));
        ar_cstr(b, ": ");
        repr_any_into(b, pa_dict_val_at(d, i));
    }
    ar_cstr(b, "}");
}

static void repr_any_into(AnyReprBuf* b, int64_t v) {
    if (pa_nanbox_on) {
        const uint64_t t = (uint64_t)v >> 48;
        if (t == PA_NANBOX_INT_TAG) {
            PyAdamasStr* s = pa_str_from_i64(pa_nanbox_untag_int(v));
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        if (t == PA_NANBOX_PTR_TAG) {
            v = pa_nanbox_untag_ptr(v);
        } else if (t == PA_NANBOX_IMM_TAG) {
            const int64_t p = pa_nanbox_imm_payload(v);
            PyAdamasStr* s = p == 0 ? pa_str_from_none() : pa_str_from_bool(p == 2 ? 1 : 0);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
    }
    if (!pa_unknown_is_heap(v)) {
        PyAdamasStr* s = pa_str_from_i64(v);
        ar_put(b, s->data, (size_t)s->len);
        pa_rc_dec(s);
        return;
    }
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_STR: {
            PyAdamasStr* s = pa_repr_str((PyAdamasStr*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        case PYADAMAS_RC_BIGINT: {
            PyAdamasStr* s = pa_big_str((PyAdamasBig*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        case PYADAMAS_RC_LIST: {
            PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
            ar_cstr(b, "[");
            /* elem_kind == 4 holds raw double bit patterns; format as float rather than int. */
            if (l->elem_kind == 4) {
                for (int64_t i = 0; i < l->len; ++i) {
                    if (i) ar_cstr(b, ", ");
                    double d;
                    memcpy(&d, &l->data[i], sizeof d);
                    char tmp[64];
                    format_double(tmp, sizeof tmp, d);
                    ar_cstr(b, tmp);
                }
            } else {
                for (int64_t i = 0; i < l->len; ++i) {
                    if (i) ar_cstr(b, ", ");
                    repr_any_into(b, l->data[i]);
                }
            }
            ar_cstr(b, "]");
            return;
        }
        case PYADAMAS_RC_DICT:
            repr_any_dict_into(b, (PyAdamasDict*)(uintptr_t)v);
            return;
        case PYADAMAS_RC_CPYFLOAT: {
            double d;
            memcpy(&d, (void*)(uintptr_t)v, sizeof d);
            char tmp[64];
            format_double(tmp, sizeof tmp, d);
            ar_cstr(b, tmp);
            return;
        }
        /* JSON null/bool boxes carry runtime tags and print as None/True/False. */
        case PYADAMAS_RC_JSONNULL:
            ar_cstr(b, "None");
            return;
        case PYADAMAS_RC_JSONBOOL:
            ar_cstr(b, *(int64_t*)(uintptr_t)v ? "True" : "False");
            return;
        case PYADAMAS_RC_ANYINT: {
            PyAdamasStr* s = pa_str_from_i64(*(int64_t*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        /* Class instances call __repr__, falling back to <Name object>. */
        case PYADAMAS_RC_INSTANCE: {
            PyAdamasStr* s = pa_instance_str((void*)(uintptr_t)v, 1);
            if (!s) s = pa_instance_default_str((void*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        default: {
            /* Exception class objects format as <class '...'> when lang_gaps is enabled. */
            if (pa_is_class_obj((void*)(uintptr_t)v)) {
                PyAdamasStr* s = pa_class_repr((void*)(uintptr_t)v);
                ar_put(b, s->data, (size_t)s->len);
                pa_rc_dec(s);
                return;
            }
            /* Exception values format as Name('arg', ...) when pa_lang_gaps_rt is enabled. */
            if (pa_lang_gaps_rt && h->kind == PYADAMAS_RC_OBJ_EXCVALUE &&
                ((PyAdamasExcValue*)(uintptr_t)v)->magic == PYADAMAS_EXCVAL_MAGIC) {
                PyAdamasExcValue* ev = (PyAdamasExcValue*)(uintptr_t)v;
                ar_cstr(b, ev->type);
                ar_cstr(b, "(");
                int64_t n = ev->args ? ev->args->len : 0;
                /* Format a single empty message string as no-arg Name(). */
                if (n == 1) {
                    PyAdamasStr* a0 = (PyAdamasStr*)(uintptr_t)ev->args->data[0];
                    if (a0 && a0->len == 0) n = 0;
                }
                for (int64_t i = 0; i < n; ++i) {
                    if (i) ar_cstr(b, ", ");
                    PyAdamasStr* a = (PyAdamasStr*)(uintptr_t)ev->args->data[i];
                    PyAdamasStr* r = pa_repr_str(a);
                    ar_put(b, r->data, (size_t)r->len);
                    pa_rc_dec(r);
                }
                ar_cstr(b, ")");
                return;
            }
            PyAdamasStr* s = pa_str_from_i64(v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
    }
}

PyAdamasStr* pa_repr_any(int64_t v) {
    AnyReprBuf b = {NULL, 0, 0};
    ar_cstr(&b, "");
    repr_any_into(&b, v);
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}

/* Static bytes repr (b'...' with \xNN escapes); bytes and str share runtime headers. */
PyAdamasStr* pa_repr_bytes(void* s) {
    AnyReprBuf b = {NULL, 0, 0};
    repr_any_bytes_into(&b, (PyAdamasStr*)s);
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}

/* Static set repr (sets share dict layout with dummy 0 values); empty set prints set(). */
PyAdamasStr* pa_repr_set(void* s) {
    AnyReprBuf b = {NULL, 0, 0};
    PyAdamasDict* d = (PyAdamasDict*)s;
    if (!d || d->len == 0) {
        ar_cstr(&b, "set()");
    } else {
        ar_cstr(&b, "{");
        for (int64_t i = 0; i < d->len; ++i) {
            if (i) ar_cstr(&b, ", ");
            repr_any_into(&b, pa_dict_key_at(d, i));
        }
        ar_cstr(&b, "}");
    }
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}


/* Tagged unknown repr: dispatches precisely on tag (None/True/False/bytes/tuple/set/class).
   Nested container elements have no per-slot tags and fall back to repr_any_into. */

static void repr_any_bytes_into(AnyReprBuf* b, PyAdamasStr* s) {
    /* Match CPython quoting: use double quotes iff value contains ' and no ". */
    const unsigned char* p = (const unsigned char*)s->data;
    int has_single = 0, has_double = 0;
    for (int64_t i = 0; i < s->len; ++i) {
        if (p[i] == '\'') has_single = 1;
        else if (p[i] == '"') has_double = 1;
    }
    const char quote = (has_single && !has_double) ? '"' : '\'';
    ar_cstr(b, "b");
    ar_put(b, &quote, 1);
    for (int64_t i = 0; i < s->len; ++i) {
        unsigned char c = p[i];
        if (c == '\\') { ar_cstr(b, "\\\\"); continue; }
        if (c == (unsigned char)quote) {
            ar_cstr(b, quote == '"' ? "\\\"" : "\\'");
            continue;
        }
        if (c == '\t') { ar_cstr(b, "\\t"); continue; }
        if (c == '\n') { ar_cstr(b, "\\n"); continue; }
        if (c == '\r') { ar_cstr(b, "\\r"); continue; }
        if (c >= 0x20 && c < 0x7f) { ar_put(b, (const char*)&p[i], 1); continue; }
        char tmp[8];
        snprintf(tmp, sizeof tmp, "\\x%02x", (unsigned)c);
        ar_cstr(b, tmp);
    }
    ar_put(b, &quote, 1);
}

static void repr_any_tuple_into(AnyReprBuf* b, PyAdamasList* t) {
    ar_cstr(b, "(");
    for (int64_t i = 0; i < t->len; ++i) {
        if (i) ar_cstr(b, ", ");
        repr_any_into(b, t->data[i]);
    }
    if (t->len == 1) ar_cstr(b, ",");
    ar_cstr(b, ")");
}

static void repr_any_set_into(AnyReprBuf* b, PyAdamasDict* d) {
    if (d->len == 0) { ar_cstr(b, "set()"); return; }
    ar_cstr(b, "{");
    for (int64_t i = 0; i < d->len; ++i) {
        if (i) ar_cstr(b, ", ");
        repr_any_into(b, pa_dict_key_at(d, i));
    }
    ar_cstr(b, "}");
}

static void repr_any_tag_into(AnyReprBuf* b, int64_t v, int64_t tag) {
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    switch (tag) {
        case PA_TAG_NONE: ar_cstr(b, "None"); return;
        case PA_TAG_BOOL: ar_cstr(b, v ? "True" : "False"); return;
        case PA_TAG_INT: {
            PyAdamasStr* s = pa_str_from_i64(v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        case PA_TAG_FRAW: {
            double d;
            memcpy(&d, &v, sizeof d);
            char tmp[64];
            format_double(tmp, sizeof tmp, d);
            ar_cstr(b, tmp);
            return;
        }
        case PA_TAG_FBOX: {
            double d;
            memcpy(&d, (void*)(uintptr_t)v, sizeof d);
            char tmp[64];
            format_double(tmp, sizeof tmp, d);
            ar_cstr(b, tmp);
            return;
        }
        case PA_TAG_STR: {
            PyAdamasStr* s = pa_repr_str((PyAdamasStr*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        case PA_TAG_BYTES:
            repr_any_bytes_into(b, (PyAdamasStr*)(uintptr_t)v);
            return;
        case PA_TAG_TUPLE:
            repr_any_tuple_into(b, (PyAdamasList*)(uintptr_t)v);
            return;
        case PA_TAG_SET:
            repr_any_set_into(b, (PyAdamasDict*)(uintptr_t)v);
            return;
        case PA_TAG_CLASS: {
            PyAdamasStr* s = pa_class_repr((void*)(uintptr_t)v);
            ar_put(b, s->data, (size_t)s->len);
            pa_rc_dec(s);
            return;
        }
        default:
            /* HEAP / UNK: dispatch by header kind via repr_any_into. */
            repr_any_into(b, v);
            return;
    }
}

PyAdamasStr* pa_repr_any_t(int64_t v, int64_t tag) {
    AnyReprBuf b = {NULL, 0, 0};
    ar_cstr(&b, "");
    repr_any_tag_into(&b, v, tag);
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}

void pa_print_any_repr_t(int64_t v, int64_t tag) {
    PyAdamasStr* s = pa_repr_any_t(v, tag);
    pa_print_str(s);
    pa_rc_dec(s);
}
PyAdamasStr* pa_repr_dict_any(PyAdamasDict* d) {
    AnyReprBuf b = {NULL, 0, 0};
    ar_cstr(&b, "");
    repr_any_dict_into(&b, d);
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return out;
}

PyAdamasStr* pa_repr_tuple(PyAdamasList* t, int64_t kind) {
    size_t cap = 64, len = 0;
    char* buf = (char*)malloc(cap);
    if (!buf) panic_c("out of memory");
    buf[0] = 0;
    tuple_buf_put(&buf, &cap, &len, "(", 1);
    for (int64_t i = 0; i < t->len; ++i) {
        if (i) tuple_buf_put(&buf, &cap, &len, ", ", 2);
        int64_t v = t->data[i];
        PyAdamasStr* s;
        if (kind == 1) {
            double f;
            memcpy(&f, &v, sizeof f);
            s = pa_str_from_f64(f);
        } else if (kind == 2) {
            s = pa_repr_str((PyAdamasStr*)(uintptr_t)v);
        } else if (kind == 3) {
            s = pa_str_from_bool(v);
        } else if (kind == 4) {
            s = pa_str_from_none();
        } else {
            s = pa_str_from_i64(v);
        }
        tuple_buf_put(&buf, &cap, &len, s->data, (size_t)s->len);
        // Release temp string s; under exact-RC strings are untracked leaves.
        pa_rc_dec(s);
    }
    if (t->len == 1) tuple_buf_put(&buf, &cap, &len, ",", 1);
    tuple_buf_put(&buf, &cap, &len, ")", 1);
    PyAdamasStr* out = str_new(buf, (int64_t)len);
    free(buf);
    return out;
}

/* Format unknown value as str; checks RC index/headers to distinguish heap values from ints. */
PyAdamasStr* pa_str_any(int64_t v) {
    if (pa_nanbox_on) {
        const uint64_t t = (uint64_t)v >> 48;
        if (t == PA_NANBOX_INT_TAG) return pa_str_from_i64(pa_nanbox_untag_int(v));
        if (t == PA_NANBOX_PTR_TAG) {
            v = pa_nanbox_untag_ptr(v);
        } else if (t == PA_NANBOX_IMM_TAG) {
            const int64_t p = pa_nanbox_imm_payload(v);
            return p == 0 ? pa_str_from_none() : pa_str_from_bool(p == 2 ? 1 : 0);
        }
    }
    if (pa_any_is_none(v)) return pa_str_from_none();
    if (v > 4096) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v -
                                                (uint64_t)PYADAMAS_RC_HDR);
        if (pa_unknown_is_heap(v) && h->kind == PYADAMAS_RC_BIGINT)
            return pa_big_str((PyAdamasBig*)(uintptr_t)v);
        if (rc_index_has(h)) {
            if (h->kind == PYADAMAS_RC_STR) {
                pa_rc_inc((void*)(uintptr_t)v);
                return (PyAdamasStr*)(uintptr_t)v;
            }
            if (h->kind == PYADAMAS_RC_JSONNULL)
                return pa_str_from_none();
            if (h->kind == PYADAMAS_RC_JSONBOOL)
                return pa_str_from_bool(*(int64_t*)(uintptr_t)v != 0);
            /* Format Path objects via pa_path_str instead of printing pointer as int. */
            if (h->kind == PYADAMAS_RC_OBJ_PATH)
                return pa_path_str((PyAdamasPath*)(uintptr_t)v);
            if (h->kind == PYADAMAS_RC_CPYFLOAT) {
                double d;
                memcpy(&d, (void*)(uintptr_t)v, sizeof d);
                return pa_str_from_f64(d);
            }
            if (h->kind == PYADAMAS_RC_ANYINT)
                return pa_str_from_i64(*(int64_t*)(uintptr_t)v);
            if (h->kind == PYADAMAS_RC_LIST || h->kind == PYADAMAS_RC_DICT)
                return pa_repr_any(v);
            if (pa_is_class_obj((void*)(uintptr_t)v))
                return pa_class_repr((void*)(uintptr_t)v);
        }
        /* Use pa_unknown_is_heap so exception values work in exact-RC mode (no index). */
        if (pa_lang_gaps_rt && pa_unknown_is_heap(v)) {
            PyAdamasRc* h2 = (PyAdamasRc*)(uintptr_t)((uint64_t)v -
                                                    (uint64_t)PYADAMAS_RC_HDR);
            if (h2->kind == PYADAMAS_RC_OBJ_EXCVALUE &&
                ((PyAdamasExcValue*)(uintptr_t)v)->magic == PYADAMAS_EXCVAL_MAGIC)
                return pa_exc_value_str((PyAdamasExcValue*)(uintptr_t)v);
        }
    }
    return pa_str_from_i64(v);
}
