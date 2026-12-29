// Typed and dynamic JSON readers share one cursor, lexer and diagnostics.
#include "rt_json_codec.h"
#include "rt_json_value.h"

/* 't' (tuple) is a heap object; omitting it causes elem_kind=2 under
   exact-RC builds, leaking tuples because pa_rc_dec_unknown needs rc_index. */
static int desc_heap(const char* d, size_t n) {
    (void)n;
    return *d == 's' || *d == 't' || *d == '(';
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
            int kind = desc_heap(cd, cn) ? 1 : (cd[0] == 'f' ? 4 : 0);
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

int64_t pa_json_loads(PyAdamasStr* text, PyAdamasStr* desc) {
    JP s = {text->data, text->data + text->len, text->data};
    int64_t v = jp_value(&s, desc->data, (size_t)desc->len);
    jp_ws(&s);
    if (s.p != s.end) jp_fail_at(&s, s.p, "Extra data");
    return v;
}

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
    json_check_depth(depth);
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

int64_t pa_json_load(PyAdamasFile* f) {
    PyAdamasStr* text = pa_file_read(f, -1);
    int64_t v = pa_json_parse(text);
    pa_rc_dec(text);
    return v;
}
