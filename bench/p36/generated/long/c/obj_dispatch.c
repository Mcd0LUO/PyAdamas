#include <stdio.h>
#include <stdlib.h>

#define N 2560000
#define FNV_OFFSET 2166136261ULL
#define FNV_PRIME 16777619ULL

typedef struct {
    int kind;
    long long w, h;
} Shape;

static unsigned long long fnv_int(unsigned long long h, long long value) {
    char buf[32];
    int len = snprintf(buf, sizeof(buf), "%lld\n", value);
    for (int i = 0; i < len; ++i) {
        h ^= (unsigned char)buf[i];
        h *= FNV_PRIME;
        h &= 0xffffffffULL;
    }
    return h;
}

static long long area(const Shape *s) {
    if (s->kind == 0) return 0;
    if (s->kind == 1) return s->w * s->h;
    return s->w * s->w;
}

int main(void) {
    Shape shapes[100];
    for (int i = 0; i < 100; ++i) {
        shapes[i].kind = i % 3;
        shapes[i].w = i;
        shapes[i].h = (i % 3 == 1) ? i + 1 : i;
    }

    long long total = 0;
    unsigned long long digest = FNV_OFFSET;
    for (int r = 0; r < N; ++r) {
        for (int i = 0; i < 100; ++i) {
            long long value = area(&shapes[i]);
            total += value;
            digest = fnv_int(digest, value);
        }
    }

    printf("P36_OBJ\nN=%d\ntotal=%lld\narea_hash=%08llx\n\n",
           N, total, digest);
    return 0;
}
