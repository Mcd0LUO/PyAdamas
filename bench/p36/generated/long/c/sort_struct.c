#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define N 15600
#define COUNT 500
#define FNV_OFFSET 2166136261ULL
#define FNV_PRIME 16777619ULL
#define LCG_MOD 2147483648LL

typedef struct {
    long long a, b, c;
} Record;

static unsigned long long fnv_text(unsigned long long h, const char *text) {
    for (const unsigned char *p = (const unsigned char *)text; *p; ++p) {
        h ^= *p;
        h *= FNV_PRIME;
        h &= 0xffffffffULL;
    }
    return h;
}

static int compare(const void *pa, const void *pb) {
    const Record *a = pa;
    const Record *b = pb;
    if (a->a != b->a) return a->a < b->a ? -1 : 1;
    if (a->b != b->b) return a->b < b->b ? -1 : 1;
    if (a->c != b->c) return a->c < b->c ? -1 : 1;
    return 0;
}

int main(void) {
    long long total = 0;
    unsigned long long digest = FNV_OFFSET;
    Record last[COUNT];

    for (long long seed = 0; seed < N; ++seed) {
        Record records[COUNT];
        long long x = seed;
        for (int i = 0; i < COUNT; ++i) {
            x = (x * 1103515245LL + 12345LL) % LCG_MOD;
            long long a = x % 1000;
            x = (x * 1103515245LL + 12345LL) % LCG_MOD;
            long long b = x % 1000;
            records[i] = (Record){a, b, a + b};
        }
        qsort(records, COUNT, sizeof(Record), compare);
        memcpy(last, records, sizeof(last));

        char line[64];
        for (int i = 0; i < COUNT; ++i) {
            int len = snprintf(line, sizeof(line), "%lld,%lld,%lld\n",
                              records[i].a, records[i].b, records[i].c);
            digest = fnv_text(digest, line);
            (void)len;
        }
        for (int i = 0; i < COUNT; ++i) total += records[i].c;
    }

    printf("P36_SORT\nN=%d\nsum=%lld\nrecord_hash=%08llx\nlast_count=%d\n",
           N, total, digest, COUNT);
    for (int i = 0; i < COUNT; ++i) {
        printf("%lld,%lld,%lld\n", last[i].a, last[i].b, last[i].c);
    }
    printf("\n");
    return 0;
}
