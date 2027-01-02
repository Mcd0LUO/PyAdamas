#include <stdio.h>
#include <stdint.h>
#include <string.h>

static void radix_sort_u64(unsigned long long *a, int n) {
    unsigned long long tmp[500];
    unsigned long long *src = a;
    unsigned long long *dst = tmp;
    for (int shift = 0; shift < 20; shift += 7) {
        int count[128];
        for (int i = 0; i < 128; i++) count[i] = 0;
        for (int i = 0; i < n; i++) count[(src[i] >> shift) & 127ULL]++;
        int sum = 0;
        for (int i = 0; i < 128; i++) {
            int c = count[i];
            count[i] = sum;
            sum += c;
        }
        for (int i = 0; i < n; i++) {
            int d = (int)((src[i] >> shift) & 127ULL);
            dst[count[d]++] = src[i];
        }
        unsigned long long *t = src;
        src = dst;
        dst = t;
    }
    if (src != a) memcpy(a, src, (size_t)n * sizeof(*a));
}

static uint32_t numeric_kernel(long long n, uint32_t acc) {
    uint32_t h = acc;
    uint64_t x = 1234567ULL;
    double f = 0.0;
    for (long long i = 0; i < n; i++) {
        x = (x * 1103515245ULL + 12345ULL) & 0x7fffffffULL;
        unsigned m = (unsigned)(x & 3ULL);
        if (m == 0) {
            h = h ^ (uint32_t)(x >> 2);
        } else if (m == 1) {
            h = h + (uint32_t)x;
        } else {
            h = h * 3u + (uint32_t)(x & 65535ULL);
        }
        f = f + 1.0 / (double)((i & 1023) + 1);
    }
    return h ^ (uint32_t)(uint64_t)(f * 1000.0);
}

static uint32_t sort_kernel(int rounds, uint32_t acc) {
    uint32_t h = acc;
    unsigned long long rows[500];
    for (int seed = 0; seed < rounds; seed++) {
        unsigned long long x = (unsigned long long)seed;
        for (int i = 0; i < 500; i++) {
            x = (x * 1103515245ULL + 12345ULL) & 0x7fffffffULL;
            unsigned long long a = x % 1000ULL;
            x = (x * 1103515245ULL + 12345ULL) & 0x7fffffffULL;
            unsigned long long b = x % 1000ULL;
            rows[i] = (a << 10) | b;
        }
        radix_sort_u64(rows, 500);
        for (int i = 0; i < 500; i++) {
            unsigned long long k = rows[i];
            unsigned long long a = k >> 10;
            unsigned long long b = k & 1023ULL;
            unsigned long long c = a + b;
            h = (uint32_t)((uint64_t)h * 31u + a * 1000003u + b * 1009u + c);
        }
    }
    return h;
}

static uint32_t string_kernel(int rounds, uint32_t acc) {
    uint32_t h = acc;
    long long total_len = 0;
    unsigned char buf[60];
    for (int seed = 0; seed < rounds; seed++) {
        unsigned long long x = (unsigned long long)seed;
        for (int i = 0; i < 60; i++) {
            x = (x * 1103515245ULL + 12345ULL) & 0x7fffffffULL;
            buf[i] = (unsigned char)(48 + (x % 10ULL));
        }
        total_len += 60;
        for (int i = 0; i < 60; i++) {
            unsigned char b = buf[i];
            if (b == 48) b = 95;
            h = (h ^ (uint32_t)b) * 16777619u;
        }
        h = (h ^ 10u) * 16777619u;
    }
    return h ^ (uint32_t)total_len;
}

int main(void) {
    uint32_t h = numeric_kernel(2000000, 2166136261u);
    h = sort_kernel(1200, h);
    h = string_kernel(60000, h);
    printf("%u\n", h);
    return 0;
}
