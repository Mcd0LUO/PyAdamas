/* Direct ABI probe for the opt-in scalar runtime, not an extra runtime unit. */
#include <inttypes.h>
#include <stdio.h>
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

int main(void) {
    int64_t a, b;
    while (scanf("%" SCNd64 " %" SCNd64, &a, &b) == 2) {
        printf("%" PRId64 " %" PRId64 " %" PRId64 " %" PRId64 " %" PRId64 " %" PRId64 "\n",
               pa_int_bit_length(a), pa_int_bit_count(a), pa_abs_i64(a),
               pa_pow_i64(a, b), pa_math_gcd(a, b), pa_math_lcm(a, b));
    }
    return ferror(stdin) || !feof(stdin);
}
