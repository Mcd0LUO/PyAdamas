// Typed and dynamic JSON writers.
#include "rt_json_codec.h"
#include "rt_json_value.h"

/* INT64_MIN denotes indent=None (compact); 0/negative emit newlines. */
#define J_INDENT_NONE INT64_MIN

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

static void jb_u4(JWriter* b, uint32_t cp) {
    /* Caller guarantees cp <= 0xFFFF. */
    static const char hex[] = "0123456789abcdef";
    char tmp[6];
    tmp[0] = '\\';
    tmp[1] = 'u';
    tmp[2] = hex[(cp >> 12) & 0xF];
    tmp[3] = hex[(cp >> 8) & 0xF];
    tmp[4] = hex[(cp >> 4) & 0xF];
    tmp[5] = hex[cp & 0xF];
    jb_raw(&b->out, tmp, 6);
}

static void jb_utf8_cp(JWriter* b, uint32_t cp) {
    if (cp >= 0x10000) {
        uint32_t v = cp - 0x10000;
        jb_u4(b, 0xD800 + (v >> 10));
        jb_u4(b, 0xDC00 + (v & 0x3FF));
    } else {
        jb_u4(b, cp);
    }
}

/* ensure_ascii escapes DEL (0x7f) and non-ASCII UTF-8 (with surrogate pairs). */
static void jb_str(JWriter* b, PyAdamasStr* s) {
    jb_ch(&b->out, '"');
    const unsigned char* p = (const unsigned char*)s->data;
    int64_t n = s->len;
    int64_t i = 0;
    while (i < n) {
        /* Copy contiguous unescaped spans in bulk. */
        int64_t run = i;
        if (b->ensure_ascii) {
            while (run < n) {
                unsigned char c = p[run];
                if (c < 0x20 || c == '"' || c == '\\' || c >= 0x7f) break;
                run++;
            }
        } else {
            while (run < n) {
                unsigned char c = p[run];
                if (c < 0x20 || c == '"' || c == '\\') break;
                run++;
            }
        }
        if (run > i) {
            jb_raw(&b->out, (const char*)p + i, (size_t)(run - i));
            i = run;
            if (i >= n) break;
        }
        unsigned char c = p[i];
        if (c == '"') {
            jb_raw(&b->out, "\\\"", 2);
            i++;
        } else if (c == '\\') {
            jb_raw(&b->out, "\\\\", 2);
            i++;
        } else if (c == '\n') {
            jb_cstr(b, "\\n");
            i++;
        } else if (c == '\r') {
            jb_cstr(b, "\\r");
            i++;
        } else if (c == '\t') {
            jb_cstr(b, "\\t");
            i++;
        } else if (c == '\b') {
            jb_cstr(b, "\\b");
            i++;
        } else if (c == '\f') {
            jb_cstr(b, "\\f");
            i++;
        } else if (c < 0x20) {
            jb_u4(b, c);
            i++;
        } else if (c < 0x80) {
            if (c == 0x7f && b->ensure_ascii) jb_u4(b, 0x7f);
            else jb_ch(&b->out, (char)c);
            i++;
        } else if (!b->ensure_ascii) {
            jb_ch(&b->out, (char)c);
            i++;
        } else {
            uint32_t cp = 0;
            int extra = 0;
            if ((c & 0xE0) == 0xC0) {
                cp = c & 0x1F;
                extra = 1;
            } else if ((c & 0xF0) == 0xE0) {
                cp = c & 0x0F;
                extra = 2;
            } else if ((c & 0xF8) == 0xF0) {
                cp = c & 0x07;
                extra = 3;
            } else {
                jb_u4(b, c);
                i++;
                continue;
            }
            if (i + extra >= n) {
                jb_u4(b, c);
                i++;
                continue;
            }
            int ok = 1;
            for (int k = 1; k <= extra; ++k) {
                unsigned char cc = p[i + k];
                if ((cc & 0xC0) != 0x80) {
                    ok = 0;
                    break;
                }
                cp = (cp << 6) | (cc & 0x3F);
            }
            if (!ok) {
                jb_u4(b, c);
                i++;
                continue;
            }
            jb_utf8_cp(b, cp);
            i += extra + 1;
        }
    }
    jb_ch(&b->out, '"');
}

/* Manual itoa avoids snprintf overhead; -(v+1)+1 avoids INT64_MIN overflow. */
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

/* Negative/zero indent emits a newline without spaces (CPython semantics). */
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

/* Thread-local sort context required for concurrent M>1 sort_keys=True calls. */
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
    /* 'i' or 'b': raw int64 comparison */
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

static void jb_any_string(JWriter* b, PyAdamasStr* s) { jb_str(b, s); }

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
            jb_any_string(b, (PyAdamasStr*)(uintptr_t)v);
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
        union {
            int64_t i;
            double d;
        } u;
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

/* Pre-scan when allow_nan=False so raising never leaks a malloc'd JBuf across
   longjmp (cleanup attributes do not run on longjmp). */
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

/* flags: bit0 sort_keys, bit1 ensure_ascii, bit2 allow_nan.
   seps: borrowed tuple[str, str] or NULL for defaults. */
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
    /* ensure_ascii with default separators guarantees ASCII output, skipping
       the full codepoint scan in str_new. */
    PyAdamasStr* out;
    if (b.ensure_ascii && !seps)
        out = str_new_ascii(b.out.buf ? b.out.buf : "", (int64_t)b.out.len);
    else
        out = str_new(b.out.buf ? b.out.buf : "", (int64_t)b.out.len);
    free(b.out.buf);

    return out;
}

int64_t pa_json_dump(int64_t value, PyAdamasStr* desc, PyAdamasFile* f, int64_t indent,
                     int64_t flags) {
    PyAdamasStr* s = pa_json_dumps(value, desc, indent, flags, NULL);
    pa_file_write(f, s);
    pa_rc_dec(s);
    return 0;
}

/* Dynamic serializer for heterogeneous values. Only bit1 (ensure_ascii) of
   flags is used; non-finite floats follow CPython's allow_nan=True default. */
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

PyAdamasStr* pa_json_dumps_any_flags(int64_t v, int64_t indent, int64_t flags) {
    return json_dumps_any_impl(v, indent, flags);
}

int64_t pa_json_dump_any(int64_t v, PyAdamasFile* f, int64_t indent, int64_t flags) {
    PyAdamasStr* s = json_dumps_any_impl(v, indent, flags);
    int64_t n = pa_file_write(f, s);
    pa_rc_dec(s);
    return n;
}
