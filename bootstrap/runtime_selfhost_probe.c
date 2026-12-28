/* Direct ABI probe for the opt-in scalar runtime, not an extra runtime unit. */
#include <inttypes.h>
#include <stdio.h>
#include "rt_internal.h"

typedef int64_t (*int_kernel)(int64_t);
#define CHECK_KERNEL(fn) _Static_assert(_Generic(&(fn), int_kernel: 1, default: 0), #fn)
CHECK_KERNEL(pa_int_bit_length);
CHECK_KERNEL(pa_int_bit_count);

int main(void) {
    int64_t value;
    while (scanf("%" SCNd64, &value) == 1) {
        printf("%" PRId64 " %" PRId64 "\n", pa_int_bit_length(value), pa_int_bit_count(value));
    }
    return ferror(stdin) || !feof(stdin);
}
