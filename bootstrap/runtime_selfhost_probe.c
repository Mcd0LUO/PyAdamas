/* Direct ABI probe for the opt-in scalar runtime, not an extra runtime unit. */
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include "rt_internal.h"

typedef int64_t (*int_kernel)(int64_t);
#define CHECK_KERNEL(fn) _Static_assert(_Generic(&(fn), int_kernel: 1, default: 0), #fn)
CHECK_KERNEL(pa_int_bit_length);
CHECK_KERNEL(pa_int_bit_count);
CHECK_KERNEL(pa_abs_i64);
typedef int64_t (*binary_kernel)(int64_t, int64_t);
#define CHECK_BINARY(fn) _Static_assert(_Generic(&(fn), binary_kernel: 1, default: 0), #fn)
CHECK_BINARY(pa_pow_i64);
CHECK_BINARY(pa_math_gcd);
CHECK_BINARY(pa_math_lcm);
CHECK_KERNEL(pa_math_isqrt);
CHECK_KERNEL(pa_math_factorial);
typedef double (*scale_kernel)(double);
typedef int64_t (*predicate_kernel)(double);
#define CHECK_FLOAT(fn, type) _Static_assert(_Generic(&(fn), type: 1, default: 0), #fn)
CHECK_FLOAT(pa_math_degrees, scale_kernel);
CHECK_FLOAT(pa_math_radians, scale_kernel);
CHECK_FLOAT(pa_math_isnan, predicate_kernel);
CHECK_FLOAT(pa_math_isinf, predicate_kernel);
CHECK_FLOAT(pa_math_isfinite, predicate_kernel);

static uint64_t bits(double x) {
    uint64_t word;
    memcpy(&word, &x, sizeof word);
    return word;
}

int main(void) {
    int64_t a, b, n;
    uint64_t word;
    while (scanf("%" SCNd64 " %" SCNd64 " %" SCNd64 " %" SCNx64, &a, &b, &n, &word) == 4) {
        double x;
        memcpy(&x, &word, sizeof x);
        printf("%" PRId64 " %" PRId64 " %" PRId64 " %" PRId64 " %" PRId64 " %" PRId64 " ",
               pa_int_bit_length(a), pa_int_bit_count(a), pa_abs_i64(a),
               pa_pow_i64(a, b), pa_math_gcd(a, b), pa_math_lcm(a, b));
        printf("%" PRId64 " %" PRId64 " %" PRId64 " %" PRId64 " %" PRId64 " %016" PRIx64 " %016" PRIx64 "\n",
               pa_math_factorial(n), pa_math_isqrt(n), pa_math_isnan(x), pa_math_isinf(x),
               pa_math_isfinite(x), bits(pa_math_degrees(x)), bits(pa_math_radians(x)));
    }
    return ferror(stdin) || !feof(stdin);
}
