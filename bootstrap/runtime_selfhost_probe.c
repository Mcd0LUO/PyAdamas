/* Direct ABI probe for the opt-in scalar runtime, not an extra runtime unit. */
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include "rt_internal.h"

typedef int64_t (*int_kernel)(int64_t);
#define CHECK_KERNEL(fn) _Static_assert(_Generic(&(fn), int_kernel: 1, default: 0), #fn)
CHECK_KERNEL(pa_int_bit_length);
CHECK_KERNEL(pa_int_bit_count);
CHECK_KERNEL(pa_abs_i64);
typedef int64_t (*binary_kernel)(int64_t, int64_t);
#define CHECK_BINARY(fn) _Static_assert(_Generic(&(fn), binary_kernel: 1, default: 0), #fn)
CHECK_BINARY(pa_hash_value);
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

int main(int argc, char** argv) {
    if (argc == 2 && !strcmp(argv[1], "--hash")) {
        /* Reject even a single access beyond either edge, or writes to data. */
        long page = sysconf(_SC_PAGESIZE);
        if (page <= 0) return 2;
        char* region = mmap(NULL, 3 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (region == MAP_FAILED) return 2;
        char* bytes = region + page;
        if (mprotect(bytes, page, PROT_READ | PROT_WRITE)) return 2;
        for (long i = 0; i < page; ++i) bytes[i] = (char)(i * 197 + 13);
        if (mprotect(bytes, page, PROT_READ)) return 2;
        struct { PyAdamasRc header; PyAdamasStr value; } obj = {0};
        int64_t ref = (int64_t)(uintptr_t)&obj.value;
        PyAdamasFrame* saved = pa_frame_top;
        int n, edge;
        while (scanf("%d%d", &n, &edge) == 2) {
            if (n < 0 || n > page) return 3;
            obj.value.data = n ? bytes + (edge ? page - n : 0) : NULL;
            obj.value.len = n;
            obj.value.chash = 0;
            obj.header.rc = PYADAMAS_RC_IMMORTAL;
            int64_t hash = pa_hash_value(1, ref);
            if (!hash || obj.value.chash != 0) return 4;
            obj.header.rc = 1;
            if (pa_hash_value(1, ref) != hash || obj.value.chash != hash) return 5;
            obj.value.data = region;  /* A cached lookup must not read the payload. */
            if (pa_hash_value(1, ref) != hash || pa_frame_top != saved) return 6;
            printf("%" PRId64 "\n", hash);
        }
        if (munmap(region, 3 * page)) return 2;
        return ferror(stdin) || !feof(stdin);
    }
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
