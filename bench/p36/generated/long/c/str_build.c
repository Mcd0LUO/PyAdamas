#include <stdio.h>
#include <string.h>

#define N 220000
#define LEN 60
#define FNV_OFFSET 2166136261ULL
#define FNV_PRIME 16777619ULL
#define LCG_MOD 2147483648LL

static unsigned long long fnv_bytes(unsigned long long h,
                                    const char *data, size_t len) {
    for (size_t i = 0; i < len; ++i) {
        h ^= (unsigned char)data[i];
        h *= FNV_PRIME;
        h &= 0xffffffffULL;
    }
    return h;
}

int main(void) {
    long long total_len = 0;
    unsigned long long content_hash = FNV_OFFSET;
    char last_line[LEN + 1];

    for (long long seed = 0; seed < N; ++seed) {
        long long x = seed;
        char line[LEN + 1];
        for (int i = 0; i < LEN; ++i) {
            x = (x * 1103515245LL + 12345LL) % LCG_MOD;
            line[i] = (char)('0' + (x % 10));
        }
        line[LEN] = '\0';

        char transformed[LEN + 1];
        for (int i = 0; i < LEN; ++i) {
            transformed[i] = (line[i] == '0') ? '_' : line[i];
        }
        transformed[LEN] = '\0';

        total_len += LEN;
        content_hash = fnv_bytes(content_hash, transformed, LEN);
        content_hash = fnv_bytes(content_hash, "\n", 1);
        strcpy(last_line, transformed);
    }

    printf("P36_STRING\nN=%d\ntotal_len=%lld\ncontent_hash=%08llx\n"
           "last_len=%d\nlast_line=%s\n\n",
           N, total_len, content_hash, LEN, last_line);
    return 0;
}
