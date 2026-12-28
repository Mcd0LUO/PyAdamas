/* The compiler emits scalar leaves; keep unwinding and exception messages in C. */
#include "rt_internal.h"

extern int64_t kernel_rt_factorial(int64_t);
extern int64_t kernel_rt_isqrt(int64_t);

int64_t pa_math_factorial(int64_t n) {
    if (n < 0) pa_raise_c("ValueError", "factorial() not defined for negative values");
    return kernel_rt_factorial(n);
}

int64_t pa_math_isqrt(int64_t n) {
    if (n < 0) pa_raise_c("ValueError", "isqrt() argument must be nonnegative");
    return kernel_rt_isqrt(n);
}

/* These markers become local after linking the pilot. */
extern __typeof__(pa_math_factorial) pilot_rt_factorial __attribute__((alias("pa_math_factorial")));
extern __typeof__(pa_math_isqrt) pilot_rt_isqrt __attribute__((alias("pa_math_isqrt")));
