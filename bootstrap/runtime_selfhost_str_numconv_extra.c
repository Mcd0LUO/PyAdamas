/* Remaining pure scalar/rounding helpers from runtime/rt_str_numconv.c. */
#include "rt_internal.h"
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_round_dec_write(const uint8_t* src, int64_t n, int64_t cut,
                                         int64_t frac_nz, uint8_t* out, int64_t cap);
extern int64_t kernel_rt_float_hex_pad(const uint8_t* frac, int64_t fn,
                                       uint8_t* out, int64_t cap);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

PyAdamasStr* pa_str_from_bool(int64_t v) {
    return v ? pa_str_true() : pa_str_false();
}
MARK(pa_str_from_bool);

PyAdamasStr* pa_str_from_none(void) {
    return pa_str_none();
}
MARK(pa_str_from_none);

PyAdamasStr* pa_float_hex(double x) {
    if (x == 0.0) {
        const char* z = signbit(x) ? "-0x0.0p+0" : "0x0.0p+0";
        return str_new(z, (int64_t)strlen(z));
    }
    char buf[64];
    snprintf(buf, sizeof buf, "%a", x);
    char out[96];
    char* o = out;
    const char* p = buf;
    if (*p == '-') *o++ = *p++;
    char mant[40];
    int mi = 0;
    while (*p && *p != 'p') mant[mi++] = *p++;
    mant[mi] = 0;
    int exp = 0;
    if (*p == 'p') {
        p++;
        int eneg = 0;
        if (*p == '+') p++;
        else if (*p == '-') { eneg = 1; p++; }
        while (*p >= '0' && *p <= '9') {
            exp = exp * 10 + (*p - '0');
            p++;
        }
        if (eneg) exp = -exp;
    }
    int dot = -1;
    for (int i = 0; i < mi; ++i) {
        if (mant[i] == '.') { dot = i; break; }
    }
    char ipart[40] = "0";
    const char* frac = "";
    int fn = 0;
    if (dot >= 0) {
        int il = dot < (int)sizeof(ipart) - 1 ? dot : (int)sizeof(ipart) - 1;
        memcpy(ipart, mant, (size_t)il);
        ipart[il] = 0;
        frac = mant + dot + 1;
        fn = mi - dot - 1;
    } else {
        int il = mi < (int)sizeof(ipart) - 1 ? mi : (int)sizeof(ipart) - 1;
        memcpy(ipart, mant, (size_t)il);
        ipart[il] = 0;
    }
    char pad[16];
    int64_t pn = kernel_rt_float_hex_pad((const uint8_t*)frac, fn, (uint8_t*)pad, 13);
    pad[pn] = 0;
    snprintf(o, (size_t)(sizeof out - (size_t)(o - out)), "%s.%sp%+d", ipart, pad, exp);
    return str_new(out, (int64_t)strlen(out));
}
MARK(pa_float_hex);

double pa_round_f64(double x, int64_t ndigits) {
    if (!isfinite(x) || x == 0.0 || ndigits > 323) return x;
    if (ndigits < -308) return copysign(0.0, x);
    if (ndigits == 0) return nearbyint(x);
    char buf[640];
    if (ndigits > 0) {
        snprintf(buf, sizeof buf, "%.*f", (int)ndigits, x);
        return strtod(buf, NULL);
    }
    double whole;
    double fraction = modf(fabs(x), &whole);
    buf[0] = '0';
    int n = snprintf(buf + 1, sizeof buf - 1, "%.0f", whole);
    int cut = n + (int)ndigits + 1;
    if (cut <= 0) return copysign(0.0, x);
    char rounded[640];
    int64_t rlen = kernel_rt_round_dec_write((const uint8_t*)buf, n, cut,
                                             fraction != 0.0 ? 1 : 0,
                                             (uint8_t*)rounded, (int64_t)sizeof rounded - 1);
    rounded[rlen] = 0;
    double result = strtod(rounded, NULL);
    if (isinf(result)) pa_raise_c("OverflowError", "rounded value too large to represent");
    return copysign(result, x);
}
MARK(pa_round_f64);
