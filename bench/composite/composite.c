#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>

typedef struct { long long a, b, c; } Rec;

static int cmp_rec(const void *p, const void *q) {
    const Rec *x = (const Rec *)p;
    const Rec *y = (const Rec *)q;
    if (x->a != y->a) return x->a < y->a ? -1 : 1;
    if (x->b != y->b) return x->b < y->b ? -1 : 1;
    if (x->c != y->c) return x->c < y->c ? -1 : 1;
    return 0;
}

static uint32_t numeric_kernel(long long n, uint32_t acc) {
    uint32_t h = acc;
    uint64_t x = 1234567ULL;
    double f = 0.0;
    long long i = 0;
    while (i < n) {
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
        i++;
    }
    return h ^ (uint32_t)(uint64_t)(f * 1000.0);
}

static uint32_t sort_kernel(int rounds, uint32_t acc) {
    uint32_t h = acc;
    int seed = 0;
    while (seed < rounds) {
        Rec rows[500];
        long long x = seed;
        for (int i = 0; i < 500; i++) {
            x = (x * 1103515245LL + 12345LL) % 2147483648LL;
            long long a = x % 1000;
            x = (x * 1103515245LL + 12345LL) % 2147483648LL;
            long long b = x % 1000;
            rows[i].a = a;
            rows[i].b = b;
            rows[i].c = a + b;
        }
        qsort(rows, 500, sizeof(Rec), cmp_rec);
        for (int i = 0; i < 500; i++) {
            h = (uint32_t)((uint64_t)h * 31u + (uint64_t)rows[i].a * 1000003u +
                           (uint64_t)rows[i].b * 1009u + (uint64_t)rows[i].c);
        }
        seed++;
    }
    return h;
}

static uint32_t string_kernel(int rounds, uint32_t acc) {
    uint32_t h = acc;
    long long total_len = 0;
    for (int seed = 0; seed < rounds; seed++) {
        long long x = seed;
        char line[61];
        char out[61];
        for (int i = 0; i < 60; i++) {
            x = (x * 1103515245LL + 12345LL) % 2147483648LL;
            line[i] = (char)('0' + (int)(x % 10));
        }
        line[60] = '\0';
        for (int i = 0; i < 60; i++) out[i] = line[i] == '0' ? '_' : line[i];
        out[60] = '\0';
        total_len += 60;
        for (int i = 0; i < 60; i++) h = (h ^ (unsigned char)out[i]) * 16777619u;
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
