/* P2-07: JSON string escape helper and JSON writer entry points backed by
   kernel_rt_json_escape. Matches runtime/rt_json_writer.c line-for-line while
   replacing jb_str with the self-hosted leaf kernel. */
#include "rt_json_codec.h"
#include "rt_json_value.h"

#define J_INDENT_NONE INT64_MIN

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_json_escape(Bytes src, int64_t n, int64_t ensure_ascii,
                                     uint8_t* out, int64_t capacity);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

PyAdamasStr* pilot_json_escape_str(PyAdamasStr* s, int64_t ensure_ascii) {
    Bytes src = (Bytes)(s && s->data ? s->data : "");
    int64_t n = s ? s->len : 0;
    int64_t need = kernel_rt_json_escape(src, n, ensure_ascii, NULL, -1);
    if (need < 2) panic_c("invalid json escape length");
    PyAdamasStr* out = str_alloc_raw(need);
    int64_t wrote = kernel_rt_json_escape(src, n, ensure_ascii, (uint8_t*)out->data, need);
    if (wrote != need || out->data[need] != 0) panic_c("invalid json escape output");
    return str_seal(out);
}

typedef struct {
    JBuf out;
    int64_t indent;
    int64_t sort_keys;
    int ensure_ascii;
    int allow_nan;
    const char* item_sep;
    size_t item_sep_len;
    const char* key_sep;
    size_t key_sep_len;
} JWriter;

static void jb_cstr(JWriter* b, const char* s) { jb_raw(&b->out, s, strlen(s)); }

static void jb_str(JWriter* b, PyAdamasStr* s) {
    Bytes src = (Bytes)(s && s->data ? s->data : "");
    int64_t n = s ? s->len : 0;
    int64_t need = kernel_rt_json_escape(src, n, b->ensure_ascii, NULL, -1);
    if (need < 2) panic_c("invalid json escape length");
    if (b->out.len + (size_t)need + 1 > b->out.cap)
        jb_grow(&b->out, b->out.len + (size_t)need + 1);
    int64_t wrote = kernel_rt_json_escape(
        src, n, b->ensure_ascii, (uint8_t*)b->out.buf + b->out.len, need);
    if (wrote != need) panic_c("invalid json escape output");
    b->out.len += (size_t)need;
}

static void jb_i64(JWriter* b, int64_t v) {
    char tmp[24];
    char* p = tmp + sizeof tmp;
    uint64_t u = v < 0 ? (uint64_t)(-(v + 1)) + 1u : (uint64_t)v;
    do {
        *--p = (char)('0' + (u % 10));
        u /= 10;
    } while (u);
    if (v < 0) *--p = '-';
    jb_raw(&b->out, p, (size_t)(tmp + sizeof tmp - p));
}

static void jb_f64(JWriter* b, double v) {
    if (v != v) {
        if (!b->allow_nan)
            pa_raise_c("ValueError",
                       "Out of range float values are not JSON compliant: nan");
        jb_cstr(b, "NaN");
        return;
    }
    if (v > 1.7976931348623157e308) {
        if (!b->allow_nan)
            pa_raise_c("ValueError",
                       "Out of range float values are not JSON compliant: inf");
        jb_cstr(b, "Infinity");
        return;
    }
    if (v < -1.7976931348623157e308) {
        if (!b->allow_nan)
            pa_raise_c("ValueError",
                       "Out of range float values are not JSON compliant: -inf");
        jb_cstr(b, "-Infinity");
        return;
    }
    char buf[64];
    format_double(buf, sizeof buf, v);
    jb_cstr(b, buf);
}

static void jb_nl(JWriter* b, int64_t depth) {
    if (b->indent == J_INDENT_NONE) return;
    jb_ch(&b->out, '\n');
    int64_t n = b->indent > 0 ? b->indent * depth : 0;
    if (n > 0) {
        if (b->out.len + (size_t)n + 1 > b->out.cap) jb_grow(&b->out, b->out.len + (size_t)n + 1);
        memset(b->out.buf + b->out.len, ' ', (size_t)n);
        b->out.len += (size_t)n;
    }
}

static __thread PyAdamasDict* g_json_sort_dict;
static __thread char g_json_sort_kk;

static int jb_cmp_order(const void* pa, const void* pb) {
    int64_t ia = *(const int64_t*)pa;
    int64_t ib = *(const int64_t*)pb;
    int64_t ka = pa_dict_key_at(g_json_sort_dict, ia);
    int64_t kb = pa_dict_key_at(g_json_sort_dict, ib);
    if (g_json_sort_kk == 's') {
        int64_t c = pa_str_cmp((PyAdamasStr*)ka, (PyAdamasStr*)kb);
        return c < 0 ? -1 : c > 0 ? 1 : 0;
    }
    if (g_json_sort_kk == 'f') {
        union { int64_t i; double d; } ua, ub;
        ua.i = ka;
        ub.i = kb;
        return ua.d < ub.d ? -1 : ua.d > ub.d ? 1 : 0;
    }
    if (g_json_sort_kk == 'n') return 0;
    return ka < kb ? -1 : ka > kb ? 1 : 0;
}

static void jb_key_scalar(JWriter* b, int64_t kv, char kk) {
    if (kk == 'i') {
        jb_i64(b, kv);
        return;
    }
    if (kk == 'b') {
        jb_cstr(b, kv ? "true" : "false");
        return;
    }
    if (kk == 'n') {
        jb_cstr(b, "null");
        return;
    }
    if (kk == 'f') {
        union { int64_t i; double d; } u;
        u.i = kv;
        jb_f64(b, u.d);
        return;
    }
    pa_raise_c("ValueError", "json: bad type descriptor");
}

static void jb_any_value(JWriter* b, int64_t v, int64_t depth) {
    if (pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    else if (pa_nanbox_is_imm(v)) {
        const int64_t p = pa_nanbox_imm_payload(v);
        if (p == 0) { jb_cstr(b, "null"); return; }
        jb_cstr(b, p == 2 ? "true" : "false");
        return;
    }
    json_check_depth(depth);
    int jc = json_classify(v);
    switch (jc) {
        case JC_NONHEAP:
            jb_i64(b, v);
            return;
        case JC_NULL:
            jb_cstr(b, "null");
            return;
        case JC_BOOL:
            jb_cstr(b, json_bool_payload(v) ? "true" : "false");
            return;
        case JC_STR:
            jb_str(b, (PyAdamasStr*)(uintptr_t)v);
            return;
        case JC_FLOAT: {
            double d;
            memcpy(&d, (void*)(uintptr_t)v, sizeof d);
            jb_f64(b, d);
            return;
        }
        case JC_BIG: {
            PyAdamasStr* t = pa_big_str((PyAdamasBig*)(uintptr_t)v);
            jb_raw(&b->out, t->data, (size_t)t->len);
            pa_rc_dec(t);
            return;
        }
        case JC_INTBOX:
            jb_i64(b, *(int64_t*)(uintptr_t)v);
            return;
        case JC_LIST: {
            PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
            jb_ch(&b->out, '[');
            for (int64_t i = 0; i < l->len; ++i) {
                if (i) jb_raw(&b->out, b->item_sep, b->item_sep_len);
                jb_nl(b, depth + 1);
                jb_any_value(b, l->data[i], depth + 1);
            }
            if (l->len) jb_nl(b, depth);
            jb_ch(&b->out, ']');
            return;
        }
        case JC_DICT: {
            PyAdamasDict* m = (PyAdamasDict*)(uintptr_t)v;
            jb_ch(&b->out, '{');
            for (int64_t i = 0; i < m->len; ++i) {
                if (i) jb_raw(&b->out, b->item_sep, b->item_sep_len);
                jb_nl(b, depth + 1);
                int64_t kv = pa_dict_key_at(m, i);
                if (m->key_kind == 1 ||
                    (m->key_kind == 3 && pa_unknown_is_heap(kv) &&
                     json_classify(kv) == JC_STR)) {
                    jb_str(b, (PyAdamasStr*)(uintptr_t)kv);
                } else if (m->key_kind == 2) {
                    double kd;
                    memcpy(&kd, &kv, sizeof kd);
                    jb_ch(&b->out, '"');
                    jb_f64(b, kd);
                    jb_ch(&b->out, '"');
                } else {
                    int64_t ik = 0;
                    if (pa_any_int_box_value(kv, &ik)) kv = ik;
                    jb_ch(&b->out, '"');
                    jb_i64(b, kv);
                    jb_ch(&b->out, '"');
                }
                jb_raw(&b->out, b->key_sep, b->key_sep_len);
                jb_any_value(b, pa_dict_val_at(m, i), depth + 1);
            }
            if (m->len) jb_nl(b, depth);
            jb_ch(&b->out, '}');
            return;
        }
        default:
            pa_raise_c("TypeError", "json.stringify: object is not JSON serializable");
    }
}

static void jb_value(JWriter* b, int64_t v, const char* d, size_t n, int64_t depth) {
    char t = d[0];
    if (t == 'u') {
        jb_any_value(b, v, depth);
        return;
    }
    if (t == '(') {
        char k = d[1];
        if (k == 'l') {
            PyAdamasList* l = (PyAdamasList*)v;
            const char* cd = d + 2;
            size_t cn = n - 3;
            jb_ch(&b->out, '[');
            for (int64_t i = 0; i < l->len; ++i) {
                if (i) jb_raw(&b->out, b->item_sep, b->item_sep_len);
                jb_nl(b, depth + 1);
                jb_value(b, l->data[i], cd, cn, depth + 1);
            }
            if (l->len) jb_nl(b, depth);
            jb_ch(&b->out, ']');
            return;
        }
        if (k == 'd') {
            PyAdamasDict* m = (PyAdamasDict*)v;
            char kk = d[2];
            const char* cd = d + 3;
            size_t cn = n - 4;
            int64_t* order = NULL;
            if (b->sort_keys && m->len > 1) {
                order = (int64_t*)malloc(sizeof(int64_t) * (size_t)m->len);
                if (!order) panic_c("out of memory");
                for (int64_t i = 0; i < m->len; ++i) order[i] = i;
                g_json_sort_dict = m;
                g_json_sort_kk = kk;
                qsort(order, (size_t)m->len, sizeof(int64_t), jb_cmp_order);
            }
            jb_ch(&b->out, '{');
            for (int64_t i = 0; i < m->len; ++i) {
                int64_t e = order ? order[i] : i;
                if (i) jb_raw(&b->out, b->item_sep, b->item_sep_len);
                jb_nl(b, depth + 1);
                int64_t kv = pa_dict_key_at(m, e);
                if (kk == 's') {
                    jb_str(b, (PyAdamasStr*)kv);
                } else {
                    jb_ch(&b->out, '"');
                    jb_key_scalar(b, kv, kk);
                    jb_ch(&b->out, '"');
                }
                jb_raw(&b->out, b->key_sep, b->key_sep_len);
                jb_value(b, pa_dict_val_at(m, e), cd, cn, depth + 1);
            }
            if (m->len) jb_nl(b, depth);
            jb_ch(&b->out, '}');
            free(order);
            return;
        }
        if (k == 't') {
            PyAdamasList* l = (PyAdamasList*)v;
            size_t pos = 2;
            int64_t idx = 0;
            jb_ch(&b->out, '[');
            while (pos + 1 < n) {
                size_t cl = desc_len(d + pos);
                if (idx) jb_raw(&b->out, b->item_sep, b->item_sep_len);
                jb_nl(b, depth + 1);
                jb_value(b, l->data[idx], d + pos, cl, depth + 1);
                pos += cl;
                idx++;
            }
            if (idx) jb_nl(b, depth);
            jb_ch(&b->out, ']');
            return;
        }
        pa_raise_c("ValueError", "json: bad type descriptor");
    }
    if (t == 'i') {
        jb_i64(b, v);
        return;
    }
    if (t == 'b') {
        jb_cstr(b, v ? "true" : "false");
        return;
    }
    if (t == 'f') {
        union { int64_t i; double d; } u;
        u.i = v;
        jb_f64(b, u.d);
        return;
    }
    if (t == 's') {
        jb_str(b, (PyAdamasStr*)v);
        return;
    }
    if (t == 'n') {
        jb_cstr(b, "null");
        return;
    }
    pa_raise_c("ValueError", "json: bad type descriptor");
}

static void jb_check_nan(int64_t v, const char* d, size_t n) {
    char t = d[0];
    if (t == '(') {
        char k = d[1];
        if (k == 'l') {
            PyAdamasList* l = (PyAdamasList*)v;
            for (int64_t i = 0; i < l->len; ++i)
                jb_check_nan(l->data[i], d + 2, n - 3);
            return;
        }
        if (k == 'd') {
            PyAdamasDict* m = (PyAdamasDict*)v;
            char kk = d[2];
            for (int64_t i = 0; i < m->len; ++i) {
                if (kk == 'f') {
                    union { int64_t i; double d; } u;
                    u.i = pa_dict_key_at(m, i);
                    if (u.d != u.d || u.d > 1.7976931348623157e308 ||
                        u.d < -1.7976931348623157e308) {
                        const char* what = u.d != u.d ? "nan"
                                           : (u.d > 0 ? "inf" : "-inf");
                        char msg[96];
                        snprintf(msg, sizeof msg,
                                 "Out of range float values are not JSON compliant: %s",
                                 what);
                        pa_raise_c("ValueError", msg);
                    }
                }
                jb_check_nan(pa_dict_val_at(m, i), d + 3, n - 4);
            }
            return;
        }
        if (k == 't') {
            PyAdamasList* l = (PyAdamasList*)v;
            size_t pos = 2;
            int64_t idx = 0;
            while (pos + 1 < n) {
                size_t cl = desc_len(d + pos);
                jb_check_nan(l->data[idx], d + pos, cl);
                pos += cl;
                idx++;
            }
            return;
        }
        return;
    }
    if (t == 'f') {
        union { int64_t i; double d; } u;
        u.i = v;
        if (u.d != u.d || u.d > 1.7976931348623157e308 ||
            u.d < -1.7976931348623157e308) {
            const char* what = u.d != u.d ? "nan" : (u.d > 0 ? "inf" : "-inf");
            char msg[96];
            snprintf(msg, sizeof msg,
                     "Out of range float values are not JSON compliant: %s", what);
            pa_raise_c("ValueError", msg);
        }
    }
}

PyAdamasStr* pa_json_dumps(int64_t v, PyAdamasStr* desc, int64_t indent,
                           int64_t flags, PyAdamasList* seps) {
    if (!(flags & 4)) jb_check_nan(v, desc->data, (size_t)desc->len);
    JWriter b = {0};
    b.indent = indent;
    b.sort_keys = (flags & 1) != 0;
    b.ensure_ascii = (flags & 2) != 0;
    b.allow_nan = (flags & 4) != 0;
    if (seps) {
        if (seps->len < 2) {
            char msg[96];
            snprintf(msg, sizeof msg,
                     "not enough values to unpack (expected 2, got %lld)",
                     (long long)seps->len);
            pa_raise_c("ValueError", msg);
        }
        if (seps->len > 2) {
            char msg[96];
            snprintf(msg, sizeof msg,
                     "too many values to unpack (expected 2, got %lld)",
                     (long long)seps->len);
            pa_raise_c("ValueError", msg);
        }
        PyAdamasStr* it = (PyAdamasStr*)seps->data[0];
        PyAdamasStr* ks = (PyAdamasStr*)seps->data[1];
        b.item_sep = it->data;
        b.item_sep_len = (size_t)it->len;
        b.key_sep = ks->data;
        b.key_sep_len = (size_t)ks->len;
    } else {
        b.item_sep = indent == J_INDENT_NONE ? ", " : ",";
        b.item_sep_len = indent == J_INDENT_NONE ? 2 : 1;
        b.key_sep = ": ";
        b.key_sep_len = 2;
    }
    if (indent != J_INDENT_NONE && indent > 65536)
        pa_raise_c("ValueError", "json: indent too large");
    jb_value(&b, v, desc->data, (size_t)desc->len, 0);
    PyAdamasStr* out;
    if (b.ensure_ascii && !seps)
        out = str_new_ascii(b.out.buf ? b.out.buf : "", (int64_t)b.out.len);
    else
        out = str_new(b.out.buf ? b.out.buf : "", (int64_t)b.out.len);
    free(b.out.buf);
    return out;
}
MARK(pa_json_dumps);

int64_t pa_json_dump(int64_t value, PyAdamasStr* desc, PyAdamasFile* f, int64_t indent,
                     int64_t flags) {
    PyAdamasStr* s = pa_json_dumps(value, desc, indent, flags, NULL);
    pa_file_write(f, s);
    pa_rc_dec(s);
    return 0;
}
MARK(pa_json_dump);

static PyAdamasStr* json_dumps_any_impl(int64_t v, int64_t indent, int64_t flags) {
    if (indent != J_INDENT_NONE && indent > 65536)
        pa_raise_c("ValueError", "json: indent too large");
    JWriter b = {0};
    b.indent = indent;
    b.ensure_ascii = (flags & 2) != 0;
    b.allow_nan = 1;
    b.item_sep = indent == J_INDENT_NONE ? ", " : ",";
    b.item_sep_len = indent == J_INDENT_NONE ? 2 : 1;
    b.key_sep = ": ";
    b.key_sep_len = 2;
    jb_any_value(&b, v, 0);
    PyAdamasStr* out = b.ensure_ascii
                           ? str_new_ascii(b.out.buf ? b.out.buf : "", (int64_t)b.out.len)
                           : str_new(b.out.buf ? b.out.buf : "", (int64_t)b.out.len);
    free(b.out.buf);
    return out;
}

PyAdamasStr* pa_json_dumps_any(int64_t v, int64_t indent) {
    return json_dumps_any_impl(v, indent, 0);
}
MARK(pa_json_dumps_any);

PyAdamasStr* pa_json_dumps_any_flags(int64_t v, int64_t indent, int64_t flags) {
    return json_dumps_any_impl(v, indent, flags);
}
MARK(pa_json_dumps_any_flags);

int64_t pa_json_dump_any(int64_t v, PyAdamasFile* f, int64_t indent, int64_t flags) {
    PyAdamasStr* s = json_dumps_any_impl(v, indent, flags);
    int64_t n = pa_file_write(f, s);
    pa_rc_dec(s);
    return n;
}
MARK(pa_json_dump_any);
