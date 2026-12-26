// rt_json.c - JSON serialization and parsing via static type descriptors
//
// Descriptor syntax:
//   i int, b bool, f float, s str, n None, u unknown (dynamic)
//   (l<d>) list, (d<k><v>) dict, (t<d>...) fixed tuple
#include "rt_internal.h"

#include <errno.h>
#include <stdlib.h>

static size_t desc_len(const char* d) {
    if (*d != '(') return 1;
    int depth = 0;
    size_t i = 0;
    do {
        if (d[i] == '(') depth++;
        else if (d[i] == ')') depth--;
        i++;
    } while (depth > 0 && d[i] != '\0');
    return i;
}

/* 't' (tuple) is a heap object; omitting it causes elem_kind=2 under
   exact-RC builds, leaking tuples because pa_rc_dec_unknown needs rc_index. */
static int desc_heap(const char* d, size_t n) {
    (void)n;
    return *d == 's' || *d == 't' || *d == '(';
}

/* INT64_MIN denotes indent=None (compact); 0/negative emit newlines. */
#define J_INDENT_NONE INT64_MIN

typedef struct {
    char* buf;
    size_t len;
    size_t cap;
    int64_t indent;
    int64_t sort_keys;
    int ensure_ascii;
    int allow_nan;
    const char* item_sep;
    size_t item_sep_len;
    const char* key_sep;
    size_t key_sep_len;
} JBuf;

/* Outlined cold growth path; NUL is added only by str_alloc_raw. */
static __attribute__((noinline)) void jb_grow(JBuf* b, size_t need) {
    size_t cap = b->cap ? b->cap : 128;
    while (need > cap) cap *= 2;
    char* nb = (char*)realloc(b->buf, cap);
    if (!nb) panic_c("out of memory");
    b->buf = nb;
    b->cap = cap;
}

static inline void jb_raw(JBuf* b, const char* p, size_t n) {
    if (b->len + n + 1 > b->cap) jb_grow(b, b->len + n + 1);
    char* dst = b->buf + b->len;
    if (n <= 8) {
        for (size_t i = 0; i < n; ++i) dst[i] = p[i];
    } else {
        memcpy(dst, p, n);
    }
    b->len += n;
}

static inline void jb_ch(JBuf* b, char c) {
    if (b->len + 2 > b->cap) jb_grow(b, b->len + 2);
    b->buf[b->len++] = c;
}

static void jb_cstr(JBuf* b, const char* s) { jb_raw(b, s, strlen(s)); }

static void jb_u4(JBuf* b, uint32_t cp) {
    /* Caller guarantees cp <= 0xFFFF. */
    static const char hex[] = "0123456789abcdef";
    char tmp[6];
    tmp[0] = '\\';
    tmp[1] = 'u';
    tmp[2] = hex[(cp >> 12) & 0xF];
    tmp[3] = hex[(cp >> 8) & 0xF];
    tmp[4] = hex[(cp >> 4) & 0xF];
    tmp[5] = hex[cp & 0xF];
    jb_raw(b, tmp, 6);
}

static void jb_utf8_cp(JBuf* b, uint32_t cp) {
    if (cp >= 0x10000) {
        uint32_t v = cp - 0x10000;
        jb_u4(b, 0xD800 + (v >> 10));
        jb_u4(b, 0xDC00 + (v & 0x3FF));
    } else {
        jb_u4(b, cp);
    }
}

/* ensure_ascii escapes DEL (0x7f) and non-ASCII UTF-8 (with surrogate pairs). */
static void jb_str(JBuf* b, PyAdamasStr* s) {
    jb_ch(b, '"');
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
            jb_raw(b, (const char*)p + i, (size_t)(run - i));
            i = run;
            if (i >= n) break;
        }
        unsigned char c = p[i];
        if (c == '"') {
            jb_raw(b, "\\\"", 2);
            i++;
        } else if (c == '\\') {
            jb_raw(b, "\\\\", 2);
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
            else jb_ch(b, (char)c);
            i++;
        } else if (!b->ensure_ascii) {
            jb_ch(b, (char)c);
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
    jb_ch(b, '"');
}

/* Manual itoa avoids snprintf overhead; -(v+1)+1 avoids INT64_MIN overflow. */
static void jb_i64(JBuf* b, int64_t v) {
    char tmp[24];
    char* p = tmp + sizeof tmp;
    uint64_t u = v < 0 ? (uint64_t)(-(v + 1)) + 1u : (uint64_t)v;
    do {
        *--p = (char)('0' + (u % 10));
        u /= 10;
    } while (u);
    if (v < 0) *--p = '-';
    jb_raw(b, p, (size_t)(tmp + sizeof tmp - p));
}

static void jb_f64(JBuf* b, double v) {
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
static void jb_nl(JBuf* b, int64_t depth) {
    if (b->indent == J_INDENT_NONE) return;
    jb_ch(b, '\n');
    int64_t n = b->indent > 0 ? b->indent * depth : 0;
    if (n > 0) {
        if (b->len + (size_t)n + 1 > b->cap) jb_grow(b, b->len + (size_t)n + 1);
        memset(b->buf + b->len, ' ', (size_t)n);
        b->len += (size_t)n;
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

static void jb_key_scalar(JBuf* b, int64_t kv, char kk) {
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

static void jb_any_value(JBuf* b, int64_t v, int64_t depth);

static void jb_value(JBuf* b, int64_t v, const char* d, size_t n, int64_t depth) {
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
            jb_ch(b, '[');
            for (int64_t i = 0; i < l->len; ++i) {
                if (i) jb_raw(b, b->item_sep, b->item_sep_len);
                jb_nl(b, depth + 1);
                jb_value(b, l->data[i], cd, cn, depth + 1);
            }
            if (l->len) jb_nl(b, depth);
            jb_ch(b, ']');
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
            jb_ch(b, '{');
            for (int64_t i = 0; i < m->len; ++i) {
                int64_t e = order ? order[i] : i;
                if (i) jb_raw(b, b->item_sep, b->item_sep_len);
                jb_nl(b, depth + 1);
                int64_t kv = pa_dict_key_at(m, e);
                if (kk == 's') {
                    jb_str(b, (PyAdamasStr*)kv);
                } else {
                    jb_ch(b, '"');
                    jb_key_scalar(b, kv, kk);
                    jb_ch(b, '"');
                }
                jb_raw(b, b->key_sep, b->key_sep_len);
                jb_value(b, pa_dict_val_at(m, e), cd, cn, depth + 1);
            }
            if (m->len) jb_nl(b, depth);
            jb_ch(b, '}');
            free(order);
            return;
        }
        if (k == 't') {
            PyAdamasList* l = (PyAdamasList*)v;
            size_t pos = 2;
            int64_t idx = 0;
            jb_ch(b, '[');
            while (pos + 1 < n) {
                size_t cl = desc_len(d + pos);
                if (idx) jb_raw(b, b->item_sep, b->item_sep_len);
                jb_nl(b, depth + 1);
                jb_value(b, l->data[idx], d + pos, cl, depth + 1);
                pos += cl;
                idx++;
            }
            if (idx) jb_nl(b, depth);
            jb_ch(b, ']');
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
    JBuf b = {0};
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
        out = str_new_ascii(b.buf ? b.buf : "", (int64_t)b.len);
    else
        out = str_new(b.buf ? b.buf : "", (int64_t)b.len);
    free(b.buf);

    return out;
}

/* Dynamic serializer for heterogeneous values. Only bit1 (ensure_ascii) of
   flags is used; non-finite floats follow CPython's allow_nan=True default. */
static PyAdamasStr* json_dumps_any_impl(int64_t v, int64_t indent, int64_t flags) {
    if (indent != J_INDENT_NONE && indent > 65536)
        pa_raise_c("ValueError", "json: indent too large");
    JBuf b = {0};
    b.indent = indent;
    b.ensure_ascii = (flags & 2) != 0;
    b.allow_nan = 1;
    b.item_sep = indent == J_INDENT_NONE ? ", " : ",";
    b.item_sep_len = indent == J_INDENT_NONE ? 2 : 1;
    b.key_sep = ": ";
    b.key_sep_len = 2;
    jb_any_value(&b, v, 0);
    PyAdamasStr* out = b.ensure_ascii
                           ? str_new_ascii(b.buf ? b.buf : "", (int64_t)b.len)
                           : str_new(b.buf ? b.buf : "", (int64_t)b.len);
    free(b.buf);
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

typedef struct {
    const char* p;
    const char* end;
    const char* start;
} JP;

/* Format syntax errors like CPython JSONDecodeError (raised as ValueError). */
static _Noreturn void jp_fail_at(JP* s, const char* pos, const char* what) {
    long long idx = (long long)(pos - s->start);
    int line = 1;
    long long lastnl = -1;
    for (const char* q = s->start; q < pos; ++q) {
        if (*q == '\n') {
            ++line;
            lastnl = (long long)(q - s->start);
        }
    }
    long long col = idx - lastnl;
    char msg[320];
    snprintf(msg, sizeof msg, "%s: line %d column %lld (char %lld)", what, line,
             col, idx);
    pa_raise_c("ValueError", msg);
}

static _Noreturn void jp_fail_type(JP* s, const char* what) {
    char msg[256];
    snprintf(msg, sizeof msg, "json: %s at offset %lld", what,
             (long long)(s->p - s->start));
    pa_raise_c("ValueError", msg);
}

static int jp_other_value_start(char c) {
    return c == '"' || (c >= '0' && c <= '9') || c == '-' || c == '[' ||
           c == '{' || c == 'n';
}

/* Only actual "null" counts as a mismatched value; bare '-' or "nan" are syntax errors. */
static int jp_nonnum_value_start(JP* s) {
    if (s->p >= s->end) return 0;
    char c = *s->p;
    if (c == 'n')
        return s->end - s->p >= 4 && strncmp(s->p, "null", 4) == 0;
    return c == '"' || (c >= '0' && c <= '9') || c == '[' || c == '{';
}

static void jp_ws(JP* s) {
    while (s->p < s->end &&
           (*s->p == ' ' || *s->p == '\t' || *s->p == '\n' || *s->p == '\r'))
        s->p++;
}

static void jp_open(JP* s, char c, const char* typed_what) {
    jp_ws(s);
    if (s->p < s->end && *s->p == c) {
        s->p++;
        return;
    }
    if (s->p < s->end && jp_other_value_start(*s->p)) jp_fail_type(s, typed_what);
    jp_fail_at(s, s->p, "Expecting value");
}

static void jp_utf8_put(JBuf* b, uint32_t cp) {
    if (cp < 0x80) {
        jb_ch(b, (char)cp);
    } else if (cp < 0x800) {
        jb_ch(b, (char)(0xC0 | (cp >> 6)));
        jb_ch(b, (char)(0x80 | (cp & 0x3F)));
    } else if (cp < 0x10000) {
        jb_ch(b, (char)(0xE0 | (cp >> 12)));
        jb_ch(b, (char)(0x80 | ((cp >> 6) & 0x3F)));
        jb_ch(b, (char)(0x80 | (cp & 0x3F)));
    } else {
        jb_ch(b, (char)(0xF0 | (cp >> 18)));
        jb_ch(b, (char)(0x80 | ((cp >> 12) & 0x3F)));
        jb_ch(b, (char)(0x80 | ((cp >> 6) & 0x3F)));
        jb_ch(b, (char)(0x80 | (cp & 0x3F)));
    }
}

static int jp_hexval(char h) {
    if (h >= '0' && h <= '9') return h - '0';
    if (h >= 'a' && h <= 'f') return h - 'a' + 10;
    if (h >= 'A' && h <= 'F') return h - 'A' + 10;
    return -1;
}

/* Two-pass string decoder: validate and measure before allocating JBuf so
   invalid escapes never leak across longjmp. */
static PyAdamasStr* jp_string(JP* s, int key_ctx) {
    jp_ws(s);
    const char* strstart = s->p;
    if (s->p >= s->end || *s->p != '"') {
        if (key_ctx)
            jp_fail_at(s, s->p,
                       "Expecting property name enclosed in double quotes");
        if (s->p < s->end && jp_other_value_start(*s->p))
            jp_fail_type(s, "expected string");
        jp_fail_at(s, s->p, "Expecting value");
    }
    s->p++;
    const char* body = s->p;
    const char* q = body;
    int has_esc = 0;
    int has_high = 0;
    size_t dlen = 0;
    while (q < s->end) {
        unsigned char c = (unsigned char)*q;
        if (c == '"') break;
        if (c < 0x20) jp_fail_at(s, q, "Invalid control character at");
        if (c == '\\') {
            has_esc = 1;
            s->p = q;
            if (q + 1 >= s->end)
                jp_fail_at(s, strstart, "Unterminated string starting at");
            char e = q[1];
            if (e == 'u') {
                const char* upos = q + 1;
                if (s->end - (q + 2) < 4)
                    jp_fail_at(s, upos, "Invalid \\uXXXX escape");
                uint32_t cp = 0;
                for (int i = 0; i < 4; ++i) {
                    int d = jp_hexval(q[2 + i]);
                    if (d < 0) jp_fail_at(s, upos, "Invalid \\uXXXX escape");
                    cp = cp * 16 + (uint32_t)d;
                }
                q += 6;
                if (cp >= 0xD800 && cp <= 0xDBFF) {
                    if (s->end - q >= 6 && q[0] == '\\' && q[1] == 'u') {
                        const char* lpos = q + 1;
                        uint32_t lo = 0;
                        for (int i = 0; i < 4; ++i) {
                            int d = jp_hexval(q[2 + i]);
                            if (d < 0)
                                jp_fail_at(s, lpos, "Invalid \\uXXXX escape");
                            lo = lo * 16 + (uint32_t)d;
                        }
                        if (lo < 0xDC00 || lo > 0xDFFF)
                            jp_fail_type(s, "invalid surrogate pair");
                        q += 6;
                        dlen += 4;
                    } else {
                        /* UTF-8 strings cannot represent lone surrogates. */
                        jp_fail_type(s, "unpaired surrogate");
                    }
                } else if (cp >= 0xDC00 && cp <= 0xDFFF) {
                    jp_fail_type(s, "unpaired surrogate");
                } else {
                    dlen += cp < 0x80 ? 1 : (cp < 0x800 ? 2 : 3);
                }
            } else if (e == '"' || e == '\\' || e == '/' || e == 'b' ||
                       e == 'f' || e == 'n' || e == 'r' || e == 't') {
                q += 2;
                dlen += 1;
            } else {
                jp_fail_at(s, q, "Invalid \\escape");
            }
            continue;
        }
        if (c >= 0x80) has_high = 1;
        dlen += 1;
        q++;
    }
    if (q >= s->end) jp_fail_at(s, strstart, "Unterminated string starting at");
    s->p = q + 1;
    if (!has_esc) {
        return has_high ? str_new(body, (int64_t)(q - body))
                        : str_new_ascii(body, (int64_t)(q - body));
    }
    JBuf b = {0};
    jb_grow(&b, dlen + 1);
    const char* r = body;
    while (r < q) {
        if ((unsigned char)*r != '\\') {
            const char* run = r + 1;
            while (run < q && (unsigned char)*run != '\\') run++;
            jb_raw(&b, r, (size_t)(run - r));
            r = run;
            continue;
        }
        char e = r[1];
        r += 2;
        switch (e) {
            case '"': jb_ch(&b, '"'); break;
            case '\\': jb_ch(&b, '\\'); break;
            case '/': jb_ch(&b, '/'); break;
            case 'b': jb_ch(&b, '\b'); break;
            case 'f': jb_ch(&b, '\f'); break;
            case 'n': jb_ch(&b, '\n'); break;
            case 'r': jb_ch(&b, '\r'); break;
            case 't': jb_ch(&b, '\t'); break;
            default: {
                uint32_t cp = 0;
                for (int i = 0; i < 4; ++i)
                    cp = cp * 16 + (uint32_t)jp_hexval(r[i]);
                r += 4;
                if (cp >= 0xD800 && cp <= 0xDBFF) {
                    uint32_t lo = 0;
                    for (int i = 0; i < 4; ++i)
                        lo = lo * 16 + (uint32_t)jp_hexval(r[2 + i]);
                    r += 6;
                    cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
                }
                jp_utf8_put(&b, cp);
                break;
            }
        }
    }
    PyAdamasStr* out = str_new(b.buf, (int64_t)b.len);
    free(b.buf);
    return out;
}

/* Scan the longest strict JSON number prefix; leaves invalid suffixes (e.g.
   trailing '.') for the caller to report. */
static size_t jp_num_scan(JP* s, int* isfloat) {
    const char* p = s->p;
    const char* end = s->end;
    const char* start = p;
    *isfloat = 0;
    if (p < end && *p == '-') p++;
    if (p >= end) return 0;
    if (*p == '0') {
        p++;
    } else if (*p >= '1' && *p <= '9') {
        while (p < end && *p >= '0' && *p <= '9') p++;
    } else {
        return 0;
    }
    if (p < end && *p == '.' && p + 1 < end && p[1] >= '0' && p[1] <= '9') {
        *isfloat = 1;
        p += 2;
        while (p < end && *p >= '0' && *p <= '9') p++;
    }
    if (p < end && (*p == 'e' || *p == 'E')) {
        const char* q = p + 1;
        if (q < end && (*q == '+' || *q == '-')) q++;
        if (q < end && *q >= '0' && *q <= '9') {
            *isfloat = 1;
            p = q + 1;
            while (p < end && *p >= '0' && *p <= '9') p++;
        }
    }
    return (size_t)(p - start);
}

static int64_t jp_int(JP* s) {
    jp_ws(s);
    const char* start = s->p;
    int isfloat = 0;
    size_t n = jp_num_scan(s, &isfloat);
    if (n == 0) {
        if (jp_nonnum_value_start(s))
            jp_fail_type(s, "expected integer");
        jp_fail_at(s, s->p, "Expecting value");
    }
    if (isfloat) jp_fail_type(s, "expected integer");
    /* 19 digits < 2^64, so uint64 accumulation never wraps before limit check. */
    int neg = start[0] == '-';
    size_t digits = n - (neg ? 1u : 0u);
    if (digits > 19) jp_fail_type(s, "integer out of int64 range");
    uint64_t u = 0;
    for (size_t i = neg ? 1u : 0u; i < n; ++i)
        u = u * 10 + (uint64_t)(start[i] - '0');
    uint64_t limit = neg ? 9223372036854775808ULL : 9223372036854775807ULL;
    if (u > limit) jp_fail_type(s, "integer out of int64 range");
    s->p = start + n;
    /* -(int64_t)(u - 1) - 1 produces INT64_MIN without signed overflow. */
    return neg ? -(int64_t)(u - 1) - 1 : (int64_t)u;
}

static double jp_float(JP* s) {
    jp_ws(s);
    if (s->end - s->p >= 3 && strncmp(s->p, "NaN", 3) == 0) {
        s->p += 3;
        return (double)NAN;
    }
    if (s->end - s->p >= 8 && strncmp(s->p, "Infinity", 8) == 0) {
        s->p += 8;
        return (double)INFINITY;
    }
    if (s->end - s->p >= 9 && strncmp(s->p, "-Infinity", 9) == 0) {
        s->p += 9;
        return -(double)INFINITY;
    }
    const char* start = s->p;
    int isfloat = 0;
    size_t n = jp_num_scan(s, &isfloat);
    if (n == 0) {
        if (jp_nonnum_value_start(s))
            jp_fail_type(s, "expected float");
        jp_fail_at(s, s->p, "Expecting value");
    }
    char buf[64];
    char* big = NULL;
    char* tok = buf;
    if (n >= sizeof buf) {
        big = (char*)malloc(n + 1);
        if (!big) panic_c("out of memory");
        tok = big;
    }
    memcpy(tok, start, n);
    tok[n] = '\0';
    double v = strtod(tok, NULL);
    free(big);
    s->p = start + n;
    return v;
}

static int64_t jp_bool(JP* s) {
    jp_ws(s);
    if (s->end - s->p >= 4 && strncmp(s->p, "true", 4) == 0) {
        s->p += 4;
        return 1;
    }
    if (s->end - s->p >= 5 && strncmp(s->p, "false", 5) == 0) {
        s->p += 5;
        return 0;
    }
    if (s->p < s->end && jp_other_value_start(*s->p))
        jp_fail_type(s, "expected bool");
    jp_fail_at(s, s->p, "Expecting value");
}

static int64_t jp_value(JP* s, const char* d, size_t n) {
    jp_ws(s);
    char t = d[0];
    if (t == '(') {
        char k = d[1];
        if (k == 'l') {
            const char* cd = d + 2;
            size_t cn = n - 3;
            int kind = desc_heap(cd, cn) ? 1 : 0;
            PyAdamasList* out = pa_list_new(0, kind);
            /* Temp stack guards exception paths; PA_PIN_SCOPE guards GC across returns. */
            pa_rc_temp(out);
            PA_PIN_SCOPE(out);
            jp_open(s, '[', "expected list");
            jp_ws(s);
            if (s->p < s->end && *s->p == ']') {
                s->p++;
                PA_PIN_RELEASE(out);
                pa_rc_temp_take(out);
                return (int64_t)out;
            }
            for (;;) {
                int64_t v = jp_value(s, cd, cn);
                pa_list_append(out, v, kind);
                jp_ws(s);
                if (s->p < s->end && *s->p == ',') {
                    const char* comma = s->p;
                    s->p++;
                    jp_ws(s);
                    if (s->p < s->end && *s->p == ']')
                        jp_fail_at(s, comma,
                                   "Illegal trailing comma before end of array");
                    continue;
                }
                break;
            }
            if (s->p >= s->end || *s->p != ']')
                jp_fail_at(s, s->p, "Expecting ',' delimiter");
            s->p++;
            PA_PIN_RELEASE(out);
            pa_rc_temp_take(out);
            return (int64_t)out;
        }
        if (k == 'd') {
            if (d[2] != 's') pa_raise_c("ValueError", "json: bad type descriptor");
            const char* cd = d + 3;
            size_t cn = n - 4;
            int vown = desc_heap(cd, cn) ? 1 : 0;
            PyAdamasDict* out = pa_dict_new(1, 1, vown, -1, -1);
            pa_rc_temp(out);
            PA_PIN_SCOPE(out);
            jp_open(s, '{', "expected dict");
            jp_ws(s);
            if (s->p < s->end && *s->p == '}') {
                s->p++;
                PA_PIN_RELEASE(out);
                pa_rc_temp_take(out);
                return (int64_t)out;
            }
            for (;;) {
                PyAdamasStr* key = jp_string(s, 1);
                PA_PIN_SCOPE(key);
                jp_ws(s);
                if (s->p >= s->end || *s->p != ':')
                    jp_fail_at(s, s->p, "Expecting ':' delimiter");
                s->p++;
                int64_t v = jp_value(s, cd, cn);
                pa_dict_set(out, (int64_t)key, v);
                jp_ws(s);
                if (s->p < s->end && *s->p == ',') {
                    const char* comma = s->p;
                    s->p++;
                    jp_ws(s);
                    if (s->p < s->end && *s->p == '}')
                        jp_fail_at(s, comma,
                                   "Illegal trailing comma before end of object");
                    continue;
                }
                break;
            }
            if (s->p >= s->end || *s->p != '}')
                jp_fail_at(s, s->p, "Expecting ',' delimiter");
            s->p++;
            PA_PIN_RELEASE(out);
            pa_rc_temp_take(out);
            return (int64_t)out;
        }
        if (k == 't') {
            size_t pos = 2;
            int64_t count = 0;
            int any_heap = 0;
            int all_heap = 1;
            while (pos + 1 < n) {
                size_t cl = desc_len(d + pos);
                count++;
                if (desc_heap(d + pos, cl))
                    any_heap = 1;
                else
                    all_heap = 0;
                pos += cl;
            }
            int kind = all_heap ? 1 : (any_heap ? 2 : 0);
            PyAdamasList* out = pa_list_new(count, kind);
            pa_rc_temp(out);
            PA_PIN_SCOPE(out);
            jp_open(s, '[', "expected tuple");
            pos = 2;
            int64_t idx = 0;
            jp_ws(s);
            if (s->p < s->end && *s->p == ']') {
                if (count != 0) jp_fail_type(s, "tuple length mismatch");
                s->p++;
                PA_PIN_RELEASE(out);
                pa_rc_temp_take(out);
                return (int64_t)out;
            }
            for (;;) {
                if (idx >= count) jp_fail_type(s, "tuple length mismatch");
                {
                    size_t cl = desc_len(d + pos);
                    int64_t v = jp_value(s, d + pos, cl);
                    pa_list_append(out, v, kind);
                    pos += cl;
                }
                idx++;
                jp_ws(s);
                if (s->p < s->end && *s->p == ',') {
                    const char* comma = s->p;
                    s->p++;
                    jp_ws(s);
                    if (s->p < s->end && *s->p == ']')
                        jp_fail_at(s, comma,
                                   "Illegal trailing comma before end of array");
                    continue;
                }
                break;
            }
            if (s->p >= s->end || *s->p != ']')
                jp_fail_at(s, s->p, "Expecting ',' delimiter");
            s->p++;
            if (idx != count) jp_fail_type(s, "tuple length mismatch");
            PA_PIN_RELEASE(out);
            pa_rc_temp_take(out);
            return (int64_t)out;
        }
        pa_raise_c("ValueError", "json: bad type descriptor");
    }
    if (t == 's') return (int64_t)jp_string(s, 0);
    if (t == 'i') return jp_int(s);
    if (t == 'f') {
        union {
            int64_t i;
            double d;
        } u;
        u.d = jp_float(s);
        return u.i;
    }
    if (t == 'b') return jp_bool(s);
    if (t == 'n') {
        jp_ws(s);
        if (s->end - s->p >= 4 && strncmp(s->p, "null", 4) == 0) {
            s->p += 4;
            return 0;
        }
        if (s->p < s->end && jp_other_value_start(*s->p))
            jp_fail_type(s, "expected null");
        jp_fail_at(s, s->p, "Expecting value");
    }
    pa_raise_c("ValueError", "json: bad type descriptor");
}


int64_t pa_json_dump(int64_t value, PyAdamasStr* desc, PyAdamasFile* f, int64_t indent,
                     int64_t flags) {
    PyAdamasStr* s = pa_json_dumps(value, desc, indent, flags, NULL);
    pa_file_write(f, s);
    pa_rc_dec(s);
    return 0;
}

int64_t pa_json_load(PyAdamasFile* f) {
    PyAdamasStr* text = pa_file_read(f, -1);
    int64_t v = pa_json_parse(text);
    pa_rc_dec(text);
    return v;
}
int64_t pa_json_loads(PyAdamasStr* text, PyAdamasStr* desc) {
    JP s = {text->data, text->data + text->len, text->data};
    int64_t v = jp_value(&s, desc->data, (size_t)desc->len);
    jp_ws(&s);
    if (s.p != s.end) jp_fail_at(&s, s.p, "Extra data");
    return v;
}

/* Dynamic JSON (json.parse / json.stringify / json.* helpers).
   null and bool are boxed (PYADAMAS_RC_JSONNULL / JSONBOOL) so they remain
   distinguishable from raw 0/1 ints inside untagged unknown containers.
   Recursion depth is capped at JSON_DYN_MAX_DEPTH. */

enum {
    /* Must match JSONOP_* in src/lower_import_misc.cpp. */
    JSONOP_GET = 1,
    JSONOP_GET_OR = 2,
    JSONOP_HAS = 3,
    JSONOP_LEN = 4,
    JSONOP_KEYS = 5,
    JSONOP_TYPE = 6,
    JSONOP_IS_NULL = 7,
    JSONOP_AS_STR = 8,
    JSONOP_AS_INT = 9,
    JSONOP_AS_FLOAT = 10,
    JSONOP_AS_BOOL = 11,
    JSONOP_NULL = 12,
    JSONOP_BOOL = 13,
    JSONOP_AS_DICT = 14,
    JSONOP_AS_LIST = 15,
    JSONOP_PATH = 16,
};

#define JSON_DYN_MAX_DEPTH 512

enum {
    JC_NONHEAP = 0,
    JC_NULL,
    JC_BOOL,
    JC_STR,
    JC_FLOAT,
    JC_LIST,
    JC_DICT,
    JC_BIG,
    JC_INTBOX,
    JC_OTHER,
};

static int json_classify(int64_t v) {
    if (!pa_unknown_is_heap(v)) return JC_NONHEAP;
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_JSONNULL: return JC_NULL;
        case PYADAMAS_RC_JSONBOOL: return JC_BOOL;
        case PYADAMAS_RC_STR: return JC_STR;
        case PYADAMAS_RC_CPYFLOAT: return JC_FLOAT;
        case PYADAMAS_RC_LIST: return JC_LIST;
        case PYADAMAS_RC_DICT: return JC_DICT;
        case PYADAMAS_RC_BIGINT: return JC_BIG;
        case PYADAMAS_RC_ANYINT: return JC_INTBOX;
        default: return JC_OTHER;
    }
}

static int64_t json_null_new(void) { return pa_dyn_none(); }

static int64_t json_bool_new(int64_t v) {
    return pa_dyn_bool(v != 0);
}

static int64_t json_bool_payload(int64_t v) { return *(int64_t*)(uintptr_t)v; }

static int64_t jp_dyn_value(JP* s, int64_t depth);

static int64_t jp_dyn_object(JP* s, int64_t depth) {
    PyAdamasDict* out = pa_dict_new(1, 1, 2, -1, -1);
    pa_rc_temp(out);
    PA_PIN_SCOPE(out);
    jp_open(s, '{', "expected dict");
    jp_ws(s);
    if (s->p < s->end && *s->p == '}') {
        s->p++;
        PA_PIN_RELEASE(out);
        pa_rc_temp_take(out);
        return (int64_t)out;
    }
    for (;;) {
        PyAdamasStr* key = jp_string(s, 1);
        PA_PIN_SCOPE(key);
        /* Guard key on temp stack until pa_dict_set takes ownership. */
        pa_rc_temp(key);
        jp_ws(s);
        if (s->p >= s->end || *s->p != ':')
            jp_fail_at(s, s->p, "Expecting ':' delimiter");
        s->p++;
        int64_t v = jp_dyn_value(s, depth + 1);
        pa_dict_set(out, (int64_t)key, v);
        pa_rc_temp_take(key);
        jp_ws(s);
        if (s->p < s->end && *s->p == ',') {
            const char* comma = s->p;
            s->p++;
            jp_ws(s);
            if (s->p < s->end && *s->p == '}')
                jp_fail_at(s, comma, "Illegal trailing comma before end of object");
            continue;
        }
        break;
    }
    if (s->p >= s->end || *s->p != '}')
        jp_fail_at(s, s->p, "Expecting ',' delimiter");
    s->p++;
    PA_PIN_RELEASE(out);
    pa_rc_temp_take(out);
    return (int64_t)out;
}

static int64_t jp_dyn_array(JP* s, int64_t depth) {
    PyAdamasList* out = pa_list_new(0, 2);
    pa_rc_temp(out);
    PA_PIN_SCOPE(out);
    jp_open(s, '[', "expected list");
    jp_ws(s);
    if (s->p < s->end && *s->p == ']') {
        s->p++;
        PA_PIN_RELEASE(out);
        pa_rc_temp_take(out);
        return (int64_t)out;
    }
    for (;;) {
        int64_t v = jp_dyn_value(s, depth + 1);
        pa_list_append(out, v, 2);
        jp_ws(s);
        if (s->p < s->end && *s->p == ',') {
            const char* comma = s->p;
            s->p++;
            jp_ws(s);
            if (s->p < s->end && *s->p == ']')
                jp_fail_at(s, comma, "Illegal trailing comma before end of array");
            continue;
        }
        break;
    }
    if (s->p >= s->end || *s->p != ']')
        jp_fail_at(s, s->p, "Expecting ',' delimiter");
    s->p++;
    PA_PIN_RELEASE(out);
    pa_rc_temp_take(out);
    return (int64_t)out;
}

static int64_t jp_dyn_number(JP* s) {
    const char* start = s->p;
    int isfloat = 0;
    size_t n = jp_num_scan(s, &isfloat);
    if (n == 0) jp_fail_at(s, s->p, "Expecting value");
    if (!isfloat) {
        int neg = start[0] == '-';
        size_t digits = n - (neg ? 1u : 0u);
        if (digits > 19) jp_fail_type(s, "integer out of int64 range");
        uint64_t u = 0;
        for (size_t i = neg ? 1u : 0u; i < n; ++i)
            u = u * 10 + (uint64_t)(start[i] - '0');
        uint64_t limit = neg ? 9223372036854775808ULL : 9223372036854775807ULL;
        if (u > limit) jp_fail_type(s, "integer out of int64 range");
        s->p = start + n;
        return neg ? -(int64_t)(u - 1) - 1 : (int64_t)u;
    }
    char buf[64];
    char* big = NULL;
    char* tok = buf;
    if (n >= sizeof buf) {
        big = (char*)malloc(n + 1);
        if (!big) panic_c("out of memory");
        tok = big;
    }
    memcpy(tok, start, n);
    tok[n] = '\0';
    double d = strtod(tok, NULL);
    free(big);
    s->p = start + n;
    return pa_any_from_f64(d);
}

static int64_t jp_dyn_literal(JP* s) {
    if (s->end - s->p >= 4 && strncmp(s->p, "true", 4) == 0) {
        s->p += 4;
        return json_bool_new(1);
    }
    if (s->end - s->p >= 5 && strncmp(s->p, "false", 5) == 0) {
        s->p += 5;
        return json_bool_new(0);
    }
    if (s->end - s->p >= 4 && strncmp(s->p, "null", 4) == 0) {
        s->p += 4;
        return json_null_new();
    }
    jp_fail_at(s, s->p, "Expecting value");
}

static int64_t jp_dyn_value(JP* s, int64_t depth) {
    if (depth > JSON_DYN_MAX_DEPTH) {
        char msg[96];
        snprintf(msg, sizeof msg, "maximum nesting depth exceeded (%d)",
                 (int)JSON_DYN_MAX_DEPTH);
        pa_raise_c("ValueError", msg);
    }
    jp_ws(s);
    if (s->p >= s->end) jp_fail_at(s, s->p, "Expecting value");
    char c = *s->p;
    if (c == '{') return jp_dyn_object(s, depth);
    if (c == '[') return jp_dyn_array(s, depth);
    if (c == '"') return (int64_t)jp_string(s, 0);
    if (c == 't' || c == 'f' || c == 'n') return jp_dyn_literal(s);
    if (c == 'N' || c == 'I' || (c == '-' && s->end - s->p >= 9 &&
                                 strncmp(s->p, "-Infinity", 9) == 0))
        return pa_any_from_f64(jp_float(s));
    if (c == '-' || (c >= '0' && c <= '9')) return jp_dyn_number(s);
    jp_fail_at(s, s->p, "Expecting value");
}

int64_t pa_json_parse(PyAdamasStr* text) {
    JP s = {text->data, text->data + text->len, text->data};
    int64_t v = jp_dyn_value(&s, 0);
    jp_ws(&s);
    if (s.p != s.end) jp_fail_at(&s, s.p, "Extra data");
    return v;
}

static void jb_any_string(JBuf* b, PyAdamasStr* s) { jb_str(b, s); }

static void jb_any_value(JBuf* b, int64_t v, int64_t depth) {
    if (pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    else if (pa_nanbox_is_imm(v)) {
        const int64_t p = pa_nanbox_imm_payload(v);
        if (p == 0) { jb_cstr(b, "null"); return; }
        jb_cstr(b, p == 2 ? "true" : "false");
        return;
    }
    if (depth > JSON_DYN_MAX_DEPTH) {
        char msg[96];
        snprintf(msg, sizeof msg, "maximum nesting depth exceeded (%d)",
                 (int)JSON_DYN_MAX_DEPTH);
        pa_raise_c("ValueError", msg);
    }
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
            jb_raw(b, t->data, (size_t)t->len);
            pa_rc_dec(t);
            return;
        }
        case JC_INTBOX:
            jb_i64(b, *(int64_t*)(uintptr_t)v);
            return;
        case JC_LIST: {
            PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
            jb_ch(b, '[');
            for (int64_t i = 0; i < l->len; ++i) {
                if (i) jb_raw(b, b->item_sep, b->item_sep_len);
                jb_nl(b, depth + 1);
                jb_any_value(b, l->data[i], depth + 1);
            }
            if (l->len) jb_nl(b, depth);
            jb_ch(b, ']');
            return;
        }
        case JC_DICT: {
            PyAdamasDict* m = (PyAdamasDict*)(uintptr_t)v;
            jb_ch(b, '{');
            for (int64_t i = 0; i < m->len; ++i) {
                if (i) jb_raw(b, b->item_sep, b->item_sep_len);
                jb_nl(b, depth + 1);
                int64_t kv = pa_dict_key_at(m, i);
                if (m->key_kind == 1 ||
                    (m->key_kind == 3 && pa_unknown_is_heap(kv) &&
                     json_classify(kv) == JC_STR)) {
                    jb_str(b, (PyAdamasStr*)(uintptr_t)kv);
                } else if (m->key_kind == 2) {
                    double kd;
                    memcpy(&kd, &kv, sizeof kd);
                    jb_ch(b, '"');
                    jb_f64(b, kd);
                    jb_ch(b, '"');
                } else {
                    int64_t ik = 0;
                    if (pa_any_int_box_value(kv, &ik)) kv = ik;
                    jb_ch(b, '"');
                    jb_i64(b, kv);
                    jb_ch(b, '"');
                }
                jb_raw(b, b->key_sep, b->key_sep_len);
                jb_any_value(b, pa_dict_val_at(m, i), depth + 1);
            }
            if (m->len) jb_nl(b, depth);
            jb_ch(b, '}');
            return;
        }
        default:
            pa_raise_c("TypeError", "json.stringify: object is not JSON serializable");
    }
}

static _Noreturn void json_type_error(const char* fname, const char* what) {
    char msg[160];
    snprintf(msg, sizeof msg, "json.%s(): %s", fname, what);
    pa_raise_c("TypeError", msg);
}

/* Returns an owned ref in *found==1 case. */
static int64_t json_get_value(int64_t v, int64_t key, int* found, int has_def,
                              int64_t def) {
    (void)def;
    int64_t kbox = 0;
    if (pa_any_int_box_value(key, &kbox)) key = kbox;
    int jc = json_classify(v);
    if (jc == JC_DICT) {
        PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)v;
        int kh = (int)d->key_kind;
        if (kh == 1) {
            if (json_classify(key) != JC_STR) {
                if (has_def) { *found = 0; return 0; }
                json_type_error("get", "object keys are strings");
            }
        } else if (kh == 0 || kh == 2) {
            if (pa_unknown_is_heap(key)) {
                if (has_def) { *found = 0; return 0; }
                json_type_error("get", "object keys are ints");
            }
        }
        int64_t out = 0;
        if (pa_dict_try_get(d, key, &out)) {
            *found = 1;
            pa_rc_inc_unknown(out);
            return out;
        }
        *found = 0;
        return 0;
    }
    if (jc == JC_LIST) {
        if (pa_unknown_is_heap(key)) {
            if (has_def) { *found = 0; return 0; }
            json_type_error("get", "array index must be an int");
        }
        PyAdamasList* l = (PyAdamasList*)(uintptr_t)v;
        int64_t i = key;
        if (i < 0) i += l->len;
        if (i < 0 || i >= l->len) { *found = 0; return 0; }
        *found = 1;
        int64_t out = pa_list_get(l, i);
        pa_rc_inc_unknown(out);
        return out;
    }
    if (jc == JC_STR) {
        if (pa_unknown_is_heap(key)) {
            if (has_def) { *found = 0; return 0; }
            json_type_error("get", "string index must be an int");
        }
        PyAdamasStr* s = (PyAdamasStr*)(uintptr_t)v;
        if (key < -s->pub || key >= s->pub) { *found = 0; return 0; }
        *found = 1;
        return (int64_t)pa_str_char_at(s, key);
    }
    if (has_def) { *found = 0; return 0; }
    json_type_error("get", "value is not an object or array");
}

static int64_t json_get_op(int64_t v, int64_t key, int has_def, int64_t def,
                           int fname_kind) {
    int found = 0;
    int64_t r = json_get_value(v, key, &found, has_def, def);
    if (found) return r;
    if (has_def) {
        pa_rc_inc_unknown(def);
        return def;
    }
    if (fname_kind == 1) {
        return 0;
    }
    if (json_classify(v) == JC_LIST) {
        pa_raise_c("IndexError", "json.get(): array index out of range");
    }
    if (json_classify(v) == JC_DICT) {
        pa_raise_c("KeyError", "json.get(): key not found");
    }
    json_type_error("get", "value is not an object or array");
}

static int64_t json_as_int(int64_t v) {
    int jc = json_classify(v);
    if (jc == JC_NONHEAP) return v;
    if (jc == JC_INTBOX) return *(int64_t*)(uintptr_t)v;
    if (jc == JC_BOOL) return json_bool_payload(v);
    json_type_error("as_int", "value is not an int");
}

static double json_as_double(int64_t v) {
    int jc = json_classify(v);
    if (jc == JC_NONHEAP) return (double)v;
    if (jc == JC_INTBOX) return (double)*(int64_t*)(uintptr_t)v;
    if (jc == JC_BOOL) return (double)json_bool_payload(v);
    if (jc == JC_FLOAT) {
        double d;
        memcpy(&d, (void*)(uintptr_t)v, sizeof d);
        return d;
    }
    json_type_error("as_float", "value is not a number");
}

static int64_t json_truthy(int64_t v) {
    int jc = json_classify(v);
    switch (jc) {
        case JC_NONHEAP: return v != 0;
        case JC_NULL: return 0;
        case JC_BOOL: return json_bool_payload(v) != 0;
        case JC_STR: return ((PyAdamasStr*)(uintptr_t)v)->len != 0;
        case JC_LIST: return ((PyAdamasList*)(uintptr_t)v)->len != 0;
        case JC_DICT: return ((PyAdamasDict*)(uintptr_t)v)->len != 0;
        case JC_FLOAT: {
            double d;
            memcpy(&d, (void*)(uintptr_t)v, sizeof d);
            return d != 0.0;
        }
        case JC_BIG: return pa_big_truth((PyAdamasBig*)(uintptr_t)v);
        case JC_INTBOX: return *(int64_t*)(uintptr_t)v != 0;
        default: return 1;
    }
}

static int64_t json_type_name(int64_t v) {
    const char* name = "unknown";
    switch (json_classify(v)) {
        case JC_NONHEAP: name = "int"; break;
        case JC_NULL: name = "null"; break;
        case JC_BOOL: name = "bool"; break;
        case JC_STR: name = "str"; break;
        case JC_FLOAT: name = "float"; break;
        case JC_LIST: name = "list"; break;
        case JC_DICT: name = "dict"; break;
        case JC_BIG: name = "int"; break;
        case JC_INTBOX: name = "int"; break;
        default: name = "unknown"; break;
    }
    return (int64_t)str_new_ascii(name, (int64_t)strlen(name));
}

static int64_t json_len_op(int64_t v) {
    switch (json_classify(v)) {
        case JC_STR: return ((PyAdamasStr*)(uintptr_t)v)->pub;
        case JC_LIST: return ((PyAdamasList*)(uintptr_t)v)->len;
        case JC_DICT: return ((PyAdamasDict*)(uintptr_t)v)->len;
        case JC_BIG: return 1;
        case JC_INTBOX: return 1;
        default: json_type_error("len", "value has no len()");
    }
}

int64_t pa_json_op(int64_t op, int64_t a, int64_t b, int64_t c) {
    switch (op) {
        case JSONOP_GET:
            return json_get_op(a, b, 0, 0, 0);
        case JSONOP_GET_OR:
            return json_get_op(a, b, 1, c, 0);
        case JSONOP_HAS:
            return json_get_op(a, b, 0, 0, 1);
        case JSONOP_LEN:
            return json_len_op(a);
        case JSONOP_KEYS:
            if (json_classify(a) != JC_DICT)
                json_type_error("keys", "value is not an object");
            return (int64_t)pa_dict_keys((PyAdamasDict*)(uintptr_t)a);
        case JSONOP_TYPE:
            return json_type_name(a);
        case JSONOP_IS_NULL:
            return json_classify(a) == JC_NULL;
        case JSONOP_AS_STR:
            if (json_classify(a) != JC_STR)
                json_type_error("as_str", "value is not a string");
            pa_rc_inc((void*)(uintptr_t)a);
            return a;
        case JSONOP_AS_INT:
            return json_as_int(a);
        case JSONOP_AS_FLOAT: {
            double d = json_as_double(a);
            int64_t out;
            memcpy(&out, &d, sizeof out);
            return out;
        }
        case JSONOP_AS_BOOL:
            return json_truthy(a);
        case JSONOP_NULL:
            return json_null_new();
        case JSONOP_BOOL:
            return json_bool_new(a != 0);
        case JSONOP_AS_DICT:
            if (json_classify(a) != JC_DICT)
                json_type_error("as_dict", "value is not an object");
            pa_rc_inc((void*)(uintptr_t)a);
            return a;
        case JSONOP_AS_LIST:
            if (json_classify(a) != JC_LIST)
                json_type_error("as_list", "value is not an array");
            pa_rc_inc((void*)(uintptr_t)a);
            return a;
        case JSONOP_PATH: {
            if (!b) json_type_error("path", "path must be a list of str");
            PyAdamasList* keys = (PyAdamasList*)(uintptr_t)b;
            int64_t cur = a;
            int owned = 0;
            for (int64_t i = 0; i < keys->len; ++i) {
                int64_t key = keys->data[i];
                if (json_classify(key) != JC_STR)
                    json_type_error("path", "path must be a list of str");
                int found = 0;
                int64_t next = json_get_value(cur, key, &found, 0, 0);
                if (!found) {
                    if (owned) pa_rc_dec_unknown(cur);
                    pa_raise_c("KeyError", "json.path(): key not found");
                }
                if (owned) pa_rc_dec_unknown(cur);
                cur = next;
                owned = 1;
            }
            if (!owned) pa_rc_inc_unknown(cur);
            return cur;
        }
        default:
            pa_raise_c("ValueError", "json: bad helper opcode");
    }
}
