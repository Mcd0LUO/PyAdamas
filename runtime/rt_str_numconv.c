#include "rt_internal.h"

/* Two-digit decimal lookup table to halve divisions. */
static const char pa_dec2[] =
    "00010203040506070809"
    "10111213141516171819"
    "20212223242526272829"
    "30313233343536373839"
    "40414243444546474849"
    "50515253545556575859"
    "60616263646566676869"
    "70717273747576777879"
    "80818283848586878889"
    "90919293949596979899";

static inline int u64_dec_digits(uint64_t m) {
    int n = 1;
    if (m >= 10000000000ull) { m /= 10000000000ull; n += 10; }
    if (m >= 100000) { m /= 100000; n += 5; }
    if (m >= 1000) { m /= 1000; n += 3; }
    if (m >= 100) { m /= 100; n += 2; }
    if (m >= 10) n += 1;
    return n;
}

/* Write decimal digits of mag backwards ending before end; returns start pointer. */
static inline char* u64_write_dec(char* end, uint64_t mag) {
    char* p = end;
    if (mag < 10u) {
        *--p = (char)('0' + (int)mag);
        return p;
    }
    do {
        unsigned r = (unsigned)(mag % 100u);
        mag /= 100u;
        p -= 2;
        p[0] = pa_dec2[r * 2];
        p[1] = pa_dec2[r * 2 + 1];
    } while (mag >= 100u);
    if (mag >= 10u) {
        p -= 2;
        p[0] = pa_dec2[(unsigned)mag * 2];
        p[1] = pa_dec2[(unsigned)mag * 2 + 1];
    } else if (mag) {
        *--p = (char)('0' + (int)mag);
    }
    return p;
}

/* Format decimal integer into caller buffer without allocation; returns byte count. */
int64_t pa_i64_to_buf(char* dst, int64_t v) {
    uint64_t mag = v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
    int len = u64_dec_digits(mag) + (v < 0);
    char* p = u64_write_dec(dst + len, mag);
    if (v < 0) *--p = '-';
    return len;
}

int64_t pa_u64_to_buf(char* dst, uint64_t v) {
    int len = u64_dec_digits(v);
    u64_write_dec(dst + len, v);
    return len;
}

/* Decimal rendering directly into the final allocation. Unlike a generic
   convert, the intermediate string has no observer and no RC lifetime. */
PyAdamasStr* pa_str_concat_i64(PyAdamasStr* prefix, int64_t v) {
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    uint64_t mag = v < 0 ? 0 - (uint64_t)v : (uint64_t)v;
    int64_t digits = u64_dec_digits(mag) + (v < 0);
    PyAdamasStr* s = str_alloc_raw(prefix->len + digits);
    char* p = (char*)s->data;
    memcpy(p, prefix->data, (size_t)prefix->len);
    char* first = u64_write_dec(p + s->len, mag);
    if (v < 0) *--first = '-';
    return str_seal_n(s, prefix->pub + digits);
}

PyAdamasStr* pa_str_from_i64(int64_t v) {
    /* Untag tagged int when int-tag mode is enabled. */
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    // Return interned single-char string for digits 0..9 (pass ASCII code '0'+v, not v).
    if ((uint64_t)v < 10u) {
        /* Fall back to pa_char_str if called before pa_static_strs_init populates pa_char_tab. */
        PyAdamasStr* d = pa_char_tab[(int)('0' + v)];
        if (d) return d;
        return pa_char_str((int64_t)('0' + v));
    }
    /* Return interned small-int string when |v| < pa_str_int_cache_limit (0 disables). */
    if (v > -pa_str_int_cache_limit && v < pa_str_int_cache_limit)
        return pa_small_int_str(v);
    // Format directly backwards into the allocated string to avoid stack-buffer forwarding stalls.
    uint64_t mag = v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
    int len = u64_dec_digits(mag) + (v < 0);
    PyAdamasStr* s = str_alloc_raw(len);
    char* p = u64_write_dec((char*)s->data + len, mag);
    if (v < 0) *--p = '-';
    s->pub = len;  // All ASCII: pub equals byte length.
    return s;
}

PyAdamasStr* pa_str_from_u64(uint64_t v) {
    if (v < 10u) return pa_char_str((int64_t)('0' + v));
    if (v < (uint64_t)pa_str_int_cache_limit) return pa_small_int_str((int64_t)v);
    int len = u64_dec_digits(v);
    PyAdamasStr* s = str_alloc_raw(len);
    u64_write_dec((char*)s->data + len, v);
    s->pub = len;
    return s;
}

/* Format float in hex with 13 fractional digits matching CPython float.hex(). */
PyAdamasStr* pa_float_hex(double x) {
    if (x == 0.0) {
        const int neg = signbit(x) ? 1 : 0;
        const char* z = neg ? "-0x0.0p+0" : "0x0.0p+0";
        return str_new(z, (int64_t)strlen(z));
    }
    char buf[64];
    snprintf(buf, sizeof buf, "%a", x);
    char out[96];
    char* o = out;
    const char* p = buf;
    if (*p == '-') { *o++ = *p++; }
    char mant[40];
    int mi = 0;
    while (*p && *p != 'p') mant[mi++] = *p++;
    mant[mi] = 0;
    int exp = 0;
    if (*p == 'p') exp = (int)strtol(p + 1, NULL, 10);
    char ipart[40] = "0";
    char frac[64] = "";
    const char* dot = strchr(mant, '.');
    if (dot) {
        size_t il = (size_t)(dot - mant);
        if (il > sizeof ipart - 1) il = sizeof ipart - 1;
        memcpy(ipart, mant, il);
        ipart[il] = 0;
        snprintf(frac, sizeof frac, "%s", dot + 1);
    } else {
        snprintf(ipart, sizeof ipart, "%s", mant);
    }
    char pad[16];
    memset(pad, '0', 13);
    pad[13] = 0;
    for (int k = 0; k < 13 && frac[k]; ++k) pad[k] = frac[k];
    snprintf(o, (size_t)(sizeof out - (size_t)(o - out)), "%s.%sp%+d", ipart, pad, exp);
    return str_new(out, (int64_t)strlen(out));
}

double pa_float_fromhex(PyAdamasStr* s) {
    if (!s) return 0.0;
    char buf[128];
    int64_t n = s->len;
    if (n > (int64_t)sizeof buf - 1) n = (int64_t)sizeof buf - 1;
    memcpy(buf, s->data, (size_t)n);
    buf[n] = 0;
    while (n > 0 && (buf[n - 1] == ' ' || buf[n - 1] == '\t')) buf[--n] = 0;
    char* end = NULL;
    double v = strtod(buf, &end);
    if (end == buf) pa_raise_c("ValueError", "invalid hexadecimal floating-point string");
    return v;
}

/* Shortest round-trip decimal repr (CPython rules: append .0 for integers; scientific only
   when decimal exponent <= -4 or > 16, rather than %g precision threshold). */
void format_double(char* buf, size_t n, double v) {
    if (isnan(v)) {
        snprintf(buf, n, "nan");
        return;
    }
    if (isinf(v)) {
        snprintf(buf, n, v > 0 ? "inf" : "-inf");
        return;
    }

    /* Search upward from shortest precision to find the first exact strtod round-trip. */
    char sci[64];
    int prec = 0;
    for (prec = 1; prec <= 17; ++prec) {
        snprintf(sci, sizeof sci, "%.*e", prec - 1, v);
        if (strtod(sci, NULL) == v) break;
    }

    const char* s = sci;
    int neg = 0;
    if (*s == '-') {
        neg = 1;
        ++s;
    }
    char digits[32];
    int nd = 0;
    while (*s && *s != 'e') {
        if (*s >= '0' && *s <= '9') digits[nd++] = *s;
        ++s;
    }
    int e10 = (*s == 'e') ? atoi(s + 1) : 0;
    while (nd > 1 && digits[nd - 1] == '0') --nd; /* keep single "0" for 0.0 */

    int decpt = e10 + 1; /* value = 0.<digits> * 10^decpt */
    char out[64];
    int k = 0;
    if (neg) out[k++] = '-';
    if (decpt <= -4 || decpt > 16) {
        out[k++] = digits[0];
        if (nd > 1) {
            out[k++] = '.';
            for (int i = 1; i < nd; ++i) out[k++] = digits[i];
        }
        int ex = decpt - 1 < 0 ? 1 - decpt : decpt - 1;
        out[k++] = 'e';
        out[k++] = decpt - 1 < 0 ? '-' : '+';
        if (ex < 10) out[k++] = '0';
        k += snprintf(out + k, sizeof out - (size_t)k, "%d", ex);
    } else if (decpt <= 0) {
        out[k++] = '0';
        out[k++] = '.';
        for (int i = 0; i < -decpt; ++i) out[k++] = '0';
        for (int i = 0; i < nd; ++i) out[k++] = digits[i];
    } else if (decpt >= nd) {
        for (int i = 0; i < nd; ++i) out[k++] = digits[i];
        for (int i = nd; i < decpt; ++i) out[k++] = '0';
        out[k++] = '.';
        out[k++] = '0';
    } else {
        for (int i = 0; i < decpt; ++i) out[k++] = digits[i];
        out[k++] = '.';
        for (int i = decpt; i < nd; ++i) out[k++] = digits[i];
    }
    out[k] = '\0';
    snprintf(buf, n, "%s", out);
}

PyAdamasStr* pa_str_from_f64(double v) {
    char buf[64];
    format_double(buf, sizeof buf, v);
    return str_new(buf, (int64_t)strlen(buf));
}

PyAdamasStr* pa_str_from_bool(int64_t v) {
    return v ? pa_str_true() : pa_str_false();
}

PyAdamasStr* pa_str_from_none(void) { return pa_str_none(); }


static int digit_val(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'z') return c - 'a' + 10;
    if (c >= 'A' && c <= 'Z') return c - 'A' + 10;
    return -1;
}

static int is_space(char c) {
    return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\v' || c == '\f';
}

/* Free temporary buffer before longjmp; exc_new copies message. */
static _Noreturn void int_literal_error(PyAdamasStr* s, int base) {
    PyAdamasStr* r = pa_repr_str(s);
    char head[64];
    int hn = snprintf(head, sizeof head, "invalid literal for int() with base %d: ", base);
    if (hn < 0) hn = 0;
    size_t total = (size_t)hn + (size_t)r->len + 1;
    char* msg = (char*)malloc(total);
    if (!msg) panic_c("out of memory");
    memcpy(msg, head, (size_t)hn);
    memcpy(msg + hn, r->data, (size_t)r->len);
    msg[total - 1] = '\0';
    PyAdamasException* e = exc_new("ValueError", msg);
    free(msg);
    pa_rc_dec(r);
    exc_free(pending_exc);
    pending_exc = e;
    exc_longjmp();
}

int64_t pa_str_to_i64(PyAdamasStr* s, int64_t base) {
    if (base != 0 && (base < 2 || base > 36))
        pa_raise_c("ValueError", "int() base must be >= 2 and <= 36");
    const char* p = s->data;
    const char* end = s->data + s->len;
    while (p < end && is_space(*p)) ++p;
    int neg = 0;
    if (p < end && (*p == '+' || *p == '-')) {
        neg = *p == '-';
        ++p;
    }
    int b = (int)(base == 0 ? 10 : base);
    if (p + 1 < end && p[0] == '0' &&
        (p[1] == 'x' || p[1] == 'X' || p[1] == 'o' || p[1] == 'O' || p[1] == 'b' ||
         p[1] == 'B')) {
        int pref = p[1] == 'x' || p[1] == 'X' ? 16 : p[1] == 'o' || p[1] == 'O' ? 8 : 2;
        if (base != 0 && base != pref)
            int_literal_error(s, (int)base);
        b = pref;
        p += 2;
    }
    uint64_t acc = 0;
    int any = 0;
    while (p < end) {
        char c = *p;
        if (c == '_') {
            if (!any) break;
            ++p;
            continue;
        }
        int d = digit_val(c);
        if (d < 0 || d >= b) break;
        acc = acc * (uint64_t)b + (uint64_t)d;
        any = 1;
        ++p;
    }
    while (p < end && is_space(*p)) ++p;
    if (!any || p != end) int_literal_error(s, b);
    return neg ? (int64_t)(0 - acc) : (int64_t)acc;
}

/* Clinger fast path: exact double rounding when mantissa < 2^53 and |exp10| <= 22. */
static int f64_fast_path(const char* p, int64_t n, double* out) {
    static const double pow10[] = {
        1e0,  1e1,  1e2,  1e3,  1e4,  1e5,  1e6,  1e7,  1e8,  1e9,  1e10, 1e11,
        1e12, 1e13, 1e14, 1e15, 1e16, 1e17, 1e18, 1e19, 1e20, 1e21, 1e22,
    };
    int64_t i = 0;
    while (i < n && is_space(p[i])) ++i;
    int neg = 0;
    if (i < n && (p[i] == '+' || p[i] == '-')) {
        neg = p[i] == '-';
        ++i;
    }
    uint64_t mant = 0;
    int digits = 0, any = 0, exp10 = 0;
    while (i < n && p[i] >= '0' && p[i] <= '9') {
        if (mant || p[i] != '0') {
            if (++digits > 15) return 0;  /* Exceeds exact 2^53 mantissa range. */
            mant = mant * 10 + (uint64_t)(p[i] - '0');
        }
        any = 1;
        ++i;
    }
    if (i < n && p[i] == '.') {
        ++i;
        while (i < n && p[i] >= '0' && p[i] <= '9') {
            if (mant || p[i] != '0') {
                if (++digits > 15) return 0;
                mant = mant * 10 + (uint64_t)(p[i] - '0');
            }
            any = 1;
            --exp10;
            ++i;
        }
    }
    if (!any) return 0;  /* Defer special strings (inf/nan/hex floats) to strtod. */
    if (i < n && (p[i] == 'e' || p[i] == 'E')) {
        ++i;
        int eneg = 0;
        if (i < n && (p[i] == '+' || p[i] == '-')) {
            eneg = p[i] == '-';
            ++i;
        }
        if (i >= n || p[i] < '0' || p[i] > '9') return 0;
        int ev = 0;
        while (i < n && p[i] >= '0' && p[i] <= '9') {
            if (ev < 1000) ev = ev * 10 + (p[i] - '0');
            ++i;
        }
        exp10 += eneg ? -ev : ev;
    }
    while (i < n && is_space(p[i])) ++i;
    if (i != n) return 0;  /* Defer trailing characters (including '_') to strtod. */
    if (exp10 > 22 || exp10 < -22) return 0;
    double v = (double)mant;
    if (exp10 > 0) v *= pow10[exp10];
    else if (exp10 < 0) v /= pow10[-exp10];
    *out = neg ? -v : v;
    return 1;
}

double pa_str_to_f64(PyAdamasStr* s) {
    double fast = 0.0;
    if (f64_fast_path(s->data, s->len, &fast)) return fast;
    char stackbuf[64];
    char* buf = stackbuf;
    if (s->len + 1 > (int64_t)sizeof stackbuf) {
        buf = (char*)malloc((size_t)s->len + 1);
        if (!buf) panic_c("out of memory");
    }
    memcpy(buf, s->data, (size_t)s->len);
    buf[s->len] = 0;
    char* endp = NULL;
    double v = strtod(buf, &endp);
    int bad = (endp == buf);
    while (endp && *endp && is_space(*endp)) ++endp;
    if (endp && *endp) bad = 1;
    if (buf != stackbuf) free(buf);
    if (bad) {
        PyAdamasStr* r = pa_repr_str(s);
        const char* head = "could not convert string to float: ";
        size_t hn = strlen(head);
        size_t total = hn + (size_t)r->len + 1;
        char* msg = (char*)malloc(total);
        if (!msg) panic_c("out of memory");
        memcpy(msg, head, hn);
        memcpy(msg + hn, r->data, (size_t)r->len);
        msg[total - 1] = '\0';
        PyAdamasException* e = exc_new("ValueError", msg);
        free(msg);
        pa_rc_dec(r);
        exc_free(pending_exc);
        pending_exc = e;
        exc_longjmp();
    }
    return v;
}

/* Grouped lookup tables for base 2/8/16 formatting (8, 3, or 2 digits per iteration). */
static const char pa_hex2[] =
    "000102030405060708090a0b0c0d0e0f"
    "101112131415161718191a1b1c1d1e1f"
    "202122232425262728292a2b2c2d2e2f"
    "303132333435363738393a3b3c3d3e3f"
    "404142434445464748494a4b4c4d4e4f"
    "505152535455565758595a5b5c5d5e5f"
    "606162636465666768696a6b6c6d6e6f"
    "707172737475767778797a7b7c7d7e7f"
    "808182838485868788898a8b8c8d8e8f"
    "909192939495969798999a9b9c9d9e9f"
    "a0a1a2a3a4a5a6a7a8a9aaabacadaeaf"
    "b0b1b2b3b4b5b6b7b8b9babbbcbdbebf"
    "c0c1c2c3c4c5c6c7c8c9cacbcccdcecf"
    "d0d1d2d3d4d5d6d7d8d9dadbdcdddedf"
    "e0e1e2e3e4e5e6e7e8e9eaebecedeeef"
    "f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff";

static const char pa_bin8[] =
    "00000000" "00000001" "00000010" "00000011"
    "00000100" "00000101" "00000110" "00000111"
    "00001000" "00001001" "00001010" "00001011"
    "00001100" "00001101" "00001110" "00001111"
    "00010000" "00010001" "00010010" "00010011"
    "00010100" "00010101" "00010110" "00010111"
    "00011000" "00011001" "00011010" "00011011"
    "00011100" "00011101" "00011110" "00011111"
    "00100000" "00100001" "00100010" "00100011"
    "00100100" "00100101" "00100110" "00100111"
    "00101000" "00101001" "00101010" "00101011"
    "00101100" "00101101" "00101110" "00101111"
    "00110000" "00110001" "00110010" "00110011"
    "00110100" "00110101" "00110110" "00110111"
    "00111000" "00111001" "00111010" "00111011"
    "00111100" "00111101" "00111110" "00111111"
    "01000000" "01000001" "01000010" "01000011"
    "01000100" "01000101" "01000110" "01000111"
    "01001000" "01001001" "01001010" "01001011"
    "01001100" "01001101" "01001110" "01001111"
    "01010000" "01010001" "01010010" "01010011"
    "01010100" "01010101" "01010110" "01010111"
    "01011000" "01011001" "01011010" "01011011"
    "01011100" "01011101" "01011110" "01011111"
    "01100000" "01100001" "01100010" "01100011"
    "01100100" "01100101" "01100110" "01100111"
    "01101000" "01101001" "01101010" "01101011"
    "01101100" "01101101" "01101110" "01101111"
    "01110000" "01110001" "01110010" "01110011"
    "01110100" "01110101" "01110110" "01110111"
    "01111000" "01111001" "01111010" "01111011"
    "01111100" "01111101" "01111110" "01111111"
    "10000000" "10000001" "10000010" "10000011"
    "10000100" "10000101" "10000110" "10000111"
    "10001000" "10001001" "10001010" "10001011"
    "10001100" "10001101" "10001110" "10001111"
    "10010000" "10010001" "10010010" "10010011"
    "10010100" "10010101" "10010110" "10010111"
    "10011000" "10011001" "10011010" "10011011"
    "10011100" "10011101" "10011110" "10011111"
    "10100000" "10100001" "10100010" "10100011"
    "10100100" "10100101" "10100110" "10100111"
    "10101000" "10101001" "10101010" "10101011"
    "10101100" "10101101" "10101110" "10101111"
    "10110000" "10110001" "10110010" "10110011"
    "10110100" "10110101" "10110110" "10110111"
    "10111000" "10111001" "10111010" "10111011"
    "10111100" "10111101" "10111110" "10111111"
    "11000000" "11000001" "11000010" "11000011"
    "11000100" "11000101" "11000110" "11000111"
    "11001000" "11001001" "11001010" "11001011"
    "11001100" "11001101" "11001110" "11001111"
    "11010000" "11010001" "11010010" "11010011"
    "11010100" "11010101" "11010110" "11010111"
    "11011000" "11011001" "11011010" "11011011"
    "11011100" "11011101" "11011110" "11011111"
    "11100000" "11100001" "11100010" "11100011"
    "11100100" "11100101" "11100110" "11100111"
    "11101000" "11101001" "11101010" "11101011"
    "11101100" "11101101" "11101110" "11101111"
    "11110000" "11110001" "11110010" "11110011"
    "11110100" "11110101" "11110110" "11110111"
    "11111000" "11111001" "11111010" "11111011"
    "11111100" "11111101" "11111110" "11111111";

static inline int u64_bit_length(uint64_t m) {
    return m ? 64 - __builtin_clzll(m) : 0;
}

static int u64_base_digits(uint64_t mag, int64_t base) {
    if (base == 16) {
        int b = u64_bit_length(mag);
        return b ? (b + 3) / 4 : 1;
    }
    if (base == 2) {
        int b = u64_bit_length(mag);
        return b ? b : 1;
    }
    if (base == 8) {
        int b = u64_bit_length(mag);
        return b ? (b + 2) / 3 : 1;
    }
    int n = 1;
    while (mag >= (uint64_t)base) { mag /= (uint64_t)base; ++n; }
    return n;
}

static int u64_to_base_rev(char* dst_end, uint64_t mag, int64_t base) {
    static const char* digits = "0123456789abcdef";
    char* q = dst_end;
    int n = 0;
    switch (base) {
        case 2:
            while (mag >= 256u) {
                unsigned g = (unsigned)(mag & 255u);
                mag >>= 8;
                q -= 8;
                memcpy(q, pa_bin8 + (size_t)g * 8, 8);
                n += 8;
            }
            do {
                *--q = (char)('0' + (int)(mag & 1));
                mag >>= 1;
                ++n;
            } while (mag);
            break;
        case 8:
            while (mag >= 512u) {
                unsigned g = (unsigned)(mag & 511u);
                mag >>= 9;
                q -= 3;
                q[0] = (char)('0' + (int)(g >> 6));
                q[1] = (char)('0' + (int)((g >> 3) & 7));
                q[2] = (char)('0' + (int)(g & 7));
                n += 3;
            }
            if (mag >= 64u) {
                *--q = (char)('0' + (int)(mag & 7));
                *--q = (char)('0' + (int)((mag >> 3) & 7));
                *--q = (char)('0' + (int)(mag >> 6));
                n += 3;
                break;
            }
            do {
                *--q = (char)('0' + (int)(mag & 7));
                mag >>= 3;
                ++n;
            } while (mag);
            break;
        case 16:
            while (mag >= 256u) {
                unsigned g = (unsigned)(mag & 255u);
                mag >>= 8;
                q -= 2;
                q[0] = pa_hex2[g * 2];
                q[1] = pa_hex2[g * 2 + 1];
                n += 2;
            }
            do {
                *--q = digits[mag & 15];
                mag >>= 4;
                ++n;
            } while (mag);
            break;
        default:
            do {
                *--q = digits[mag % (uint64_t)base];
                mag /= (uint64_t)base;
                ++n;
            } while (mag);
            break;
    }
    return n;
}

PyAdamasStr* pa_int_to_base(int64_t v, int64_t base) {
    uint64_t mag = v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
    int n = u64_base_digits(mag, base);
    int k = n + 2 + (v < 0);
    PyAdamasStr* s = str_alloc_raw(k);
    char* out = (char*)s->data;
    int o = 0;
    if (v < 0) out[o++] = '-';
    out[o++] = '0';
    out[o++] = base == 16 ? 'x' : base == 8 ? 'o' : 'b';
    u64_to_base_rev(out + k, mag, base);
    /* Output is strictly ASCII; pub equals byte length. */
    s->pub = k;
    return s;
}

/* Unsigned base formatting so u64 values >= 2^63 never get a '-' sign. */
PyAdamasStr* pa_uint_to_base(uint64_t v, int64_t base) {
    int n = u64_base_digits(v, base);
    PyAdamasStr* s = str_alloc_raw(n + 2);
    char* out = (char*)s->data;
    out[0] = '0';
    out[1] = base == 16 ? 'x' : base == 8 ? 'o' : 'b';
    u64_to_base_rev(out + n + 2, v, base);
    s->pub = n + 2;
    return s;
}

double pa_round_f64(double x, int64_t ndigits) {
    if (!isfinite(x) || x == 0.0 || ndigits > 323) return x;
    if (ndigits < -308) return copysign(0.0, x);
    if (ndigits == 0) return nearbyint(x);
    /* At most 309 integer digits and 323 fractional digits. */
    char buf[640];
    if (ndigits > 0) {
        snprintf(buf, sizeof buf, "%.*f", (int)ndigits, x);
        return strtod(buf, NULL);
    }
    /* Round the exact integer digits, not a rounded binary quotient. */
    double whole;
    double fraction = modf(fabs(x), &whole);
    buf[0] = '0';
    int n = snprintf(buf + 1, sizeof buf - 1, "%.0f", whole);
    int cut = n + (int)ndigits + 1;
    if (cut <= 0) return copysign(0.0, x);
    int sticky = fraction != 0.0;
    for (int i = cut + 1; i <= n; ++i) sticky |= buf[i] != '0';
    int up = buf[cut] > '5' || (buf[cut] == '5' && (sticky || (buf[cut-1] & 1)));
    memset(buf + cut, '0', n + 1 - cut);
    for (int j = cut - 1; up; --j) {
        up = buf[j] == '9';
        buf[j] = up ? '0' : buf[j] + 1;
    }
    double result = strtod(buf, NULL);
    if (isinf(result)) pa_raise_c("OverflowError", "rounded value too large to represent");
    return copysign(result, x);
}

int64_t pa_round_i64(int64_t v, int64_t ndigits) {
    if (ndigits >= 0) return v;
    if (ndigits < -19) return 0;
    uint64_t p = 1, mag = v < 0 ? 0ULL - (uint64_t)v : (uint64_t)v;
    for (int i = 0; i < -ndigits; ++i) p *= 10;
    uint64_t q = mag / p, r = mag % p;
    if (r > p / 2 || (r == p / 2 && (q & 1))) ++q;
    return (int64_t)(v < 0 ? 0ULL - q * p : q * p);
}
