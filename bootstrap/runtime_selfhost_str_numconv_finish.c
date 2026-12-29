/* Remaining wrappers closing runtime/rt_str_numconv.c (16/16 exports). */
#include "rt_internal.h"
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_f64_trim_ws(const uint8_t* s, int64_t n);
extern int64_t kernel_rt_f64_fmt_assemble(const uint8_t* sci, int64_t n,
                                          uint8_t* out, int64_t cap);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

double pa_float_fromhex(PyAdamasStr* s) {
    if (!s) return 0.0;
    char buf[128];
    int64_t n = s->len;
    if (n > (int64_t)sizeof buf - 1) n = (int64_t)sizeof buf - 1;
    memcpy(buf, s->data, (size_t)n);
    n = kernel_rt_f64_trim_ws((const uint8_t*)buf, n);
    buf[n] = 0;
    char* end = NULL;
    double v = strtod(buf, &end);
    if (end == buf) pa_raise_c("ValueError", "invalid hexadecimal floating-point string");
    return v;
}
MARK(pa_float_fromhex);

static void pilot_format_double(char* buf, size_t n, double v) {
    if (isnan(v)) {
        snprintf(buf, n, "nan");
        return;
    }
    if (isinf(v)) {
        snprintf(buf, n, v > 0 ? "inf" : "-inf");
        return;
    }
    char sci[64];
    int len = 0;
    for (int prec = 1; prec <= 17; ++prec) {
        len = snprintf(sci, sizeof sci, "%.*e", prec - 1, v);
        if (strtod(sci, NULL) == v) break;
    }
    int64_t out_n = kernel_rt_f64_fmt_assemble((const uint8_t*)sci, len,
                                               (uint8_t*)buf, (int64_t)n - 1);
    if (out_n >= (int64_t)n) out_n = (int64_t)n - 1;
    buf[out_n] = '\0';
}

PyAdamasStr* pa_str_from_f64(double v) {
    char buf[64];
    pilot_format_double(buf, sizeof buf, v);
    return str_new(buf, (int64_t)strlen(buf));
}
MARK(pa_str_from_f64);
