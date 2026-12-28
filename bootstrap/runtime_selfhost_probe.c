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
_Static_assert(_Generic(&str_cp_encode, int (*)(uint32_t, char*): 1, default: 0), "str_cp_encode");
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
    if (argc == 3 && !strcmp(argv[1], "--text")) {
        long page = sysconf(_SC_PAGESIZE);
        if (page <= 0) return 2;
        char* region = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (region == MAP_FAILED) return 2;
        char* a = region + page;
        char* b = region + 3 * page;
        if (mprotect(a, page, PROT_READ | PROT_WRITE) || mprotect(b, page, PROT_READ | PROT_WRITE)) return 2;
        for (long i = 0; i < page; ++i) a[i] = b[i] = (char)((i % 8) * 43);
        if (mprotect(a, page, PROT_READ) || mprotect(b, page, PROT_READ)) return 2;
        PyAdamasFrame* saved = pa_frame_top;
        int n, m, edge, from, end;
        while (scanf("%d%d%d%d%d", &n, &m, &edge, &from, &end) == 5) {
            if (n < 0 || n > page || m < 0 || m > page) return 3;
            PyAdamasStr x = {n, n, 0, a + ((edge & 1) ? page - n : 0)};
            PyAdamasStr y = {m, m, 0, b + ((edge & 2) ? page - m : 0)};
            printf("%" PRId64 " %" PRId64, pa_str_eq(&x, &y), pa_str_cmp(&x, &y));
            for (int op = 12; op <= 16; ++op)
                printf(" %" PRId64, pa_bytes_method(&x, op, (int64_t)(uintptr_t)&y, from, end));
            printf(" %" PRId64 "\n", pa_bytes_method(&x, 34, 0, 0, 0));
            if (pa_frame_top != saved) return 4;
        }
        if (munmap(region, 5 * page)) return 2;
        FILE* oracle = fopen(argv[2], "rb");
        if (!oracle) return 9;
        for (uint32_t cp = 0; cp <= 0x10ffff; ++cp) {
            if (cp >= 0xd800 && cp <= 0xdfff) continue;
            char buf[5] = {1, 1, 1, 1, 1}, expected[4];
            int width = str_cp_encode(cp, buf);
            if (width < 1 || width > 4 || buf[width] != 1) return 5;
            if (fread(expected, 1, (size_t)width, oracle) != (size_t)width ||
                memcmp(buf, expected, (size_t)width)) return 10;
            PyAdamasStr ch = {1, width, 0, buf};
            if (pa_ord(&ch) != cp || pa_frame_top != saved) return 6;
        }
        if (fgetc(oracle) != EOF || ferror(oracle) || fclose(oracle)) return 11;
        PyAdamasStr sample = {4, 4, 0, "aB12"};
        if (!pa_str_method(&sample, 28, 0, 0, 0)) return 7;
        PyAdamasStr* part = pa_str_slice(&sample, 0, 4, 2);
        PyAdamasStr* joined = pa_str_concat(&sample, part);
        if (joined->len != 6 || joined->pub != 6 || memcmp(joined->data, "aB12a1", 7)) return 8;
        PyAdamasStr* binary = pa_bytes_concat(&sample, part);
        PyAdamasStr* reversed = pa_bytes_slice(binary, INT64_MIN, INT64_MIN, -1);
        PyAdamasStr* hex = pa_bytes_hex(reversed);
        if (hex->len != 12 || memcmp(hex->data, "316132314261", 13)) return 12;
        pa_rc_dec(hex);
        pa_rc_dec(reversed);
        pa_rc_dec(binary);
        pa_rc_dec(joined);
        pa_rc_dec(part);
        /* Identity on a no-op strip transfers an extra reference, not a borrow. */
        PyAdamasStr* unchanged = str_new_ascii("aB12", 4);
        for (int binary_op = 0; binary_op <= 1; ++binary_op) {
            int64_t value = binary_op ? pa_bytes_method(unchanged, 2, 0, 0, 0)
                                      : pa_str_method(unchanged, 2, 0, 0, 0);
            if ((PyAdamasStr*)(uintptr_t)value != unchanged ||
                ((PyAdamasRc*)unchanged - 1)->rc != 2) return 13;
            pa_rc_dec((void*)(uintptr_t)value);
        }
        pa_rc_dec(unchanged);
        /* A split owns each field; a singleton join must survive list release. */
        PyAdamasStr blank = {0, 0, 0, ""};
        PyAdamasStr sep = {1, 1, 0, ":"};
        PyAdamasStr src = {6, 6, 0, ":a::b:"};
        for (int bytes = 0; bytes <= 1; ++bytes) {
            __typeof__(&pa_str_method) method = bytes ? pa_bytes_method : pa_str_method;
            int64_t mark = pa_rc_mark();
            PyAdamasList* fields = (PyAdamasList*)(uintptr_t)method(&src, 9, (int64_t)(uintptr_t)&sep, -1, 0);
            if (fields->len != 5 || fields->elem_kind != 1) return 14;
            PyAdamasStr* back = (PyAdamasStr*)(uintptr_t)method(&sep, 10, (int64_t)(uintptr_t)fields, 0, 0);
            pa_rc_dec(fields);
            if (back->len != 6 || memcmp(back->data, src.data, 6)) return 15;
            pa_rc_dec(back);
            fields = (PyAdamasList*)(uintptr_t)method(&src, 9, (int64_t)(uintptr_t)&sep, 0, 0);
            if (fields->len != 1) return 16;
            back = (PyAdamasStr*)(uintptr_t)method(&blank, 10, (int64_t)(uintptr_t)fields, 0, 0);
            if ((int64_t)(uintptr_t)back != fields->data[0] || ((PyAdamasRc*)back - 1)->rc != 2) return 17;
            pa_rc_dec(fields);
            if (pa_rc_mark() != mark + 2 || pa_frame_top != saved) return 19;
            pa_rc_cleanup(mark);
            if (((PyAdamasRc*)back - 1)->rc != 1 || back->len != 6 || memcmp(back->data, src.data, 6)) return 18;
            pa_rc_dec(back);
            if (pa_rc_mark() != mark || pa_frame_top != saved) return 20;
        }
        return ferror(stdin) || !feof(stdin);
    }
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
    /* List scans and scalar reversed copies keep the public entry contract. */
    PyAdamasList* ints = pa_list_new(4, 0);
    pa_gc_pin(ints);
    pa_list_append(ints, 7, 0);
    pa_list_append(ints, -2, 0);
    pa_list_append(ints, 7, 0);
    if (!pa_list_contains_i64(ints, 7) || pa_list_contains_i64(ints, 1)) return 21;
    if (pa_list_count(ints, 7, 0) != 2 || pa_list_count(ints, 1, 0) != 0) return 22;
    if (pa_list_index(ints, 7, 0, 0, 3) != 0 || pa_list_index(ints, 7, 0, 1, 3) != 2) return 23;
    PyAdamasList* rev = pa_list_reversed(ints);
    if (rev->len != 3 || rev->elem_kind != 0 || rev->data[0] != 7 || rev->data[1] != -2 ||
        rev->data[2] != 7) return 24;
    pa_rc_dec(rev);
    pa_gc_unpin(ints);
    pa_rc_dec(ints);
    /* IEEE binary64 equality from raw words: signed zero matches, NaN never does. */
    double zero = 0.0, neg_zero = -0.0, one = 1.5;
    uint64_t nan_bits = UINT64_C(0x7ff8000000000001);
    double nan;
    memcpy(&nan, &nan_bits, sizeof nan);
    PyAdamasList* words = pa_list_new(10, 0);
    pa_gc_pin(words);
    pa_list_append(words, (int64_t)bits(zero), 0);
    pa_list_append(words, (int64_t)bits(neg_zero), 0);
    pa_list_append(words, (int64_t)bits(one), 0);
    pa_list_append(words, (int64_t)bits(nan), 0);
    for (int i = 4; i < 10; ++i) pa_list_append(words, (int64_t)bits(one), 0);
    if (!pa_list_contains_f64(words, zero) || !pa_list_contains_f64(words, neg_zero) ||
        !pa_list_contains_f64(words, one) || pa_list_contains_f64(words, -1.5) ||
        pa_list_contains_f64(words, nan)) return 25;
    pa_gc_unpin(words);
    pa_rc_dec(words);
    /* Range queries use start, stop, step and the cached length. */
    PyAdamasRange* rng = pa_range_new(1, 10, 2);
    if (!rng) return 26;
    pa_gc_pin(rng);
    if (!pa_range_contains(rng, 5) || pa_range_contains(rng, 4) ||
        pa_range_sum_i64(rng, 3) != 28 || !pa_range_any(rng) || !pa_range_all(rng)) return 27;
    pa_gc_unpin(rng);
    pa_rc_dec(rng);
    rng = pa_range_new(0, 0, 1);
    if (!rng) return 26;
    pa_gc_pin(rng);
    if (pa_range_contains(rng, 0) || pa_range_sum_i64(rng, 5) != 5 ||
        pa_range_any(rng) || !pa_range_all(rng)) return 28;
    pa_gc_unpin(rng);
    pa_rc_dec(rng);
    rng = pa_range_new(5, 0, -2);
    if (!rng) return 26;
    pa_gc_pin(rng);
    if (!pa_range_contains(rng, 1) || pa_range_contains(rng, 2) ||
        pa_range_sum_i64(rng, 0) != 9 || !pa_range_any(rng) || !pa_range_all(rng)) return 29;
    pa_gc_unpin(rng);
    pa_rc_dec(rng);
    /* Larger containers cross the kernel threshold; small ones keep C loops. */
    PyAdamasList* many = pa_list_new(16, 0);
    pa_gc_pin(many);
    for (int i = 0; i < 16; ++i) pa_list_append(many, i % 3 == 0 ? 7 : -1, 0);
    if (!pa_list_contains_i64(many, 7) || pa_list_contains_i64(many, 0)) return 30;
    if (pa_list_count(many, 7, 0) != 6 || pa_list_count(many, -1, 0) != 10) return 31;
    if (pa_list_index(many, 7, 0, 1, 16) != 3 || pa_list_index(many, 7, 0, 13, 16) != 15) return 32;
    PyAdamasList* vrev = pa_list_reversed(many);
    if (vrev->len != 16 || vrev->data[0] != 7 || vrev->data[1] != -1 || vrev->data[15] != 7) return 33;
    pa_rc_dec(vrev);
    pa_gc_unpin(many);
    pa_rc_dec(many);
    rng = pa_range_new(1, 100, 2);
    if (!rng) return 26;
    pa_gc_pin(rng);
    if (!pa_range_contains(rng, 99) || pa_range_contains(rng, 100) ||
        pa_range_sum_i64(rng, 5) != 2505 || !pa_range_any(rng) || !pa_range_all(rng)) return 34;
    pa_gc_unpin(rng);
    pa_rc_dec(rng);
    /* Reductions: small inputs keep C loops; the large list and range cross the kernel threshold. */
    PyAdamasList* red = pa_list_new(16, 0);
    if (!red) return 44;
    pa_gc_pin(red);
    static const int64_t red_values[16] = {
        7, -3, 12, 0, 5, 5, -9, 8, 1, 100, -50, 4, 4, 2, 0, -1
    };
    for (int i = 0; i < 16; ++i) pa_list_append(red, red_values[i], 0);
    if (pa_list_sum_i64(red, 10) != 95) return 35;
    if (pa_list_min_i64(red) != -50) return 36;
    if (pa_list_max_i64(red) != 100) return 37;
    pa_list_reverse(red);
    if (red->len != 16 || red->data[0] != -1 || red->data[1] != 0 || red->data[15] != 7) return 38;
    pa_gc_unpin(red);
    pa_rc_dec(red);
    /* Neumaier compensation recovers both units lost in the 1e16 cancellation. */
    PyAdamasList* floats = pa_list_new(12, 0);
    if (!floats) return 44;
    pa_gc_pin(floats);
    static const double float_values[10] = {
        1e16, 1.0, -1e16, 1.0, 0.5, 0.5, -0.25, 0.25, 2.0, -2.0
    };
    for (int i = 0; i < 10; ++i) pa_list_append(floats, (int64_t)bits(float_values[i]), 0);
    if (bits(pa_list_sum_f64(floats, 0.0)) != bits(3.0)) return 39;
    pa_gc_unpin(floats);
    pa_rc_dec(floats);
    /* Empty lists keep the native fast paths and return the accumulator. */
    PyAdamasList* empty = pa_list_new(0, 0);
    if (!empty) return 44;
    pa_gc_pin(empty);
    if (pa_list_sum_i64(empty, 42) != 42) return 40;
    if (bits(pa_list_sum_f64(empty, 1.25)) != bits(1.25)) return 41;
    pa_gc_unpin(empty);
    pa_rc_dec(empty);
    /* Range float sums preserve left-to-right addition with the cached length. */
    rng = pa_range_new(1, 100, 2);
    if (!rng) return 26;
    pa_gc_pin(rng);
    if (bits(pa_range_sum_f64(rng, 0.5)) != bits(2500.5)) return 42;
    pa_gc_unpin(rng);
    pa_rc_dec(rng);
    rng = pa_range_new(0, 0, 1);
    if (!rng) return 26;
    pa_gc_pin(rng);
    if (bits(pa_range_sum_f64(rng, 5.25)) != bits(5.25)) return 43;
    pa_gc_unpin(rng);
    pa_rc_dec(rng);
    /* Decimal/base formatting and integer rounding preserve the public ABI. */
    char numbuf[32];
    if (pa_i64_to_buf(numbuf, INT64_MIN) != 20 ||
        memcmp(numbuf, "-9223372036854775808", 20)) return 45;
    if (pa_u64_to_buf(numbuf, UINT64_MAX) != 20 ||
        memcmp(numbuf, "18446744073709551615", 20)) return 46;
    if (pa_round_i64(15, -1) != 20 || pa_round_i64(25, -1) != 20 ||
        pa_round_i64(-15, -1) != -20 || pa_round_i64(150, -2) != 200 ||
        pa_round_i64(INT64_MAX, -2) != 9223372036854775800LL ||
        pa_round_i64(INT64_MIN, -20) != 0 ||
        pa_round_i64(INT64_MIN, -19) != 8446744073709551616LL) return 47;
    PyAdamasStr* text = pa_str_from_i64(-1234567890123456789LL);
    if (text->len != 20 || text->pub != 20 ||
        memcmp(text->data, "-1234567890123456789", 20)) return 48;
    pa_rc_dec(text);
    text = pa_str_from_u64(UINT64_MAX);
    if (text->len != 20 || text->pub != 20 ||
        memcmp(text->data, "18446744073709551615", 20)) return 49;
    pa_rc_dec(text);
    text = pa_int_to_base(-255, 16);
    if (text->len != 5 || memcmp(text->data, "-0xff", 5)) return 50;
    pa_rc_dec(text);
    text = pa_int_to_base(INT64_MIN, 2);
    if (text->len != 67 ||
        memcmp(text->data, "-0b1000000000000000000000000000000000000000000000000000000000000000", 67))
        return 51;
    pa_rc_dec(text);
    text = pa_uint_to_base(UINT64_MAX, 16);
    if (text->len != 18 || memcmp(text->data, "0xffffffffffffffff", 18)) return 52;
    pa_rc_dec(text);
    PyAdamasStr* prefix = str_new_ascii("v=", 2);
    text = pa_str_concat_i64(prefix, -12345);
    if (text->len != 8 || text->pub != 8 || memcmp(text->data, "v=-12345", 8)) return 53;
    pa_rc_dec(text);
    pa_rc_dec(prefix);
    return ferror(stdin) || !feof(stdin);
}
