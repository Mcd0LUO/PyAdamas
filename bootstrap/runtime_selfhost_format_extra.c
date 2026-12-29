/* Remaining format/truthiness/repr wrappers closing runtime/rt_format.c (11/11). */
#include "rt_internal.h"
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_fmt_group_float_write(const uint8_t* src, int64_t n, int64_t sep,
                                               uint8_t* out, int64_t cap);
extern int64_t kernel_rt_fmt_big_group_write(const uint8_t* src, int64_t n, int64_t sep,
                                             int64_t gsz, uint8_t* out, int64_t cap);
extern int64_t kernel_rt_fmt_pct_uint_write(uint64_t v, int64_t base, int64_t upper,
                                            uint8_t* out, int64_t cap);
extern int64_t kernel_rt_fmt_truth_kind(int64_t kind, int64_t length, int64_t val);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

typedef struct {
    char fill[4];
    int fill_len;
    char align;
    char sign;
    char type;
    int width;
    int prec;
    int grouping;
    char group_char;
    int alternate;
} PilotFmt;

static void pf_parse(PyAdamasStr* spec, PilotFmt* f, int is_str) {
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
    int i = 0, explicit_align = 0, fill_len = 0;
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
    if (i < n && p[i] == '#') { f->alternate = 1; i++; }
    if (i < n && p[i] == '0') {
        f->fill[0] = '0';
        f->fill_len = 1;
        if (!explicit_align) f->align = '=';
        i++;
    }
    while (i < n && p[i] >= '0' && p[i] <= '9') f->width = f->width * 10 + (p[i++] - '0');
    if (i < n && (p[i] == ',' || p[i] == '_')) {
        f->grouping = 1;
        f->group_char = p[i++];
    }
    if (i < n && p[i] == '.') {
        i++;
        f->prec = 0;
        while (i < n && p[i] >= '0' && p[i] <= '9') f->prec = f->prec * 10 + (p[i++] - '0');
    }
    if (i < n) f->type = p[i++];
    if (i != n) pa_raise_c("ValueError", "Invalid format specifier");
}

static PyAdamasStr* pf_pad_parts(const char* sign, const char* prefix,
                                 const char* body, int64_t body_bytes,
                                 int64_t body_units, const PilotFmt* f) {
    int64_t sl = sign ? 1 : 0;
    int64_t pl = prefix ? (int64_t)strlen(prefix) : 0;
    int64_t bl = body_bytes;
    int64_t total_units = sl + pl + body_units;
    int64_t fill_len = f->fill_len > 0 ? f->fill_len : 1;
    int64_t pad = (int64_t)f->width > total_units ? (int64_t)f->width - total_units : 0;
    char* out = (char*)malloc((size_t)(sl + pl + bl + pad * fill_len) + 1);
    if (!out) panic_c("out of memory");
    char* q = out;
    if (pad == 0 || f->align == '<') {
        if (sl) *q++ = *sign;
        if (pl) { memcpy(q, prefix, (size_t)pl); q += pl; }
        if (bl > 0) memcpy(q, body, (size_t)bl);
        q += bl;
        for (int64_t i = 0; i < pad; ++i) { memcpy(q, f->fill, (size_t)fill_len); q += fill_len; }
    } else if (f->align == '>') {
        for (int64_t i = 0; i < pad; ++i) { memcpy(q, f->fill, (size_t)fill_len); q += fill_len; }
        if (sl) *q++ = *sign;
        if (pl) { memcpy(q, prefix, (size_t)pl); q += pl; }
        if (bl > 0) memcpy(q, body, (size_t)bl);
        q += bl;
    } else if (f->align == '^') {
        int64_t left = pad / 2, right = pad - left;
        for (int64_t i = 0; i < left; ++i) { memcpy(q, f->fill, (size_t)fill_len); q += fill_len; }
        if (sl) *q++ = *sign;
        if (pl) { memcpy(q, prefix, (size_t)pl); q += pl; }
        if (bl > 0) memcpy(q, body, (size_t)bl);
        q += bl;
        for (int64_t i = 0; i < right; ++i) { memcpy(q, f->fill, (size_t)fill_len); q += fill_len; }
    } else {
        if (sl) *q++ = *sign;
        if (pl) { memcpy(q, prefix, (size_t)pl); q += pl; }
        for (int64_t i = 0; i < pad; ++i) { memcpy(q, f->fill, (size_t)fill_len); q += fill_len; }
        if (bl > 0) memcpy(q, body, (size_t)bl);
        q += bl;
    }
    *q = '\0';
    PyAdamasStr* s = str_new(out, (int64_t)(q - out));
    free(out);
    return s;
}

static PyAdamasStr* pf_pad(const char* sign, const char* body, const PilotFmt* f) {
    int64_t n = (int64_t)strlen(body);
    return pf_pad_parts(sign, NULL, body, n, n, f);
}

PyAdamasStr* pa_big_fmt(PyAdamasBig* v, PyAdamasStr* spec) {
    PilotFmt f;
    pf_parse(spec, &f, 0);
    if (f.type && f.type != 'd' && f.type != 'b' && f.type != 'o' && f.type != 'x' &&
        f.type != 'X' && f.type != 'n')
        pa_raise_c("ValueError", "Invalid format specifier for int");
    if (f.prec >= 0)
        pa_raise_c("ValueError", "Precision not allowed in integer format specifier");
    int radix = f.type == 'b' || f.type == 'o' || f.type == 'x' || f.type == 'X';
    if (f.grouping && (f.type == 'n' || (radix && f.group_char == ',')))
        pa_raise_c("ValueError", "Invalid grouping for integer format specifier");
    char sign = 0;
    if (v->nd < 0) sign = '-';
    else if (f.sign == '+') sign = '+';
    else if (f.sign == ' ') sign = ' ';
    int base = f.type == 'b' ? 2 : f.type == 'o' ? 8 : (f.type == 'x' || f.type == 'X') ? 16 : 10;
    PyAdamasBig* mag = pa_big_abs(v);
    pa_gc_pin(mag);
    PyAdamasStr* ds = base == 10 ? pa_big_str(mag) : pa_big_to_base(mag, base);
    pa_gc_unpin(mag);
    pa_rc_dec(mag);
    const char* d = ds->data;
    int64_t dn = ds->len;
    if (base != 10 && dn >= 2 && d[0] == '0') { d += 2; dn -= 2; }
    char* body0 = (char*)malloc((size_t)dn + 1);
    if (!body0) panic_c("out of memory");
    memcpy(body0, d, (size_t)dn);
    body0[dn] = '\0';
    pa_rc_dec(ds);
    if (f.type == 'X')
        for (char* p = body0; *p; ++p)
            if (*p >= 'a' && *p <= 'f') *p = (char)(*p - 'a' + 'A');
    char* grp = NULL;
    const char* body = body0;
    if (f.grouping) {
        int gsz = base == 10 ? 3 : 4;
        int64_t gcap = dn + dn / gsz + 2;
        grp = (char*)malloc((size_t)gcap);
        if (!grp) { free(body0); panic_c("out of memory"); }
        int64_t gn = kernel_rt_fmt_big_group_write((const uint8_t*)body0, dn,
                                                   (int64_t)(unsigned char)f.group_char,
                                                   gsz, (uint8_t*)grp, gcap - 1);
        grp[gn] = '\0';
        body = grp;
    }
    const char* prefix = NULL;
    if (f.alternate) {
        if (f.type == 'b') prefix = "0b";
        else if (f.type == 'o') prefix = "0o";
        else if (f.type == 'x') prefix = "0x";
        else if (f.type == 'X') prefix = "0X";
    }
    PyAdamasStr* out = pf_pad_parts(sign ? &sign : NULL, prefix, body,
                                    (int64_t)strlen(body), (int64_t)strlen(body), &f);
    free(grp);
    free(body0);
    return out;
}
MARK(pa_big_fmt);

PyAdamasStr* pa_fmt_f64(double v, PyAdamasStr* spec) {
    PilotFmt f;
    pf_parse(spec, &f, 0);
    char type = f.type;
    if (type && type != 'f' && type != 'F' && type != 'e' && type != 'E' &&
        type != 'g' && type != 'G' && type != '%')
        pa_raise_c("ValueError", "Invalid format specifier for float");
    char sign = 0;
    double mag = v;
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
    int iprec = prec < 0 ? 6 : prec;
    if (type == 'f' || type == 'F' || type == '%') {
        char cfmt[16];
        snprintf(cfmt, sizeof cfmt, "%%%s.*%c", f.alternate ? "#" : "", type == 'F' ? 'F' : 'f');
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
            const char* e = strpbrk(body, "eE");
            size_t at = e ? (size_t)(e - body) : strlen(body);
            if (at + 1 < sizeof body) {
                memmove(body + at + 1, body + at, strlen(body + at) + 1);
                body[at] = '.';
            }
        }
    }
    if (f.grouping) {
        char tmp[256];
        int64_t blen = (int64_t)strlen(body);
        int64_t gn = kernel_rt_fmt_group_float_write((const uint8_t*)body, blen,
                                                     (int64_t)(unsigned char)f.group_char,
                                                     (uint8_t*)tmp, (int64_t)sizeof tmp - 1);
        if (gn >= 0 && gn < (int64_t)sizeof body) {
            tmp[gn] = '\0';
            memcpy(body, tmp, (size_t)gn + 1);
        }
    }
    if (type == '%') {
        size_t n = strlen(body);
        if (n + 2 < sizeof body) {
            body[n] = '%';
            body[n + 1] = '\0';
        }
    }
    return pf_pad(sign ? &sign : NULL, body, &f);
}
MARK(pa_fmt_f64);

PyAdamasStr* pa_fmt_str(PyAdamasStr* v, PyAdamasStr* spec) {
    PilotFmt f;
    pf_parse(spec, &f, 1);
    if (f.type && f.type != 's')
        pa_raise_c("ValueError", "Invalid format specifier for str");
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
    PyAdamasStr* out = pf_pad_parts(NULL, NULL, body, n, units, &f);
    free(body);
    return out;
}
MARK(pa_fmt_str);

PyAdamasStr* pa_fmt_complex(PyAdamasComplex* v, PyAdamasStr* spec) {
    PilotFmt f;
    pf_parse(spec, &f, 1);
    PyAdamasStr* cs = pa_complex_str(v);
    pa_gc_pin(cs);
    char* body = (char*)malloc((size_t)cs->len + 1);
    if (!body) panic_c("out of memory");
    memcpy(body, cs->data, (size_t)cs->len + 1);
    PyAdamasStr* out = pf_pad(NULL, body, &f);
    free(body);
    pa_gc_unpin(cs);
    pa_rc_dec(cs);
    return out;
}
MARK(pa_fmt_complex);

typedef struct {
    char* p;
    int64_t len, cap;
} PilotPBuf;

static void pf_pb_append(PilotPBuf* b, const char* s, int64_t n) {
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

static PyAdamasStr* pf_pct_fmt_int(char conv, uint64_t mag, char sign, int left, int zero,
                                   int width, int prec) {
    char digits[80];
    int64_t base = (conv == 'x' || conv == 'X') ? 16 : (conv == 'o' ? 8 : 10);
    int64_t dlen = kernel_rt_fmt_pct_uint_write(mag, base, conv == 'X' ? 1 : 0,
                                                (uint8_t*)digits, (int64_t)sizeof digits - 1);
    digits[dlen] = '\0';
    int64_t ndig = prec > dlen ? prec : dlen;
    int64_t total = ndig + (sign ? 1 : 0);
    int64_t pad = width > total ? width - total : 0;
    char* buf = (char*)malloc((size_t)(total + pad) + 1);
    if (!buf) panic_c("out of memory");
    int64_t k = 0;
    if (left) {
        if (sign) buf[k++] = sign;
        for (int64_t i = ndig - dlen; i > 0; --i) buf[k++] = '0';
        memcpy(buf + k, digits, (size_t)dlen);
        k += dlen;
        for (int64_t i = 0; i < pad; ++i) buf[k++] = ' ';
    } else if (zero) {
        if (sign) buf[k++] = sign;
        for (int64_t i = 0; i < pad; ++i) buf[k++] = '0';
        for (int64_t i = ndig - dlen; i > 0; --i) buf[k++] = '0';
        memcpy(buf + k, digits, (size_t)dlen);
        k += dlen;
    } else {
        for (int64_t i = 0; i < pad; ++i) buf[k++] = ' ';
        if (sign) buf[k++] = sign;
        for (int64_t i = ndig - dlen; i > 0; --i) buf[k++] = '0';
        memcpy(buf + k, digits, (size_t)dlen);
        k += dlen;
    }
    PyAdamasStr* out = str_new(buf, k);
    free(buf);
    return out;
}

static PyAdamasStr* pf_fmt_with(const char* spec, int n, int64_t raw, double d, PyAdamasStr* s, char kind) {
    PyAdamasStr sp = {.pub = n, .len = n, .data = spec};
    switch (kind) {
        case 'i': return pa_fmt_i64(raw, &sp);
        case 'u': return pa_fmt_u64((uint64_t)raw, &sp);
        case 'f': return pa_fmt_f64(d, &sp);
        case 's': return pa_fmt_str(s, &sp);
        default: return NULL;
    }
}

static PyAdamasStr* pf_pct_big_int(int64_t raw, const char* spec, int si, char conv) {
    char buf[80];
    int n = si < 76 ? si : 76;
    for (int i = 0; i < n; ++i) buf[i] = spec[i];
    buf[n] = conv;
    PyAdamasStr* sp = str_new(buf, (int64_t)n + 1);
    PyAdamasStr* r = pa_big_fmt((PyAdamasBig*)(uintptr_t)raw, sp);
    pa_rc_dec(sp);
    return r;
}

static PyAdamasStr* pf_pct_alt_join(const char* pre, int64_t plen, PyAdamasStr* piece,
                                    int width, int zero, int left) {
    int64_t i = 0;
    char sign = 0;
    if (i < piece->len && (piece->data[i] == '-' || piece->data[i] == '+' || piece->data[i] == ' '))
        sign = piece->data[i++];
    while (i < piece->len && piece->data[i] == ' ') ++i;
    int64_t dstart = i;
    while (zero && dstart < piece->len - 1 && piece->data[dstart] == '0') ++dstart;
    int64_t dend = piece->len;
    while (!zero && dend > dstart && piece->data[dend - 1] == ' ') --dend;
    int64_t dlen = dend > dstart ? dend - dstart : 0;
    int64_t total = (sign ? 1 : 0) + plen + dlen;
    int64_t pad = width > total ? width - total : 0;
    char* buf = (char*)malloc((size_t)(total + pad));
    if (!buf) panic_c("out of memory");
    int64_t o = 0;
    if (zero) {
        if (sign) buf[o++] = sign;
        memcpy(buf + o, pre, (size_t)plen); o += plen;
        for (int64_t k = 0; k < pad; ++k) buf[o++] = '0';
        memcpy(buf + o, piece->data + dstart, (size_t)dlen); o += dlen;
    } else if (left) {
        if (sign) buf[o++] = sign;
        memcpy(buf + o, pre, (size_t)plen); o += plen;
        memcpy(buf + o, piece->data + dstart, (size_t)dlen); o += dlen;
        for (int64_t k = 0; k < pad; ++k) buf[o++] = ' ';
    } else {
        for (int64_t k = 0; k < pad; ++k) buf[o++] = ' ';
        if (sign) buf[o++] = sign;
        memcpy(buf + o, pre, (size_t)plen); o += plen;
        memcpy(buf + o, piece->data + dstart, (size_t)dlen); o += dlen;
    }
    PyAdamasStr* out = str_new(buf, total + pad);
    free(buf);
    return out;
}

PyAdamasStr* pa_percent_format(PyAdamasStr* pat, PyAdamasList* args, PyAdamasStr* desc, int64_t is_bytes) {
    (void)is_bytes;
    if (!pat) return str_new("", 0);
    if (!args) args = pa_list_new(0, 0);
    PilotPBuf out = {0};
    const char* p = pat->data;
    int64_t n = pat->len, ai = 0;
    for (int64_t i = 0; i < n; ++i) {
        if (p[i] != '%') { pf_pb_append(&out, &p[i], 1); continue; }
        if (++i >= n) pa_raise_c("ValueError", "incomplete format");
        if (p[i] == '%') { pf_pb_append(&out, "%", 1); continue; }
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
        while (i < n && p[i] >= '0' && p[i] <= '9') width = width * 10 + (p[i++] - '0');
        int prec = -1;
        if (i < n && p[i] == '.') {
            ++i;
            prec = 0;
            while (i < n && p[i] >= '0' && p[i] <= '9') prec = prec * 10 + (p[i++] - '0');
        }
        if (i >= n) pa_raise_c("ValueError", "incomplete format");
        char conv = p[i];
        if (ai >= args->len) pa_raise_c("TypeError", "not enough arguments for format string");
        char dt = (desc && ai < desc->len) ? desc->data[ai] : 'x';
        int64_t raw = args->data[ai++];
        double dv = 0.0;
        if (dt == 'i' || dt == 'b') dv = (double)raw;
        else if (dt == 'f') memcpy(&dv, &raw, sizeof dv);
        char spec[64];
        int si = 0;
        if (left) spec[si++] = '<';
        else if ((conv == 's' || conv == 'r') && width > 0) spec[si++] = '>';
        if (plus) spec[si++] = '+';
        else if (space) spec[si++] = ' ';
        int numeric = conv != 's' && conv != 'r' && conv != 'c';
        if (zero && numeric) spec[si++] = '0';
        if (width > 0) si += snprintf(spec + si, sizeof spec - (size_t)si, "%d", width);
        if (prec >= 0 && (conv == 's' || conv == 'r' || conv == 'f' || conv == 'F' ||
                          conv == 'e' || conv == 'E' || conv == 'g' || conv == 'G'))
            si += snprintf(spec + si, sizeof spec - (size_t)si, ".%d", prec);
        PyAdamasStr* piece = NULL;
        PyAdamasStr* tmp = NULL;
        int tmp_owned = 0;
        switch (conv) {
            case 'd': case 'i': case 'u': case 'n':
                if (dt == 'B') { piece = pf_pct_big_int(raw, spec, si, 'd'); break; }
                if (prec >= 0) {
                    uint64_t mag; char sign = 0;
                    if (dt == 'u') mag = (uint64_t)raw;
                    else if (dt == 'i' || dt == 'b' || dt == 'f') {
                        int64_t iv = dt == 'f' ? (int64_t)dv : raw;
                        if (iv < 0) { sign = '-'; mag = 0ULL - (uint64_t)iv; }
                        else { mag = (uint64_t)iv; if (plus) sign = '+'; else if (space) sign = ' '; }
                    } else pa_raise_c("TypeError", "%%d format: a number is required");
                    piece = pf_pct_fmt_int('d', mag, sign, left, zero, width, prec);
                    break;
                }
                spec[si] = 'd';
                if (dt == 'u') piece = pf_fmt_with(spec, si + 1, raw, 0.0, NULL, 'u');
                else if (dt == 'i' || dt == 'b') piece = pf_fmt_with(spec, si + 1, raw, 0.0, NULL, 'i');
                else if (dt == 'f') piece = pf_fmt_with(spec, si + 1, (int64_t)dv, 0.0, NULL, 'i');
                else pa_raise_c("TypeError", "%%d format: a number is required");
                break;
            case 'x': case 'X': case 'o':
                if (dt == 'B') { piece = pf_pct_big_int(raw, spec, si, conv); break; }
                if (dt != 'i' && dt != 'b' && dt != 'u') pa_raise_c("TypeError", "%%x format: an integer is required");
                if (prec >= 0) {
                    uint64_t mag; char sign = 0;
                    if (dt == 'u') mag = (uint64_t)raw;
                    else if (raw < 0) { sign = '-'; mag = 0ULL - (uint64_t)raw; }
                    else { mag = (uint64_t)raw; if (plus) sign = '+'; else if (space) sign = ' '; }
                    piece = pf_pct_fmt_int(conv, mag, sign, left, zero, width, prec);
                    break;
                }
                spec[si] = conv;
                piece = pf_fmt_with(spec, si + 1, raw, 0.0, NULL, dt == 'u' ? 'u' : 'i');
                break;
            case 'f': case 'F': case 'e': case 'E': case 'g': case 'G':
                if (dt != 'f' && dt != 'i' && dt != 'b' && dt != 'u')
                    pa_raise_c("TypeError", "%%f format: a number is required");
                spec[si] = conv;
                piece = pf_fmt_with(spec, si + 1, 0, dv, NULL, 'f');
                break;
            case 'c':
                spec[si] = 's';
                if (dt == 'i' || dt == 'b') {
                    if (raw < 0 || raw > 255) pa_raise_c("ValueError", "%%c requires a character code in range(256)");
                    char ch = (char)raw;
                    tmp = str_new(&ch, 1);
                    tmp_owned = 1;
                } else if (dt == 's') {
                    tmp = (PyAdamasStr*)raw;
                    if (!tmp || tmp->len != 1) pa_raise_c("ValueError", "%%c requires a single character");
                } else pa_raise_c("TypeError", "%%c requires an int or a single character");
                pa_gc_pin(tmp);
                piece = pf_fmt_with(spec, si + 1, 0, 0.0, tmp, 's');
                pa_gc_unpin(tmp);
                break;
            case 's': case 'r': {
                spec[si] = 's';
                PyAdamasStr* sv = NULL;
                if (dt == 's') {
                    sv = (PyAdamasStr*)raw;
                    if (conv == 'r') { tmp = pa_repr_str(sv); sv = tmp; tmp_owned = 1; }
                } else if (dt == 'B') { tmp = pa_big_str((PyAdamasBig*)(uintptr_t)raw); sv = tmp; tmp_owned = 1; }
                else if (dt == 'i') { tmp = pa_str_from_i64(raw); sv = tmp; tmp_owned = 1; }
                else if (dt == 'b') { tmp = pa_str_from_bool(raw); sv = tmp; tmp_owned = 1; }
                else if (dt == 'n') { tmp = pa_str_from_none(); sv = tmp; tmp_owned = 1; }
                else if (dt == 'f') { tmp = pa_str_from_f64(dv); sv = tmp; tmp_owned = 1; }
                else if (dt == 'x' || dt == 'u') {
                    tmp = conv == 'r' ? pa_repr_any(raw) : pa_str_any(raw);
                    sv = tmp; tmp_owned = 1;
                } else pa_raise_c("TypeError", "unsupported format argument type");
                pa_gc_pin(tmp);
                piece = pf_fmt_with(spec, si + 1, 0, 0.0, sv, 's');
                pa_gc_unpin(tmp);
                break;
            }
            default: pa_raise_c("ValueError", "unsupported format character");
        }
        if (!piece) pa_raise_c("ValueError", "format failed");
        if (alt && (conv == 'x' || conv == 'X' || conv == 'o')) {
            const char* pre = conv == 'x' ? "0x" : (conv == 'X' ? "0X" : "0o");
            PyAdamasStr* joined = pf_pct_alt_join(pre, 2, piece, width, zero, left);
            pa_rc_dec(piece);
            piece = joined;
        }
        pf_pb_append(&out, piece->data, piece->len);
        pa_rc_dec(piece);
        if (tmp_owned && tmp && tmp != piece) pa_rc_dec(tmp);
    }
    if (ai < args->len)
        pa_raise_c("TypeError", "not all arguments converted during string formatting");
    PyAdamasStr* res = str_new(out.p ? out.p : "", out.len);
    free(out.p);
    return res;
}
MARK(pa_percent_format);

int64_t pa_truth_unknown(int64_t v) {
    if (!v || pa_any_is_none(v)) return 0;
    if (pa_nanbox_is_imm(v)) return pa_nanbox_imm_payload(v) == 2 ? 1 : 0;
    if (!pa_unknown_is_heap(v)) return 1;
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    int64_t len = 0, val = 0;
    if (h->kind == PYADAMAS_RC_STR) len = ((PyAdamasStr*)(uintptr_t)v)->len;
    else if (h->kind == PYADAMAS_RC_LIST) len = ((PyAdamasList*)(uintptr_t)v)->len;
    else if (h->kind == PYADAMAS_RC_DICT) len = ((PyAdamasDict*)(uintptr_t)v)->len;
    else if (h->kind == PYADAMAS_RC_JSONBOOL || h->kind == PYADAMAS_RC_ANYINT)
        val = *(int64_t*)(uintptr_t)v;
    int64_t r = kernel_rt_fmt_truth_kind((int64_t)h->kind, len, val);
    if (r >= 0) return r;
    if (h->kind == PYADAMAS_RC_BIGINT) return pa_big_truth((PyAdamasBig*)(uintptr_t)v);
    if (h->kind == PYADAMAS_RC_CPYFLOAT) {
        double d;
        memcpy(&d, (void*)(uintptr_t)v, sizeof d);
        return d != 0.0 ? 1 : 0;
    }
    if (h->kind == PYADAMAS_RC_INSTANCE) return pa_instance_truth((void*)(uintptr_t)v);
    return 1;
}
MARK(pa_truth_unknown);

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
        if (h->kind == PYADAMAS_RC_BIGINT) { pa_print_any(v); return; }
        if (h->kind == PYADAMAS_RC_CPYFLOAT || h->kind == PYADAMAS_RC_LIST ||
            h->kind == PYADAMAS_RC_DICT) { pa_print_cpy_value(v); return; }
        if (h->kind == PYADAMAS_RC_ANYINT) { pa_print_i64(*(int64_t*)(uintptr_t)v); return; }
        if (h->kind == PYADAMAS_RC_JSONNULL) { fputs("None", stdout); return; }
        if (h->kind == PYADAMAS_RC_JSONBOOL) {
            fputs(*(int64_t*)(uintptr_t)v ? "True" : "False", stdout);
            return;
        }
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
MARK(pa_print_any_repr);
