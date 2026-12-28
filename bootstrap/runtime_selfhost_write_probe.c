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
    if (munmap(mem, 5 * page)) return 15;
    printf("%lu\n", cases);
    return 0;
}
