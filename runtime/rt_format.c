#include "rt_internal.h"


typedef struct {
    char fill[4];     /* UTF-8 bytes of one fill code point (fill_len bytes) */
    int fill_len;
    char align;   /* < > ^ = */
    char sign;    /* +, -, space, or 0 */
    char type;
    int width;
    int prec;
    int grouping;     /* ',' or '_' */
    char group_char;
    int alternate;    /* '#' alternate form */
} PyAdamasFmt;

static void fmt_parse(PyAdamasStr* spec, PyAdamasFmt* f, int is_str) {
    f->fill[0] = ' ';
    f->fill_len = 1;
    f->align = is_str ? '<' : '>';
    f->sign = 0;
    f->type = 0;
    f->width = 0;
    f->prec = -1;
    f->grouping = 0;
    f->group_char = ',';
    f->alternate = 0;
    const char* p = spec ? spec->data : "";
    int n = spec ? (int)spec->len : 0;
    int i = 0;
    int explicit_align = 0;
    /* Decode one full UTF-8 code point for fill before checking alignment; fall back to 1 byte on invalid UTF-8. */
    int fill_len = 0;
    if (spec && i < n) {
        (void)str_cp_at(spec, i, &fill_len);
        if (fill_len < 1 || fill_len > 4) fill_len = 1;
    }
    if (fill_len > 0 && i + fill_len < n &&
        (p[i + fill_len] == '<' || p[i + fill_len] == '>' ||
         p[i + fill_len] == '^' || p[i + fill_len] == '=')) {
        memcpy(f->fill, p + i, (size_t)fill_len);
        f->fill_len = fill_len;
        f->align = p[i + fill_len];
        explicit_align = 1;
        i += fill_len + 1;
    } else if (i < n && (p[i] == '<' || p[i] == '>' || p[i] == '^' || p[i] == '=')) {
        f->align = p[i];
        explicit_align = 1;
        i++;
    }
    if (i < n && (p[i] == '+' || p[i] == '-' || p[i] == ' ')) f->sign = p[i++];
    if (i < n && p[i] == '#') {
        f->alternate = 1;
        i++;
    }
    if (i < n && p[i] == '0') {
        f->fill[0] = '0';
        f->fill_len = 1;
        if (!explicit_align) f->align = '=';
        i++;
    }
    while (i < n && p[i] >= '0' && p[i] <= '9') f->width = f->width * 10 + (p[i++] - '0');
    if (i < n && (p[i] == ',' || p[i] == '_')) {
        f->grouping = 1;
        f->group_char = p[i];
        i++;
    }
    if (i < n && p[i] == '.') {
        i++;
        f->prec = 0;
        while (i < n && p[i] >= '0' && p[i] <= '9') f->prec = f->prec * 10 + (p[i++] - '0');
    }
    if (i < n) f->type = p[i++];
    if (i != n) pa_raise_c("ValueError", "Invalid format specifier");
}

/* Insert zero padding after alternate-form prefix (0x/0o/0b). body_units counts chars, body_bytes counts UTF-8 bytes. */
static PyAdamasStr* fmt_pad_parts(const char* sign, const char* prefix,
                                  const char* body, int64_t body_bytes,
                                  int64_t body_units, const PyAdamasFmt* f) {
    const int64_t sl = sign ? 1 : 0;
    const int64_t pl = prefix ? (int64_t)strlen(prefix) : 0;
    const int64_t bl = body_bytes;
    const int64_t total_units = sl + pl + body_units;
    const int64_t fill_len = f->fill_len > 0 ? f->fill_len : 1;
    char* out;
    if ((int64_t)f->width <= total_units) {
        out = (char*)malloc((size_t)(sl + pl + bl) + 1);
        if (!out) panic_c("out of memory");
        char* q = out;
        if (sl) *q++ = *sign;
        if (pl) { memcpy(q, prefix, (size_t)pl); q += pl; }
        if (bl > 0) memcpy(q, body, (size_t)bl);
        q += bl;
        *q = '\0';
        PyAdamasStr* s = str_new(out, (int64_t)(q - out));
        free(out);
        return s;
    }
    const int64_t pad = (int64_t)f->width - total_units;
    out = (char*)malloc((size_t)(sl + pl + bl + pad * fill_len) + 1);
    if (!out) panic_c("out of memory");
    char* q = out;
    if (f->align == '>') {
        for (int64_t i = 0; i < pad; ++i) { memcpy(q, f->fill, (size_t)fill_len); q += fill_len; }
        if (sl) *q++ = *sign;
        if (pl) { memcpy(q, prefix, (size_t)pl); q += pl; }
        if (bl > 0) memcpy(q, body, (size_t)bl);
        q += bl;
    } else if (f->align == '^') {
        const int64_t left = pad / 2;
        const int64_t right = pad - left;
        for (int64_t i = 0; i < left; ++i) { memcpy(q, f->fill, (size_t)fill_len); q += fill_len; }
        if (sl) *q++ = *sign;
        if (pl) { memcpy(q, prefix, (size_t)pl); q += pl; }
        if (bl > 0) memcpy(q, body, (size_t)bl);
        q += bl;
        for (int64_t i = 0; i < right; ++i) { memcpy(q, f->fill, (size_t)fill_len); q += fill_len; }
    } else if (f->align == '=') {
        if (sl) *q++ = *sign;
        if (pl) { memcpy(q, prefix, (size_t)pl); q += pl; }
        for (int64_t i = 0; i < pad; ++i) { memcpy(q, f->fill, (size_t)fill_len); q += fill_len; }
        if (bl > 0) memcpy(q, body, (size_t)bl);
        q += bl;
    } else {
        if (sl) *q++ = *sign;
        if (pl) { memcpy(q, prefix, (size_t)pl); q += pl; }
        if (bl > 0) memcpy(q, body, (size_t)bl);
        q += bl;
        for (int64_t i = 0; i < pad; ++i) { memcpy(q, f->fill, (size_t)fill_len); q += fill_len; }
    }
    *q = '\0';
    PyAdamasStr* s = str_new(out, (int64_t)(q - out));
    free(out);
    return s;
}

static PyAdamasStr* fmt_pad(const char* sign, const char* body, const PyAdamasFmt* f) {
    const int64_t n = (int64_t)strlen(body);
    return fmt_pad_parts(sign, NULL, body, n, n, f);
}

static void fmt_uint(uint64_t v, unsigned base, int upper, char* out) {
    static const char* lower = "0123456789abcdef";
    static const char* upper_digits = "0123456789ABCDEF";
    const char* digits = upper ? upper_digits : lower;
    char tmp[70];
    int n = 0;
    if (v == 0) tmp[n++] = '0';
    while (v > 0) {
        tmp[n++] = digits[v % base];
        v /= base;
    }
    for (int i = 0; i < n; ++i) out[i] = tmp[n - 1 - i];
    out[n] = '\0';
}

/* Insert separators every group_size digits (3 for dec, 4 for hex/bin). */
static void fmt_group_n(char* body, size_t cap, char sep, int group_size) {
    char tmp[256];
    int n = (int)strlen(body);
    int j = 0;
    for (int i = 0; i < n; ++i) {
        int left = n - i;
        if (j + 2 >= (int)sizeof tmp) break;
        tmp[j++] = body[i];
        if (left > 1 && group_size > 0 && (left - 1) % group_size == 0)
            tmp[j++] = sep;
    }
    tmp[j] = '\0';
    if ((size_t)j < cap) memcpy(body, tmp, (size_t)j + 1);
}

/* Group only the integer part of floats; skip scientific notation and inf/nan. */
static void fmt_group_float(char* body, size_t cap, char sep) {
    const char* e = strpbrk(body, "eE");
    size_t end = e ? (size_t)(e - body) : strlen(body);
    if (end == 0 || body[0] < '0' || body[0] > '9') return;
    size_t dot = end;
    for (size_t i = 0; i < end; ++i)
        if (body[i] == '.') {
            dot = i;
            break;
        }
    if (dot <= 3) return;
    char tmp[256];
    size_t j = 0;
    for (size_t i = 0; i < dot; ++i) {
        if (i > 0 && (dot - i) % 3 == 0) {
            if (j + 1 >= sizeof tmp) return;
            tmp[j++] = sep;
        }
        if (j + 1 >= sizeof tmp) return;
        tmp[j++] = body[i];
    }
    for (size_t i = dot; i < strlen(body); ++i) {
        if (j + 1 >= sizeof tmp) return;
        tmp[j++] = body[i];
    }
    tmp[j] = '\0';
    if (j < cap) memcpy(body, tmp, j + 1);
}

// Shared formatting tail for unsigned magnitude and sign bit.
static PyAdamasStr* fmt_int_mag(uint64_t mag, char sign, PyAdamasFmt* fp) {
    PyAdamasFmt f = *fp;
    unsigned base = 10;
    int upper = 0;
    if (f.type == 'b') base = 2;
    else if (f.type == 'o') base = 8;
    else if (f.type == 'x') base = 16;
    else if (f.type == 'X') {
        base = 16;
        upper = 1;
    }
    char body[96];
    fmt_uint(mag, base, upper, body);
    if (f.grouping) {
        if (base == 10)
            fmt_group_n(body, sizeof body, f.group_char, 3);
        else if (f.group_char == '_')
            fmt_group_n(body, sizeof body, '_', 4);
        else
            pa_raise_c("ValueError",
                       "Cannot specify ',' with 'x', 'X', 'o' or 'b'.");
    }
    /* '#' alternate form prefixes for bin/oct/hex. */
    const char* prefix = NULL;
    if (f.alternate) {
        if (f.type == 'b') prefix = "0b";
        else if (f.type == 'o') prefix = "0o";
        else if (f.type == 'x') prefix = "0x";
        else if (f.type == 'X') prefix = "0X";
    }
    return fmt_pad_parts(sign ? &sign : NULL, prefix, body,
                         (int64_t)strlen(body), (int64_t)strlen(body), &f);
}

/* Fast path for empty or "d" spec: reuse decimal str(int). */
static int fmt_spec_plain_d(PyAdamasStr* spec) {
    if (!spec) return 1;
    if (spec->len == 0) return 1;
    return spec->len == 1 && spec->data[0] == 'd';
}

PyAdamasStr* pa_fmt_i64(int64_t v, PyAdamasStr* spec) {
    if (fmt_spec_plain_d(spec)) return pa_str_from_i64(v);
    PyAdamasFmt f;
    fmt_parse(spec, &f, 0);
    /* Integer with float presentation type converts to double first (CPython). */
    if (f.type == 'f' || f.type == 'F' || f.type == 'e' || f.type == 'E' ||
        f.type == 'g' || f.type == 'G' || f.type == '%')
        return pa_fmt_f64((double)v, spec);
    if (f.type && f.type != 'd' && f.type != 'b' && f.type != 'o' && f.type != 'x' &&
        f.type != 'X' && f.type != 'n')
        pa_raise_c("ValueError", "Invalid format specifier for int");
    if (f.prec >= 0)
        pa_raise_c("ValueError", "Precision not allowed in integer format specifier");
    char sign = 0;
    uint64_t mag;
    if (v < 0) {
        sign = '-';
        mag = (uint64_t)(-(v + 1)) + 1;
    } else {
        mag = (uint64_t)v;
        if (f.sign == '+') sign = '+';
        else if (f.sign == ' ') sign = ' ';
    }
    return fmt_int_mag(mag, sign, &f);
}

// Unsigned 64-bit formatting for fixed-width u64 (>= 2^63).
PyAdamasStr* pa_fmt_u64(uint64_t v, PyAdamasStr* spec) {
    if (fmt_spec_plain_d(spec)) return pa_str_from_u64(v);
    PyAdamasFmt f;
    fmt_parse(spec, &f, 0);
    /* Convert integer (including u64) to double for float presentation types. */
    if (f.type == 'f' || f.type == 'F' || f.type == 'e' || f.type == 'E' ||
        f.type == 'g' || f.type == 'G' || f.type == '%')
        return pa_fmt_f64((double)v, spec);
    if (f.type && f.type != 'd' && f.type != 'b' && f.type != 'o' && f.type != 'x' &&
        f.type != 'X' && f.type != 'n')
        pa_raise_c("ValueError", "Invalid format specifier for int");
    if (f.prec >= 0)
        pa_raise_c("ValueError", "Precision not allowed in integer format specifier");
    char sign = 0;
    if (f.sign == '+') sign = '+';
    else if (f.sign == ' ') sign = ' ';
    return fmt_int_mag(v, sign, &f);
}

/* Arbitrary-precision integer format(): same spec grammar as pa_fmt_i64, heap-allocated grouping buffer. */
static char* big_group_alloc(const char* body, char sep, int group_size) {
    size_t n = strlen(body);
    size_t cap = n + (group_size > 0 ? n / (size_t)group_size : 0) + 2;
    char* out = (char*)malloc(cap);
    if (!out) panic_c("out of memory");
    size_t j = 0;
    for (size_t i = 0; i < n; ++i) {
        size_t left = n - i;
        out[j++] = body[i];
        if (left > 1 && group_size > 0 && (left - 1) % (size_t)group_size == 0)
            out[j++] = sep;
    }
    out[j] = '\0';
    return out;
}

PyAdamasStr* pa_big_fmt(PyAdamasBig* v, PyAdamasStr* spec) {
    PyAdamasFmt f;
    fmt_parse(spec, &f, 0);
    if (f.type && f.type != 'd' && f.type != 'b' && f.type != 'o' && f.type != 'x' &&
        f.type != 'X' && f.type != 'n')
        pa_raise_c("ValueError", "Invalid format specifier for int");
    if (f.prec >= 0)
        pa_raise_c("ValueError", "Precision not allowed in integer format specifier");
    bool radix = f.type == 'b' || f.type == 'o' || f.type == 'x' || f.type == 'X';
    if (f.grouping && (f.type == 'n' || (radix && f.group_char == ',')))
        pa_raise_c("ValueError", "Invalid grouping for integer format specifier");
    char sign = 0;
    if (v->nd < 0) sign = '-';
    else if (f.sign == '+') sign = '+';
    else if (f.sign == ' ') sign = ' ';
    int base = f.type == 'b' ? 2 : f.type == 'o' ? 8
             : (f.type == 'x' || f.type == 'X') ? 16 : 10;
    PyAdamasBig* mag = pa_big_abs(v);
    pa_gc_pin(mag);
    PyAdamasStr* ds = base == 10 ? pa_big_str(mag) : pa_big_to_base(mag, base);
    pa_gc_unpin(mag);
    pa_rc_dec(mag);
    /* Strip 0x/0o/0b prefix; alternate-form prefix is handled separately. */
    const char* d = ds->data;
    int64_t dn = ds->len;
    if (base != 10 && dn >= 2 && d[0] == '0') { d += 2; dn -= 2; }
    char* body0 = (char*)malloc((size_t)dn + 1);
    if (!body0) panic_c("out of memory");
    PA_FREE_SCOPE(body0);
    memcpy(body0, d, (size_t)dn);
    body0[dn] = '\0';
    pa_rc_dec(ds);
    if (f.type == 'X')
        for (char* p = body0; *p; ++p)
            if (*p >= 'a' && *p <= 'f') *p = (char)(*p - 'a' + 'A');
    // Validate before allocation: pa_raise_c uses longjmp, not C cleanup.
    char* grp = f.grouping ? big_group_alloc(body0, f.group_char, base == 10 ? 3 : 4) : NULL;
    PA_FREE_SCOPE(grp);
    const char* body = grp ? grp : body0;
    const char* prefix = NULL;
    if (f.alternate) {
        if (f.type == 'b') prefix = "0b";
        else if (f.type == 'o') prefix = "0o";
        else if (f.type == 'x') prefix = "0x";
        else if (f.type == 'X') prefix = "0X";
    }
    return fmt_pad_parts(sign ? &sign : NULL, prefix, body,
                         (int64_t)strlen(body), (int64_t)strlen(body), &f);
}

PyAdamasStr* pa_fmt_bool(int64_t v, PyAdamasStr* spec) {
    PyAdamasFmt f;
    fmt_parse(spec, &f, 0);
    if (f.type && f.type != 's' && f.type != 'd' && f.type != 'b' && f.type != 'o' &&
        f.type != 'x' && f.type != 'X' && f.type != 'n' && f.type != 'f' &&
        f.type != 'F' && f.type != 'e' && f.type != 'E' && f.type != 'g' &&
        f.type != 'G' && f.type != '%')
        pa_raise_c("ValueError", "Invalid format specifier for bool");
    if (f.type && f.type != 's')
        return pa_fmt_i64(v ? 1 : 0, spec);
    PyAdamasFmt sf = f;
    sf.align = f.align == '>' ? '<' : f.align;
    return fmt_pad(NULL, v ? "True" : "False", &sf);
}

PyAdamasStr* pa_fmt_f64(double v, PyAdamasStr* spec) {
    PyAdamasFmt f;
    fmt_parse(spec, &f, 0);
    char type = f.type;
    if (type && type != 'f' && type != 'F' && type != 'e' && type != 'E' && type != 'g' &&
        type != 'G' && type != '%')
        pa_raise_c("ValueError", "Invalid format specifier for float");
    char sign = 0;
    double mag = v;
    /* Inspect signbit rather than mag < 0 so -0.0 retains its minus sign; ignore sign on NaN. */
    if (isnan(v)) {
        mag = fabs(v);
        if (f.sign == '+') sign = '+';
        else if (f.sign == ' ') sign = ' ';
    } else if (signbit(v)) {
        sign = '-';
        mag = -v;
    } else if (f.sign == '+') {
        sign = '+';
    } else if (f.sign == ' ') {
        sign = ' ';
    }
    if (type == '%') mag *= 100.0;
    char body[256];
    int prec = f.prec;
    /* '#' forces a decimal point for f/e/g and keeps trailing zeros for g. */
    int iprec = prec < 0 ? 6 : prec;
    if (type == 'f' || type == 'F' || type == '%') {
        char cfmt[16];
        snprintf(cfmt, sizeof cfmt, "%%%s.*%c", f.alternate ? "#" : "",
                 type == 'F' ? 'F' : 'f');
        snprintf(body, sizeof body, cfmt, iprec, mag);
    } else if (type) {
        char cfmt[16];
        snprintf(cfmt, sizeof cfmt, "%%%s.*%c", f.alternate ? "#" : "", type);
        snprintf(body, sizeof body, cfmt, iprec, mag);
    } else if (prec >= 0) {
        char cfmt[16];
        snprintf(cfmt, sizeof cfmt, "%%%s.*g", f.alternate ? "#" : "");
        snprintf(body, sizeof body, cfmt, prec, mag);
    } else {
        format_double(body, sizeof body, mag);
        if (f.alternate && !strchr(body, '.')) {
            /* '#' also guarantees a decimal point in repr form. */
            const char* e = strpbrk(body, "eE");
            size_t at = e ? (size_t)(e - body) : strlen(body);
            if (at + 1 < sizeof body) {
                memmove(body + at + 1, body + at, strlen(body + at) + 1);
                body[at] = '.';
            }
        }
    }
    if (f.grouping) fmt_group_float(body, sizeof body, f.group_char);
    if (type == '%') {
        size_t n = strlen(body);
        if (n + 2 < sizeof body) {
            body[n] = '%';
            body[n + 1] = '\0';
        }
    }
    return fmt_pad(sign ? &sign : NULL, body, &f);
}

PyAdamasStr* pa_fmt_str(PyAdamasStr* v, PyAdamasStr* spec) {
    PyAdamasFmt f;
    fmt_parse(spec, &f, 1);
    if (f.type && f.type != 's')
        pa_raise_c("ValueError", "Invalid format specifier for str");
    /* Width and precision count code points (pub) for str and bytes for bytes. */
    int64_t units = v ? v->pub : 0;
    if (v && units < 0) units = str_count_cp(v->data, v->len);
    int64_t n = v ? v->len : 0;
    if (f.prec >= 0 && units > f.prec) {
        units = f.prec;
        n = str_cp_to_byte(v, units);
    }
    char* body = (char*)malloc((size_t)n + 1);
    if (!body) panic_c("out of memory");
    if (n > 0) memcpy(body, v->data, (size_t)n);
    body[n] = '\0';
    PyAdamasStr* out = fmt_pad_parts(NULL, NULL, body, n, units, &f);
    free(body);
    return out;
}

PyAdamasStr* pa_fmt_complex(PyAdamasComplex* v, PyAdamasStr* spec) {
    PyAdamasFmt f;
    fmt_parse(spec, &f, 1);
    PyAdamasStr* cs = pa_complex_str(v);
    /* Pin cs across fmt_pad allocation. */
    pa_gc_pin(cs);
    char* body = (char*)malloc((size_t)cs->len + 1);
    if (!body) panic_c("out of memory");
    memcpy(body, cs->data, (size_t)cs->len + 1);
    PyAdamasStr* out = fmt_pad(NULL, body, &f);
    free(body);
    pa_gc_unpin(cs);
    pa_rc_dec(cs);
    return out;
}

PyAdamasStr* pa_repr_str(PyAdamasStr* v) {
    int quote = '\'';
    int has_single = 0, has_double = 0;
    const unsigned char* data = (const unsigned char*)v->data;
    /* Two bytes per input byte cover quoted characters and UTF-8 line
       separators. A single-byte control may expand to four. */
    size_t capacity = (size_t)v->len * 2 + 3;
    for (int64_t i = 0; i < v->len; ++i) {
        if (data[i] < 0x20 || data[i] == 0x7f) capacity += 2;
        if (v->data[i] == '\'') has_single = 1;
        else if (v->data[i] == '"') has_double = 1;
    }
    if (has_single && !has_double) quote = '"';
    char* out = (char*)malloc(capacity);
    if (!out) panic_c("out of memory");
    int64_t j = 0;
    out[j++] = (char)quote;
    for (int64_t i = 0; i < v->len; ++i) {
        unsigned char c = data[i];
        if (c == '\\' || c == (char)quote) {
            out[j++] = '\\';
            out[j++] = c;
        } else if (c == '\n') {
            out[j++] = '\\';
            out[j++] = 'n';
        } else if (c == '\t') {
            out[j++] = '\\';
            out[j++] = 't';
        } else if (c == '\r') {
            out[j++] = '\\';
            out[j++] = 'r';
        } else if (c < 0x20 || c == 0x7f ||
                   (c == 0xc2 && i + 1 < v->len && data[i + 1] >= 0x80 && data[i + 1] <= 0x9f)) {
            /* C0, DEL and C1 (including NEL) use two lowercase hex digits. */
            static const char hex[] = "0123456789abcdef";
            if (c == 0xc2) c = data[++i];
            out[j++] = '\\';
            out[j++] = 'x';
            out[j++] = hex[c >> 4];
            out[j++] = hex[c & 15];
        } else if (c == 0xe2 && i + 2 < v->len && data[i + 1] == 0x80 &&
                   (data[i + 2] == 0xa8 || data[i + 2] == 0xa9)) {
            memcpy(out + j, data[i + 2] == 0xa8 ? "\\u2028" : "\\u2029", 6);
            j += 6;
            i += 2;
        } else {
            out[j++] = (char)c;
        }
    }
    out[j++] = (char)quote;
    PyAdamasStr* s = str_new(out, j);
    free(out);
    return s;
}


typedef struct {
    char* p;
    int64_t len;
    int64_t cap;
} PBuf;

static void pb_append(PBuf* b, const char* s, int64_t n) {
    if (b->len + n + 1 > b->cap) {
        int64_t ncap = b->cap ? b->cap * 2 : 64;
        while (ncap < b->len + n + 1) ncap *= 2;
        char* np = (char*)realloc(b->p, (size_t)ncap);
        if (!np) panic_c("out of memory");
        b->p = np;
        b->cap = ncap;
    }
    if (n > 0) memcpy(b->p + b->len, s, (size_t)n);
    b->len += n;
    b->p[b->len] = '\0';
}

// CPython % integer precision sets minimum digits and keeps the 0 flag active
// (unlike C printf, where precision disables zero padding); sign and precision
// zeros count outside width. Used only for % formatting.
static PyAdamasStr* pct_fmt_int(char conv, uint64_t mag, char sign, int left, int zero,
                                int width, int prec) {
    char digits[80];
    unsigned base = (conv == 'x' || conv == 'X') ? 16 : (conv == 'o' ? 8 : 10);
    fmt_uint(mag, base, conv == 'X', digits);
    int dlen = (int)strlen(digits);
    int ndig = prec > dlen ? prec : dlen;
    int total = ndig + (sign ? 1 : 0);
    int pad = width > total ? width - total : 0;
    char* buf = (char*)malloc((size_t)(total + pad) + 1);
    if (!buf) panic_c("out of memory");
    int k = 0;
    if (left) {
        if (sign) buf[k++] = sign;
        for (int i = ndig - dlen; i > 0; --i) buf[k++] = '0';
        memcpy(buf + k, digits, (size_t)dlen);
        k += dlen;
        for (int i = 0; i < pad; ++i) buf[k++] = ' ';
    } else if (zero) {
        if (sign) buf[k++] = sign;
        for (int i = 0; i < pad; ++i) buf[k++] = '0';
        for (int i = ndig - dlen; i > 0; --i) buf[k++] = '0';
        memcpy(buf + k, digits, (size_t)dlen);
        k += dlen;
    } else {
        for (int i = 0; i < pad; ++i) buf[k++] = ' ';
        if (sign) buf[k++] = sign;
        for (int i = ndig - dlen; i > 0; --i) buf[k++] = '0';
        memcpy(buf + k, digits, (size_t)dlen);
        k += dlen;
    }
    PyAdamasStr* out = str_new(buf, k);
    free(buf);
    return out;
}

static PyAdamasStr* fmt_with(const char* spec, int n, int64_t raw, double d, PyAdamasStr* s, char kind) {
    PyAdamasStr sp = {.pub = n, .len = n, .data = spec};
    switch (kind) {
        case 'i': return pa_fmt_i64(raw, &sp);
        // 'u': fixed-width unsigned 64-bit integer.
        case 'u': return pa_fmt_u64((uint64_t)raw, &sp);
        case 'f': return pa_fmt_f64(d, &sp);
        case 's': return pa_fmt_str(s, &sp);
        default: return NULL;
    }
}

/* desc: i=int/bool, f=float, s=str/bytes; s/r accept any supported type. */
/* Delegate BigInt % formatting to pa_big_fmt for shared width/sign/precision rules. */
static PyAdamasStr* pct_big_int(int64_t raw, const char* spec, int si, char conv) {
    char buf[80];
    int n = si < 76 ? si : 76;
    for (int i = 0; i < n; ++i) buf[i] = spec[i];
    buf[n] = conv;
    PyAdamasStr* sp = str_new(buf, (int64_t)n + 1);
    PyAdamasStr* r = pa_big_fmt((PyAdamasBig*)(uintptr_t)raw, sp);
    pa_rc_dec(sp);
    return r;
}

/* Insert %#x/%#X/%#o prefix within total width (zero padding follows the prefix). */
static PyAdamasStr* pct_alt_join(const char* pre, int64_t plen, PyAdamasStr* piece, int width,
                                 int zero, int left) {
    int64_t i = 0;
    char sign = 0;
    if (i < piece->len &&
        (piece->data[i] == '-' || piece->data[i] == '+' || piece->data[i] == ' '))
        sign = piece->data[i++];
    while (i < piece->len && piece->data[i] == ' ') ++i;
    int64_t dstart = i;
    while (zero && dstart < piece->len - 1 && piece->data[dstart] == '0') ++dstart;
    /* Strip trailing spaces from left-aligned piece before repadding with prefix. */
    int64_t dend = piece->len;
    while (!zero && dend > dstart && piece->data[dend - 1] == ' ') --dend;
    int64_t dlen = dend - dstart;
    if (dlen < 0) dlen = 0;
    int64_t total = (sign ? 1 : 0) + plen + dlen;
    int64_t pad = width > total ? width - total : 0;
    int64_t outlen = total + pad;
    char* buf = (char*)malloc((size_t)outlen);
    if (!buf) panic_c("out of memory");
    int64_t o = 0;
    if (zero) {
        if (sign) buf[o++] = sign;
        for (int64_t k = 0; k < plen; ++k) buf[o++] = pre[k];
        for (int64_t k = 0; k < pad; ++k) buf[o++] = '0';
        memcpy(buf + o, piece->data + dstart, (size_t)dlen);
        o += dlen;
    } else if (left) {
        if (sign) buf[o++] = sign;
        for (int64_t k = 0; k < plen; ++k) buf[o++] = pre[k];
        memcpy(buf + o, piece->data + dstart, (size_t)dlen);
        o += dlen;
        for (int64_t k = 0; k < pad; ++k) buf[o++] = ' ';
    } else {
        for (int64_t k = 0; k < pad; ++k) buf[o++] = ' ';
        if (sign) buf[o++] = sign;
        for (int64_t k = 0; k < plen; ++k) buf[o++] = pre[k];
        memcpy(buf + o, piece->data + dstart, (size_t)dlen);
        o += dlen;
    }
    PyAdamasStr* out = str_new(buf, outlen);
    free(buf);
    return out;
}

PyAdamasStr* pa_percent_format(PyAdamasStr* pat, PyAdamasList* args, PyAdamasStr* desc, int64_t is_bytes) {
    (void)is_bytes;
    if (!pat) return str_new("", 0);
    if (!args) args = pa_list_new(0, 0);
    PBuf out = {0};
    const char* p = pat->data;
    int64_t n = pat->len;
    int64_t ai = 0;
    for (int64_t i = 0; i < n; ++i) {
        if (p[i] != '%') {
            pb_append(&out, &p[i], 1);
            continue;
        }
        ++i;
        if (i >= n) pa_raise_c("ValueError", "incomplete format");
        if (p[i] == '%') {
            pb_append(&out, "%", 1);
            continue;
        }
        int left = 0, zero = 0, plus = 0, space = 0, alt = 0;
        for (; i < n; ++i) {
            char c = p[i];
            if (c == '-') left = 1;
            else if (c == '0') zero = 1;
            else if (c == '+') plus = 1;
            else if (c == ' ') space = 1;
            else if (c == '#') alt = 1;
            else break;
        }
        int width = 0;
        while (i < n && p[i] >= '0' && p[i] <= '9') {
            width = width * 10 + (p[i] - '0');
            ++i;
        }
        int prec = -1;
        if (i < n && p[i] == '.') {
            ++i;
            prec = 0;
            while (i < n && p[i] >= '0' && p[i] <= '9') {
                prec = prec * 10 + (p[i] - '0');
                ++i;
            }
        }
        if (i >= n) pa_raise_c("ValueError", "incomplete format");
        char conv = p[i];
        if (ai >= args->len)
            pa_raise_c("TypeError", "not enough arguments for format string");
        char dt = (desc && ai < desc->len) ? desc->data[ai] : 'x';
        int64_t raw = args->data[ai++];
        double dv = 0.0;
        if (dt == 'i' || dt == 'b') dv = (double)raw;
        else if (dt == 'f') memcpy(&dv, &raw, sizeof dv);

        char spec[64];
        int si = 0;
        if (left) spec[si++] = '<';
        /* Default %s/%r alignment is right (format() defaults to left). */
        else if ((conv == 's' || conv == 'r') && width > 0) spec[si++] = '>';
        if (plus) spec[si++] = '+';
        else if (space) spec[si++] = ' ';
        int numeric = conv != 's' && conv != 'r' && conv != 'c';
        if (zero && numeric) spec[si++] = '0';
        if (width > 0) {
            int m = snprintf(spec + si, sizeof spec - (size_t)si, "%d", width);
            if (m > 0) si += m;
        }
        if (prec >= 0 && (conv == 's' || conv == 'r' || conv == 'f' || conv == 'F' ||
                          conv == 'e' || conv == 'E' || conv == 'g' || conv == 'G')) {
            int m = snprintf(spec + si, sizeof spec - (size_t)si, ".%d", prec);
            if (m > 0) si += m;
        }

        PyAdamasStr* piece = NULL;
        PyAdamasStr* tmp = NULL;
        int tmp_owned = 0;
        switch (conv) {
            case 'd':
            case 'i':
            case 'u':
            case 'n':
                if (dt == 'B') {
                    piece = pct_big_int(raw, spec, si, 'd');
                    break;
                }
                if (prec >= 0) {
                    uint64_t mag;
                    char sign = 0;
                    if (dt == 'u') {
                        mag = (uint64_t)raw;
                    } else if (dt == 'i' || dt == 'b' || dt == 'f') {
                        int64_t iv = dt == 'f' ? (int64_t)dv : raw;
                        if (iv < 0) {
                            sign = '-';
                            mag = (uint64_t)(-(iv + 1)) + 1;
                        } else {
                            mag = (uint64_t)iv;
                            if (plus) sign = '+';
                            else if (space) sign = ' ';
                        }
                    } else {
                        pa_raise_c("TypeError", "%%d format: a number is required");
                    }
                    piece = pct_fmt_int('d', mag, sign, left, zero, width, prec);
                    break;
                }
                spec[si] = 'd';
                if (dt == 'u')
                    piece = fmt_with(spec, si + 1, raw, 0.0, NULL, 'u');
                else if (dt == 'i' || dt == 'b')
                    piece = fmt_with(spec, si + 1, raw, 0.0, NULL, 'i');
                else if (dt == 'f')
                    piece = fmt_with(spec, si + 1, (int64_t)dv, 0.0, NULL, 'i');
                else
                    pa_raise_c("TypeError", "%%d format: a number is required");
                break;
            case 'x':
            case 'X':
            case 'o':
                if (dt == 'B') {
                    piece = pct_big_int(raw, spec, si, conv == 'o' ? 'o' : conv);
                    break;
                }
                if (dt != 'i' && dt != 'b' && dt != 'u')
                    pa_raise_c("TypeError", "%%x format: an integer is required");
                if (prec >= 0) {
                    uint64_t mag;
                    char sign = 0;
                    if (dt == 'u') {
                        mag = (uint64_t)raw;
                    } else if (raw < 0) {
                        sign = '-';
                        mag = (uint64_t)(-(raw + 1)) + 1;
                    } else {
                        mag = (uint64_t)raw;
                        if (plus) sign = '+';
                        else if (space) sign = ' ';
                    }
                    piece = pct_fmt_int(conv, mag, sign, left, zero, width, prec);
                    break;
                }
                spec[si] = conv;
                piece = fmt_with(spec, si + 1, raw, 0.0, NULL, dt == 'u' ? 'u' : 'i');
                break;
            case 'f':
            case 'F':
            case 'e':
            case 'E':
            case 'g':
            case 'G':
                if (dt != 'f' && dt != 'i' && dt != 'b' && dt != 'u')
                    pa_raise_c("TypeError", "%%f format: a number is required");
                spec[si] = conv;
                piece = fmt_with(spec, si + 1, 0, dv, NULL, 'f');
                break;
            case 'c': {
                spec[si] = 's';
                if (dt == 'i' || dt == 'b') {
                    if (raw < 0 || raw > 255)
                        pa_raise_c("ValueError", "%%c requires a character code in range(256)");
                    char ch = (char)raw;
                    tmp = str_new(&ch, 1);
                    tmp_owned = 1;
                } else if (dt == 's') {
                    tmp = (PyAdamasStr*)raw;
                    if (!tmp || tmp->len != 1)
                        pa_raise_c("ValueError", "%%c requires a single character");
                } else {
                    pa_raise_c("TypeError", "%%c requires an int or a single character");
                }
                /* Pin temporary single-char string across fmt_with allocation. */
                pa_gc_pin(tmp);
                piece = fmt_with(spec, si + 1, 0, 0.0, tmp, 's');
                pa_gc_unpin(tmp);
                break;
            }
            case 's':
            case 'r': {
                spec[si] = 's';
                PyAdamasStr* sv = NULL;
                if (dt == 's') {
                    sv = (PyAdamasStr*)raw;
                    if (conv == 'r') {
                        tmp = pa_repr_str(sv);
                        sv = tmp;
                        tmp_owned = 1;
                    }
                } else if (dt == 'B') {
                    /* BigInt %s/%r uses decimal representation. */
                    tmp = pa_big_str((PyAdamasBig*)(uintptr_t)raw);
                    sv = tmp;
                    tmp_owned = 1;
                } else if (dt == 'i') {
                    tmp = pa_str_from_i64(raw);
                    sv = tmp;
                    tmp_owned = 1;
                } else if (dt == 'b') {
                    tmp = pa_str_from_bool(raw);
                    sv = tmp;
                    tmp_owned = 1;
                } else if (dt == 'n') {
                    tmp = pa_str_from_none();
                    sv = tmp;
                    tmp_owned = 1;
                } else if (dt == 'f') {
                    tmp = pa_str_from_f64(dv);
                    sv = tmp;
                    tmp_owned = 1;
                } else if (dt == 'x' || dt == 'u') {
                    /* Format unknown elements by runtime type. */
                    tmp = conv == 'r' ? pa_repr_any(raw) : pa_str_any(raw);
                    sv = tmp;
                    tmp_owned = 1;
                } else {
                    pa_raise_c("TypeError", "unsupported format argument type");
                }
                /* Pin temporary formatted string across fmt_with allocation. */
                pa_gc_pin(tmp);
                piece = fmt_with(spec, si + 1, 0, 0.0, sv, 's');
                pa_gc_unpin(tmp);
                break;
            }
            default:
                pa_raise_c("ValueError", "unsupported format character");
        }
        if (!piece) pa_raise_c("ValueError", "format failed");
        if (alt && (conv == 'x' || conv == 'X' || conv == 'o')) {
            const char* pre = conv == 'x' ? "0x" : (conv == 'X' ? "0X" : "0o");
            PyAdamasStr* joined = pct_alt_join(pre, 2, piece, width, zero, left);
            pa_rc_dec(piece);
            piece = joined;
        }
        pb_append(&out, piece->data, piece->len);
        pa_rc_dec(piece);
        if (tmp_owned && tmp && tmp != piece) pa_rc_dec(tmp);
    }
    if (ai < args->len)
        pa_raise_c("TypeError", "not all arguments converted during string formatting");
    PyAdamasStr* res = str_new(out.p ? out.p : "", out.len);
    free(out.p);
    return res;
}

/* Python truthiness for unknown values: 0, 0.0, empty str/containers, and None are false. */
int64_t pa_truth_unknown(int64_t v) {
    if (!v) return 0;
    if (pa_any_is_none(v)) return 0;
    /* Immediate None/False/True. */
    if (pa_nanbox_is_imm(v)) return pa_nanbox_imm_payload(v) == 2 ? 1 : 0;
    if (!pa_unknown_is_heap(v)) return 1; /* nonzero scalar */
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_STR: return ((PyAdamasStr*)(uintptr_t)v)->len > 0 ? 1 : 0;
        case PYADAMAS_RC_LIST: return ((PyAdamasList*)(uintptr_t)v)->len > 0 ? 1 : 0;
        case PYADAMAS_RC_DICT: return ((PyAdamasDict*)(uintptr_t)v)->len > 0 ? 1 : 0;
        case PYADAMAS_RC_BIGINT: return pa_big_truth((PyAdamasBig*)(uintptr_t)v);
        case PYADAMAS_RC_CPYFLOAT: {
            double d;
            memcpy(&d, (void*)(uintptr_t)v, sizeof d);
            return d != 0.0 ? 1 : 0;
        }
        /* Dynamic JSON null/bool boxes. */
        case PYADAMAS_RC_JSONNULL: return 0;
        case PYADAMAS_RC_JSONBOOL: return *(int64_t*)(uintptr_t)v != 0;
        case PYADAMAS_RC_ANYINT: return *(int64_t*)(uintptr_t)v != 0;
        /* Instances follow __bool__/__len__. */
        case PYADAMAS_RC_INSTANCE: return pa_instance_truth((void*)(uintptr_t)v);
        default: return 1;
    }
}

/* Container element repr formatting for unknown values (quotes strings). */
void pa_print_any_repr(int64_t v) {
    if (pa_nanbox_on) {
        v = pa_nanbox_print_prep(v);
        if (!v) return;
    }
    if (pa_unknown_is_heap(v)) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_STR) {
            PyAdamasStr* r = pa_repr_str((PyAdamasStr*)(uintptr_t)v);
            pa_print_str(r);
            pa_rc_dec(r);
            return;
        }
        if (h->kind == PYADAMAS_RC_BIGINT) {
            pa_print_any(v);
            return;
        }
        if (h->kind == PYADAMAS_RC_CPYFLOAT || h->kind == PYADAMAS_RC_LIST ||
            h->kind == PYADAMAS_RC_DICT) {
            pa_print_cpy_value(v);
            return;
        }
        if (h->kind == PYADAMAS_RC_ANYINT) {
            pa_print_i64(*(int64_t*)(uintptr_t)v);
            return;
        }
        if (h->kind == PYADAMAS_RC_JSONNULL) {
            fputs("None", stdout);
            return;
        }
        if (h->kind == PYADAMAS_RC_JSONBOOL) {
            fputs(*(int64_t*)(uintptr_t)v ? "True" : "False", stdout);
            return;
        }
        /* Instance repr inside containers (__repr__ -> <Name object>). */
        if (h->kind == PYADAMAS_RC_INSTANCE) {
            PyAdamasStr* s = pa_instance_str((void*)(uintptr_t)v, 1);
            if (!s) s = pa_instance_default_str((void*)(uintptr_t)v);
            pa_print_str(s);
            pa_rc_dec(s);
            return;
        }
    }
    pa_print_i64(v);
}
