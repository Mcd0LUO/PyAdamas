/* Test only: the driver globalizes the private writers in a disposable copy. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_kmp(Bytes, int64_t, Bytes, int64_t, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_run_end(Bytes, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_replace(Bytes, int64_t, Bytes, int64_t, Bytes, int64_t,
                                 int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_case(Bytes, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_trim(Bytes, int64_t, Bytes, int64_t, int64_t);
extern int64_t kernel_rt_concat(Bytes, int64_t, Bytes, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_slice(Bytes, int64_t, int64_t, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_bytes_slice(Bytes, int64_t, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_hex(Bytes, int64_t, uint8_t*, int64_t);
typedef const int64_t* Words;
extern int64_t kernel_rt_contains_i64(Words, int64_t, int64_t);
extern int64_t kernel_rt_contains_f64(Words, int64_t, int64_t);
extern int64_t kernel_rt_list_index(Words, int64_t, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_list_count(Words, int64_t, int64_t);
extern int64_t kernel_rt_reverse_words(Words, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_range_contains(int64_t, int64_t, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_range_sum(int64_t, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_range_any(int64_t, int64_t, int64_t);
extern int64_t kernel_rt_range_all(int64_t, int64_t, int64_t);
typedef const double* Floats;
extern int64_t kernel_rt_sum_i64(Words, int64_t, int64_t);
extern double kernel_rt_sum_f64(Floats, int64_t, double);
extern int64_t kernel_rt_min_i64(Words, int64_t);
extern int64_t kernel_rt_max_i64(Words, int64_t);
extern int64_t kernel_rt_reverse_inplace(int64_t*, int64_t);
extern double kernel_rt_range_sum_f64(int64_t, int64_t, int64_t, double);
extern int64_t kernel_rt_u64_dec(uint64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_u64_base(uint64_t, int64_t, uint8_t*, int64_t);
extern uint64_t kernel_rt_round_mag(uint64_t, int64_t);

static uint64_t fbits(double x) {
    uint64_t word;
    memcpy(&word, &x, sizeof word);
    return word;
}

static double ref_sum_f64(const double* d, int64_t n, double start) {
    double f = start, c = 0.0;
    for (int64_t i = 0; i < n; ++i) {
        double x = d[i];
        double t = f + x;
        double af = f < 0.0 ? -f : f;
        double ax = x < 0.0 ? -x : x;
        if (af >= ax) c += (f - t) + x;
        else c += (x - t) + f;
        f = t;
    }
    return c != 0.0 && c <= 1.7976931348623157e308 && c >= -1.7976931348623157e308 ? f + c : f;
}

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* input = mem + page;
    uint8_t* output = mem + 3 * page;
    if (mprotect(input, page, PROT_READ | PROT_WRITE) ||
        mprotect(output, page, PROT_READ | PROT_WRITE)) return 2;
    for (long i = 0; i < page; ++i) input[i] = (uint8_t)(197 * i + 13);
    if (mprotect(input, page, PROT_READ)) return 2;
    const char* digits = "0123456789abcdef";
    unsigned long cases = 0;
    for (int edge = 0; edge < 4; ++edge) {
        for (long n = 0; n <= page; n += (n < 128 ? 1 : 64)) {
            Bytes src = input + ((edge & 1) ? page - n : 0);
            uint8_t* dst = output + ((edge & 2) ? page - n : 0);
            long split = n / 3;
            memset(output, 0xa5, page);
            if (kernel_rt_concat(src, split, src + split, n - split, dst, n) != n ||
                memcmp(src, dst, n)) return 3;
            if (n && kernel_rt_concat(src, split, src + split, n - split, dst, n - 1) != -1) return 4;
            if (kernel_rt_bytes_slice(src, n, n - 1, -1, dst, n) != n) return 5;
            for (long i = 0; i < n; ++i) if (dst[i] != src[n - i - 1]) return 6;
            if (n <= page / 2) {
                uint8_t* hex = output + ((edge & 2) ? page - 2 * n : 0);
                if (kernel_rt_hex(src, n, hex, 2 * n) != 2 * n) return 7;
                for (long i = 0; i < n; ++i) {
                    if (hex[2*i] != digits[src[i] >> 4] || hex[2*i+1] != digits[src[i] & 15]) return 8;
                }
                if (n && kernel_rt_hex(src, n, hex, 2 * n - 1) != -1) return 9;
            }
            if (kernel_rt_case(src, n, 0, dst, n) != n) return 16;
            for (long i = 0; i < n; ++i) {
                int x = src[i];
                if (dst[i] != (x >= 97 && x <= 122 ? x - 32 : x)) return 17;
            }
            if (n && kernel_rt_case(src, n, 1, dst, n - 1) != -1) return 18;
            if (kernel_rt_trim(src, n, src, 0, 0) != 0) return 19;
            for (int side = 0; side < 2; ++side) {
                if (kernel_rt_trim(src, n, src, n < 256 ? n : 256, side) != n) return 20;
                long skipped = 0;
                while (skipped < n) {
                    int c = src[side ? n - skipped - 1 : skipped];
                    if (c != 32 && (c < 9 || c > 13)) break;
                    ++skipped;
                }
                if (kernel_rt_trim(src, n, NULL, -1, side) != skipped) return 21;
            }
            ++cases;
        }
    }
    /* One, two, three and four byte code points; no sentinel in the capacity. */
    static const uint8_t text[] = "Aß界🙂";
    static const uint8_t reverse[] = "🙂界ßA";
    int64_t size = sizeof(text) - 1;
    for (int edge = 0; edge < 2; ++edge) {
        for (int64_t cap = 0; cap <= size; ++cap) {
            uint8_t* dst = output + (edge ? page - cap : 0);
            memset(output, 0xa5, page);
            int64_t n = kernel_rt_slice(text, size, size - 4, -1, 4, dst, cap);
            if (cap < size ? n != -1 : (n != size || memcmp(dst, reverse, size))) return 10;
            for (long i = 0; i < page; ++i)
                if ((output+i < dst || output+i >= dst+cap) && output[i] != 0xa5) return 11;
            ++cases;
        }
    }
    if (kernel_rt_slice(text, size, size - 4, -1, 4, NULL, -1) != size) return 12;
    if (kernel_rt_bytes_slice(input, page, page, 1, output, 1) != -1) return 13;
    if (kernel_rt_bytes_slice(input, page, 0, 0, output, 1) != -1) return 14;
    /* Include a final empty-pattern gap, never split a UTF-8 code point. */
    static const uint8_t expected[] = "-A-ß-界-🙂-";
    static const uint8_t dash[] = "-";
    for (int edge = 0; edge < 2; ++edge) {
        for (int binary = 0; binary <= 1; ++binary) {
            int64_t hits = binary ? size + 1 : 5;
            if (kernel_rt_replace(text, size, NULL, 0, dash, 1, -1, binary, NULL, -1) != hits) return 22;
            for (int64_t cap = 0; cap <= size + hits; ++cap) {
                uint8_t* dst = output + (edge ? page - cap : 0);
                memset(output, 0xa5, page);
                int64_t n = kernel_rt_replace(text, size, NULL, 0, dash, 1, hits, binary, dst, cap);
                if (cap < size + hits ? n != -1 : n != cap) return 23;
                if (n >= 0 && !binary && memcmp(dst, expected, n)) return 24;
                if (n >= 0 && binary) {
                    for (int i = 0; i < n; ++i)
                        if (dst[i] != (i % 2 ? text[i / 2] : dash[0])) return 25;
                }
                for (long i = 0; i < page; ++i)
                    if ((output+i < dst || output+i >= dst+cap) && output[i] != 0xa5) return 26;
                ++cases;
            }
        }
    }
    /* End both the input and pattern at the read guard; deletion writes nothing. */
    Bytes tail = input + page - 32;
    if (kernel_rt_replace(tail, 32, tail, 32, NULL, 0, 1, 1, output + page, 0) != 0) return 27;
    if (kernel_rt_replace(tail, 31, tail, 32, NULL, 0, -1, 1, NULL, -1) != 0) return 28;
    /* A short scratch span must be rejected before the first prefix store. */
    int64_t* slots = (int64_t*)(output + page) - 64;
    memset(output, 0xa5, page);
    if (kernel_rt_kmp(input, 128, input, 64, 12, slots, 63) != -1) return 29;
    for (long i = 0; i < page; ++i) if (output[i] != 0xa5) return 30;
    for (int edge = 0; edge < 2; ++edge) {
        int64_t* table = edge ? slots : (int64_t*)output;
        Bytes pat = input + page - 64;
        if (kernel_rt_kmp(input, page, pat, 64, 12, table, 64) != 192) return 31;
        if (kernel_rt_kmp(input, page, pat, 64, 13, table, 64) != page - 64) return 32;
        if (kernel_rt_kmp(input, page, pat, 64, 16, table, 64) != page / 256) return 33;
        if (kernel_rt_run_end(input + page - 1, 1, 1, 0) != 1) return 34;
        ++cases;
    }
    /* Guarded word scans keep their lengths; reversed output stays in bounds. */
    for (int64_t n = 0; n <= 32; ++n) {
        int64_t* src = (int64_t*)(input + page) - n;
        int64_t want_count = 0, want_index = -1;
        int64_t one_bits = 0x3ff8000000000000;
        int want_one = 0;
        for (int64_t i = 0; i < n; ++i) {
            if (src[i] == 0) { if (want_index < 0) want_index = i; ++want_count; }
            if (src[i] == one_bits) want_one = 1;
        }
        if (kernel_rt_contains_i64(src, n, 0) != (want_count > 0)) return 35;
        if (kernel_rt_list_count(src, n, 0) != want_count) return 36;
        if (kernel_rt_list_index(src, n, 0, 0, n) != want_index) return 37;
        if (kernel_rt_contains_f64(src, n, one_bits) != want_one) return 38;
        for (int edge = 0; edge < 2; ++edge) {
            int64_t* dst = edge ? (int64_t*)(output + page) - n : (int64_t*)output;
            memset(output, 0xa5, page);
            if (kernel_rt_reverse_words(src, n, dst, n) != n) return 39;
            for (int64_t i = 0; i < n; ++i) if (dst[i] != src[n - 1 - i]) return 40;
            for (long i = 0; i < page; ++i)
                if ((output + i < (uint8_t*)dst || output + i >= (uint8_t*)(dst + n)) &&
                    output[i] != 0xa5) return 41;
            if (n > 0) {
                memset(output, 0xa5, page);
                if (kernel_rt_reverse_words(src, n, dst, n - 1) != -1) return 42;
                for (long i = 0; i < page; ++i) if (output[i] != 0xa5) return 43;
            }
            ++cases;
        }
    }
    if (kernel_rt_reverse_words((Words)(input + page), -1, (int64_t*)output, 1) != -1) return 44;
    if (kernel_rt_range_any(5, 2, -3) != 0 || kernel_rt_range_all(5, 2, -3) != 1 ||
        kernel_rt_range_sum(5, 2, -3, 7) != 7 || kernel_rt_range_contains(0, 10, 2, 0, 4) != 0) return 45;
    if (!kernel_rt_range_contains(1, 10, 2, 5, 5) || kernel_rt_range_contains(1, 10, 2, 5, 4) ||
        kernel_rt_range_sum(1, 2, 5, 3) != 28 || !kernel_rt_range_any(1, 2, 5) ||
        !kernel_rt_range_all(1, 2, 5) || kernel_rt_range_all(0, 2, 3)) return 46;
    /* Guarded reductions read only their span; in-place reversal writes only its words. */
    for (int64_t n = 0; n <= 32; ++n) {
        Words src = (Words)(input + page) - n;
        uint64_t want_sum = 7;
        for (int64_t i = 0; i < n; ++i) want_sum += (uint64_t)src[i];
        if (kernel_rt_sum_i64(src, n, 7) != (int64_t)want_sum) return 47;
        if (n > 0) {
            int64_t want_min = src[0], want_max = src[0];
            for (int64_t i = 1; i < n; ++i) {
                if (src[i] < want_min) want_min = src[i];
                if (src[i] > want_max) want_max = src[i];
            }
            if (kernel_rt_min_i64(src, n) != want_min) return 48;
            if (kernel_rt_max_i64(src, n) != want_max) return 49;
        }
        double* fsrc = (double*)(output + page) - n;
        for (int64_t i = 0; i < n; ++i)
            fsrc[i] = i % 4 == 0 ? 1e16 : i % 4 == 1 ? 1.0 : i % 4 == 2 ? -1e16 : -1.0;
        double want_f = ref_sum_f64(fsrc, n, 0.5);
        if (fbits(kernel_rt_sum_f64(fsrc, n, 0.5)) != fbits(want_f)) return 50;
        for (int edge = 0; edge < 2; ++edge) {
            int64_t* dst = edge ? (int64_t*)(output + page) - n : (int64_t*)output;
            memset(output, 0xa5, page);
            for (int64_t i = 0; i < n; ++i) dst[i] = i * 3 - 7;
            if (kernel_rt_reverse_inplace(dst, n) != n) return 51;
            for (int64_t i = 0; i < n; ++i)
                if (dst[i] != (n - 1 - i) * 3 - 7) return 52;
            for (long i = 0; i < page; ++i)
                if ((output + i < (uint8_t*)dst || output + i >= (uint8_t*)(dst + n)) &&
                    output[i] != 0xa5) return 53;
            ++cases;
        }
    }
    if (kernel_rt_min_i64((Words)(input + page), 0) != 0 ||
        kernel_rt_max_i64((Words)(input + page), 0) != 0) return 54;
    if (fbits(kernel_rt_range_sum_f64(1, 2, 5, 0.5)) != fbits(25.5) ||
        fbits(kernel_rt_range_sum_f64(0, -3, 4, 2.25)) != fbits(-15.75) ||
        fbits(kernel_rt_range_sum_f64(0, 1, 0, 5.25)) != fbits(5.25)) return 55;
    /* Guarded formatting writes exact bytes and rejects short capacities. */
    static const struct { uint64_t value; int64_t neg; const char* want; } dec_cases[] = {
        {0, 0, "0"},
        {UINT64_MAX, 0, "18446744073709551615"},
        {9223372036854775808ULL, 1, "-9223372036854775808"},
        {1234567890123456789ULL, 0, "1234567890123456789"},
    };
    for (size_t c = 0; c < sizeof dec_cases / sizeof dec_cases[0]; ++c) {
        int64_t n = (int64_t)strlen(dec_cases[c].want);
        if (kernel_rt_u64_dec(dec_cases[c].value, dec_cases[c].neg, NULL, -1) != n) return 56;
        for (int edge = 0; edge < 2; ++edge) {
            uint8_t* dst = edge ? output + page - n : output;
            memset(output, 0xa5, page);
            if (kernel_rt_u64_dec(dec_cases[c].value, dec_cases[c].neg, dst, n) != n) return 57;
            if (memcmp(dst, dec_cases[c].want, (size_t)n)) return 58;
            for (long i = 0; i < page; ++i)
                if ((output + i < dst || output + i >= dst + n) && output[i] != 0xa5) return 59;
            if (n > 0) {
                memset(output, 0xa5, page);
                if (kernel_rt_u64_dec(dec_cases[c].value, dec_cases[c].neg, dst, n - 1) != -1) return 60;
                for (long i = 0; i < page; ++i) if (output[i] != 0xa5) return 61;
            }
            ++cases;
        }
    }
    static const struct { uint64_t value; int64_t base; const char* want; } base_cases[] = {
        {0, 2, "0"},
        {255, 16, "ff"},
        {8, 8, "10"},
        {5, 2, "101"},
        {UINT64_MAX, 16, "ffffffffffffffff"},
    };
    for (size_t c = 0; c < sizeof base_cases / sizeof base_cases[0]; ++c) {
        int64_t n = (int64_t)strlen(base_cases[c].want);
        if (kernel_rt_u64_base(base_cases[c].value, base_cases[c].base, NULL, -1) != n) return 62;
        for (int edge = 0; edge < 2; ++edge) {
            uint8_t* dst = edge ? output + page - n : output;
            memset(output, 0xa5, page);
            if (kernel_rt_u64_base(base_cases[c].value, base_cases[c].base, dst, n) != n) return 63;
            if (memcmp(dst, base_cases[c].want, (size_t)n)) return 64;
            for (long i = 0; i < page; ++i)
                if ((output + i < dst || output + i >= dst + n) && output[i] != 0xa5) return 65;
            if (n > 0) {
                memset(output, 0xa5, page);
                if (kernel_rt_u64_base(base_cases[c].value, base_cases[c].base, dst, n - 1) != -1) return 66;
                for (long i = 0; i < page; ++i) if (output[i] != 0xa5) return 67;
            }
            ++cases;
        }
    }
    if (kernel_rt_round_mag(15, 1) != 20 || kernel_rt_round_mag(25, 1) != 20 ||
        kernel_rt_round_mag(149, 2) != 100 || kernel_rt_round_mag(150, 2) != 200 ||
        kernel_rt_round_mag(9223372036854775808ULL, 19) != 10000000000000000000ULL) return 68;
    if (munmap(mem, 5 * page)) return 15;
    printf("%lu\n", cases);
    return 0;
}
