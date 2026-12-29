/* Remaining libm wrapper exports closing runtime/rt_math.c (94/94 exports). */
#include "rt_internal.h"
#include <math.h>
#include <stdint.h>
#include <string.h>

extern int64_t kernel_rt_math_result_check(uint64_t xbits, uint64_t rbits);
extern int64_t kernel_rt_math_pow_overflow(uint64_t xbits, uint64_t ybits, uint64_t rbits);
extern int64_t kernel_rt_math_acos_domain(double x);
extern int64_t kernel_rt_math_acosh_domain(double x);
extern int64_t kernel_rt_math_atanh_domain(double x);
extern int64_t kernel_rt_math_log_domain(double x);
extern int64_t kernel_rt_math_log_base_check(double x, double base);
extern int64_t kernel_rt_math_log1p_domain(double x);
extern int64_t kernel_rt_math_sqrt_domain(double x);
extern int64_t kernel_rt_math_pow_zero_neg(double x, double y);
extern int64_t kernel_rt_math_fmod_action(double x, double y);
extern int64_t kernel_rt_math_gamma_pole(double x, double x_floor);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline uint64_t mf_bits(double v) {
    uint64_t b;
    memcpy(&b, &v, sizeof b);
    return b;
}

static inline double mf_checked(double x, double result) {
    int64_t st = kernel_rt_math_result_check(mf_bits(x), mf_bits(result));
    if (st == 1) pa_raise_c("OverflowError", "math range error");
    if (st == 2) pa_raise_c("ValueError", "math domain error");
    return result;
}

double pa_math_sin(double x) { return mf_checked(x, sin(x)); }
MARK(pa_math_sin);

double pa_math_cos(double x) { return mf_checked(x, cos(x)); }
MARK(pa_math_cos);

double pa_math_tan(double x) { return mf_checked(x, tan(x)); }
MARK(pa_math_tan);

double pa_math_log(double x) {
    if (kernel_rt_math_log_domain(x)) pa_raise_c("ValueError", "math domain error");
    return log(x);
}
MARK(pa_math_log);

double pa_math_log_explicit(double x, double base) {
    int64_t st = kernel_rt_math_log_base_check(x, base);
    if (st == 1) pa_raise_c("ValueError", "math domain error");
    if (st == 2) pa_raise_c("ZeroDivisionError", "float division by zero");
    return log(x) / log(base);
}
MARK(pa_math_log_explicit);

double pa_math_log_base(double x, double base) {
    return base == 0.0 ? pa_math_log(x) : pa_math_log_explicit(x, base);
}
MARK(pa_math_log_base);

double pa_math_log_OLD(double x) { return pa_math_log(x); }
MARK(pa_math_log_OLD);

double pa_math_log2(double x) {
    if (kernel_rt_math_log_domain(x)) pa_raise_c("ValueError", "math domain error");
    return log2(x);
}
MARK(pa_math_log2);

double pa_math_log10(double x) {
    if (kernel_rt_math_log_domain(x)) pa_raise_c("ValueError", "math domain error");
    return log10(x);
}
MARK(pa_math_log10);

double pa_math_exp(double x) { return mf_checked(x, exp(x)); }
MARK(pa_math_exp);

double pa_math_pow(double x, double y) {
    if (isnan(x) || isnan(y)) return pow(x, y);
    if (kernel_rt_math_pow_zero_neg(x, y)) pa_raise_c("ValueError", "math domain error");
    double result = pow(x, y);
    if (!isfinite(y)) return result;
    return mf_checked(x, result);
}
MARK(pa_math_pow);

double pa_math_float_pow(double x, double y) {
    if (kernel_rt_math_pow_zero_neg(x, y))
        pa_raise_c("ZeroDivisionError", "0.0 cannot be raised to a negative power");
    double result = pow(x, y);
    if (kernel_rt_math_pow_overflow(mf_bits(x), mf_bits(y), mf_bits(result)))
        pa_raise_c("OverflowError", "numerical result out of range");
    return result;
}
MARK(pa_math_float_pow);

double pa_math_fmod(double x, double y) {
    int64_t act = kernel_rt_math_fmod_action(x, y);
    if (act == 1) return NAN;
    if (act == 2) pa_raise_c("ValueError", "math domain error");
    return fmod(x, y);
}
MARK(pa_math_fmod);

double pa_math_atan2(double y, double x) { return atan2(y, x); }
MARK(pa_math_atan2);

double pa_math_hypot(double x, double y) { return hypot(x, y); }
MARK(pa_math_hypot);

double pa_math_acos(double x) {
    if (kernel_rt_math_acos_domain(x)) pa_raise_c("ValueError", "math domain error");
    return acos(x);
}
MARK(pa_math_acos);

double pa_math_asin(double x) {
    if (kernel_rt_math_acos_domain(x)) pa_raise_c("ValueError", "math domain error");
    return asin(x);
}
MARK(pa_math_asin);

double pa_math_atan(double x) { return atan(x); }
MARK(pa_math_atan);

double pa_math_acosh(double x) {
    if (kernel_rt_math_acosh_domain(x)) pa_raise_c("ValueError", "math domain error");
    return acosh(x);
}
MARK(pa_math_acosh);

double pa_math_asinh(double x) { return asinh(x); }
MARK(pa_math_asinh);

double pa_math_atanh(double x) {
    if (kernel_rt_math_atanh_domain(x)) pa_raise_c("ValueError", "math domain error");
    return atanh(x);
}
MARK(pa_math_atanh);

double pa_math_cbrt(double x) { return cbrt(x); }
MARK(pa_math_cbrt);

double pa_math_cosh(double x) { return mf_checked(x, cosh(x)); }
MARK(pa_math_cosh);

double pa_math_sinh(double x) { return mf_checked(x, sinh(x)); }
MARK(pa_math_sinh);

double pa_math_tanh(double x) { return tanh(x); }
MARK(pa_math_tanh);

double pa_math_exp2(double x) { return mf_checked(x, exp2(x)); }
MARK(pa_math_exp2);

double pa_math_expm1(double x) { return mf_checked(x, expm1(x)); }
MARK(pa_math_expm1);

double pa_math_log1p(double x) {
    if (kernel_rt_math_log1p_domain(x)) pa_raise_c("ValueError", "math domain error");
    return log1p(x);
}
MARK(pa_math_log1p);

double pa_math_erf(double x) { return erf(x); }
MARK(pa_math_erf);

double pa_math_erfc(double x) { return erfc(x); }
MARK(pa_math_erfc);

double pa_math_gamma(double x) {
    if (kernel_rt_math_gamma_pole(x, floor(x))) pa_raise_c("ValueError", "math domain error");
    return tgamma(x);
}
MARK(pa_math_gamma);

double pa_math_lgamma(double x) {
    if (kernel_rt_math_gamma_pole(x, floor(x))) pa_raise_c("ValueError", "math domain error");
    return lgamma(x);
}
MARK(pa_math_lgamma);

double pa_math_sqrt(double x) {
    if (kernel_rt_math_sqrt_domain(x)) pa_raise_c("ValueError", "math domain error");
    return sqrt(x);
}
MARK(pa_math_sqrt);
