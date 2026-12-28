/* P2-08: scalar math.isclose kernel matching runtime/rt_math.c. */
#include "rt_internal.h"

extern int64_t kernel_rt_math_isclose(double a, double b, double rel_tol, double abs_tol);
extern __typeof__(pa_math_isclose) original_pa_math_isclose;
#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

int64_t pa_math_isclose(double a, double b, double rel_tol, double abs_tol) {
    int64_t r = kernel_rt_math_isclose(a, b, rel_tol, abs_tol);
    if (r < 0) pa_raise_c("ValueError", "tolerances must be non-negative");
    return r;
}
MARK(pa_math_isclose);
