/* Remaining complex wrappers closing runtime/rt_complex.c (13/13 exports). */
#include "rt_internal.h"
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

extern int64_t kernel_rt_complex_fmt_mode(int64_t re_zero_pos, int64_t im_neg);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

PyAdamasComplex* pa_complex_new(double re, double im) {
    PyAdamasComplex* c = (PyAdamasComplex*)rc_alloc((int64_t)sizeof(PyAdamasComplex), NULL, NULL,
                                                    PYADAMAS_RC_OBJ_COMPLEX);
    c->magic = PYADAMAS_COMPLEX_MAGIC;
    c->re = re;
    c->im = im;
    return c;
}
MARK(pa_complex_new);

double pa_complex_real(PyAdamasComplex* a) { return a ? a->re : 0.0; }
MARK(pa_complex_real);

double pa_complex_imag(PyAdamasComplex* a) { return a ? a->im : 0.0; }
MARK(pa_complex_imag);

double pa_complex_abs(PyAdamasComplex* a) { return hypot(a->re, a->im); }
MARK(pa_complex_abs);

static void cf_part(char* buf, size_t n, double v) {
    if (v == 0.0 && signbit(v)) {
        snprintf(buf, n, "-0");
        return;
    }
    if (v == (double)(int64_t)v && v > -1e15 && v < 1e15)
        snprintf(buf, n, "%lld", (long long)v);
    else
        format_double(buf, n, v);
}

PyAdamasStr* pa_complex_str(PyAdamasComplex* a) {
    char re[64], im[64], buf[160];
    cf_part(re, sizeof re, a->re);
    cf_part(im, sizeof im, a->im);
    int64_t re_zp = (a->re == 0.0 && !signbit(a->re)) ? 1 : 0;
    int64_t im_neg = (signbit(a->im) && !isnan(a->im)) ? 1 : 0;
    int64_t mode = kernel_rt_complex_fmt_mode(re_zp, im_neg);
    if (mode == 0) snprintf(buf, sizeof buf, "%sj", im);
    else if (mode == 1) snprintf(buf, sizeof buf, "(%s%sj)", re, im);
    else snprintf(buf, sizeof buf, "(%s+%sj)", re, im);
    return str_new(buf, (int64_t)strlen(buf));
}
MARK(pa_complex_str);
