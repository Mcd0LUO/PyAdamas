/* Extended math helpers and bytes indexing backed by selfhost leaf kernels. */
#include "rt_internal.h"
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern int64_t kernel_rt_math_comb(int64_t n, int64_t k);
extern int64_t kernel_rt_math_perm(int64_t n, int64_t k);
extern int64_t kernel_rt_math_prod_i64(const int64_t* data, int64_t n);
extern int64_t kernel_rt_math_sumprod_i64(const int64_t* a, const int64_t* b, int64_t n);
extern double kernel_rt_math_dist_sq(const double* a, const double* b, int64_t n);
extern int64_t kernel_rt_math_fsum_add(double* partials, int64_t m, double x);
extern double kernel_rt_math_fsum_finalize(double* partials, int64_t m);
extern double kernel_rt_math_floor_div_adj(double x, double y, double rem);
extern int64_t kernel_rt_bytes_at_norm(int64_t n, int64_t i);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

double pa_math_floor_div(double x, double y) {
    if (y == 0.0) pa_raise_c("ZeroDivisionError", "float floor division by zero");
    double rem = fmod(x, y);
    double q = kernel_rt_math_floor_div_adj(x, y, rem);
    if (q == 0.0) return copysign(0.0, x / y);
    double integral = floor(q);
    return q - integral > 0.5 ? integral + 1.0 : integral;
}
MARK(pa_math_floor_div);

double pa_math_float_mod(double x, double y) {
    if (y == 0.0) pa_raise_c("ZeroDivisionError", "float modulo");
    double rem = fmod(x, y);
    if (rem == 0.0) return copysign(0.0, y);
    return (rem < 0.0) != (y < 0.0) ? rem + y : rem;
}
MARK(pa_math_float_mod);

double pa_math_fabs(double x) { return fabs(x); }
MARK(pa_math_fabs);

int64_t pa_float_is_integer(double x) {
    return (isfinite(x) && x == trunc(x)) ? 1 : 0;
}
MARK(pa_float_is_integer);

double pa_math_copysign(double x, double y) { return copysign(x, y); }
MARK(pa_math_copysign);

double pa_math_ulp(double x) {
    if (isnan(x)) return x;
    if (isinf(x)) return fabs(x);
    if (x == 0.0) return nextafter(0.0, 1.0);
    double mag = fabs(x);
    double up = nextafter(mag, INFINITY);
    return isinf(up) ? mag - nextafter(mag, 0.0) : up - mag;
}
MARK(pa_math_ulp);

double pa_math_fsum(PyAdamasList* l) {
    if (!l || l->len == 0) return 0.0;
    int64_t n = l->len;
    double* p = (double*)malloc(sizeof(double) * (size_t)n);
    if (!p) panic_c("out of memory");
    int64_t m = 0;
    double special = 0.0;
    int infinities = 0;
    for (int64_t k = 0; k < n; ++k) {
        double x;
        memcpy(&x, &l->data[k], sizeof x);
        if (!isfinite(x)) {
            if (isinf(x)) infinities |= signbit(x) ? 1 : 2;
            special += x;
            m = 0;
            continue;
        }
        int64_t next_m = kernel_rt_math_fsum_add(p, m, x);
        if (next_m < 0) {
            free(p);
            pa_raise_c("OverflowError", "intermediate overflow in fsum");
        }
        m = next_m;
    }
    if (!isfinite(special)) {
        free(p);
        if (infinities == 3) pa_raise_c("ValueError", "-inf + inf in fsum");
        return special;
    }
    double hi = kernel_rt_math_fsum_finalize(p, m);
    free(p);
    return hi;
}
MARK(pa_math_fsum);

int64_t pa_math_comb(int64_t n, int64_t k) {
    if (n < 0 || k < 0) pa_raise_c("ValueError", "comb() arguments must be nonnegative");
    return kernel_rt_math_comb(n, k);
}
MARK(pa_math_comb);

int64_t pa_math_perm(int64_t n, int64_t k) {
    if (n < 0 || k < 0) pa_raise_c("ValueError", "perm() arguments must be nonnegative");
    return kernel_rt_math_perm(n, k);
}
MARK(pa_math_perm);

int64_t pa_math_prod(PyAdamasList* l) {
    if (!l) return 1;
    return kernel_rt_math_prod_i64(l->data, l->len);
}
MARK(pa_math_prod);

int64_t pa_math_sumprod(PyAdamasList* a, PyAdamasList* b) {
    if (!a || !b) return 0;
    if (a->len != b->len)
        pa_raise_c("ValueError", "sumprod() inputs must have the same length");
    return kernel_rt_math_sumprod_i64(a->data, b->data, a->len);
}
MARK(pa_math_sumprod);

double pa_math_dist(PyAdamasList* a, PyAdamasList* b) {
    if (!a || !b) return 0.0;
    if (a->len != b->len)
        pa_raise_c("ValueError", "dist() requires two points of the same dimension");
    return sqrt(kernel_rt_math_dist_sq((const double*)a->data,
                                       (const double*)b->data, a->len));
}
MARK(pa_math_dist);

int64_t pa_bytes_at(PyAdamasStr* s, int64_t i) {
    if (!s) return 0;
    int64_t idx = kernel_rt_bytes_at_norm(s->len, i);
    if (idx < 0) pa_raise_c("IndexError", "bytes index out of range");
    return (unsigned char)s->data[idx];
}
MARK(pa_bytes_at);

void pa_int_from_f64_check(double v) {
    if (isnan(v)) pa_raise_c("ValueError", "cannot convert float NaN to integer");
    if (isinf(v)) pa_raise_c("OverflowError", "cannot convert float infinity to integer");
    pa_raise_c("OverflowError", "integer conversion overflow: value out of int64 range");
}
MARK(pa_int_from_f64_check);
