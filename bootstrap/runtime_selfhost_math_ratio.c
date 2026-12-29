/* Exact integer-ratio, floor/ceil/trunc, frexp/modf/ldexp/fma/remainder/nextafter
   wrappers backed by selfhost leaf kernels (runtime/rt_math.c). */
#include "rt_internal.h"
#include <float.h>
#include <limits.h>
#include <math.h>
#include <stdint.h>
#include <string.h>

extern int64_t kernel_rt_ratio_reduce_pow2(uint64_t mag, int64_t shift,
                                           int64_t* out, int64_t cap);
extern int64_t kernel_rt_math_clamp_i32(int64_t i);
extern int64_t kernel_rt_math_f2i_status(double v);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline double mr_checked(double x, double result) {
    if (isfinite(x) && isinf(result)) pa_raise_c("OverflowError", "math range error");
    if (!isnan(x) && isnan(result)) pa_raise_c("ValueError", "math domain error");
    return result;
}

static inline int64_t mr_f2i(double v) {
    int64_t st = kernel_rt_math_f2i_status(v);
    if (st == 1) pa_raise_c("ValueError", "cannot convert float NaN to integer");
    if (st == 2) pa_raise_c("OverflowError", "cannot convert float infinity to integer");
    return (int64_t)v;
}

int64_t pa_int_as_integer_ratio(int64_t v) {
    return (int64_t)pa_tuple_new_filled(2, 0, v, 1, 0, 0);
}
MARK(pa_int_as_integer_ratio);

int64_t pa_float_as_integer_ratio(double x) {
    if (isinf(x)) pa_raise_c("OverflowError", "cannot convert Infinity to integer ratio");
    if (isnan(x)) pa_raise_c("ValueError", "cannot convert NaN to integer ratio");
    if (x == 0.0) return (int64_t)pa_tuple_new_filled(2, 0, 0, 1, 0, 0);
    int exponent = 0;
    double mantissa = frexp(fabs(x), &exponent);
    uint64_t mag = (uint64_t)ldexp(mantissa, DBL_MANT_DIG);
    int64_t out[3] = {0, 0, 0};
    int64_t st = kernel_rt_ratio_reduce_pow2(mag, (int64_t)(DBL_MANT_DIG - exponent), out, 3);
    if (st != 0) pa_raise_c("OverflowError", "as_integer_ratio: denominator out of range");
    mag = (uint64_t)out[0];
    int64_t den = out[1];
    int64_t shift = out[2];
    uint64_t limit = (uint64_t)INT64_MAX + (x < 0.0);
    if (shift < 0) {
        if (shift <= -64 || mag > (limit >> -shift))
            pa_raise_c("OverflowError", "as_integer_ratio: numerator out of range");
        mag <<= -shift;
    }
    int64_t num = x < 0.0 ? (int64_t)(0ULL - mag) : (int64_t)mag;
    return (int64_t)pa_tuple_new_filled(2, 0, num, den, 0, 0);
}
MARK(pa_float_as_integer_ratio);

int64_t pa_math_floor(double x) { return mr_f2i(floor(x)); }
MARK(pa_math_floor);

int64_t pa_math_ceil(double x) { return mr_f2i(ceil(x)); }
MARK(pa_math_ceil);

int64_t pa_math_trunc(double x) { return mr_f2i(trunc(x)); }
MARK(pa_math_trunc);

double pa_math_nextafter(double x, double y) { return nextafter(x, y); }
MARK(pa_math_nextafter);

double pa_math_remainder(double x, double y) {
    if (isnan(x) || isnan(y)) return NAN;
    if (y == 0.0 || isinf(x)) pa_raise_c("ValueError", "math domain error");
    return remainder(x, y);
}
MARK(pa_math_remainder);

double pa_math_ldexp(double x, int64_t i) {
    return mr_checked(x, ldexp(x, (int)kernel_rt_math_clamp_i32(i)));
}
MARK(pa_math_ldexp);

double pa_math_fma(double x, double y, double z) { return fma(x, y, z); }
MARK(pa_math_fma);

static inline void mr_push_f64(PyAdamasList* l, double v) {
    int64_t bits;
    memcpy(&bits, &v, sizeof bits);
    pa_list_append(l, bits, 0);
}

PyAdamasList* pa_math_frexp(double x) {
    int e = 0;
    double m = frexp(x, &e);
    PyAdamasList* l = pa_list_new(2, 0);
    mr_push_f64(l, m);
    pa_list_append(l, (int64_t)e, 0);
    return l;
}
MARK(pa_math_frexp);

PyAdamasList* pa_math_modf(double x) {
    double ip = 0.0;
    double fp = modf(x, &ip);
    PyAdamasList* l = pa_list_new(2, 0);
    mr_push_f64(l, fp);
    mr_push_f64(l, ip);
    return l;
}
MARK(pa_math_modf);
