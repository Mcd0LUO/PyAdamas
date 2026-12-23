#include <stdio.h>
#include <string.h>

#define N 780000
#define FNV_OFFSET 2166136261ULL
#define FNV_PRIME 16777619ULL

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

static long long fib_memo(int n, long long *memo) {
    if (n < 2) return n;
    if (memo[n] >= 0) return memo[n];
    long long value = fib_memo(n - 1, memo) + fib_memo(n - 2, memo);
    memo[n] = value;
    return value;
}

int main(void) {
    long long total = 0;
    long long last[26];

    for (int r = 0; r < N; ++r) {
        long long memo[26];
        memset(memo, -1, sizeof(memo));
        total += fib_memo(25, memo);
        memcpy(last, memo, sizeof(last));
    }

    unsigned long long digest = FNV_OFFSET;
    for (int key = 0; key <= 25; ++key) {
        long long value = (key < 2) ? key : last[key];
        digest = fnv_int(digest, value);
    }

    printf("P36_MEMO\nN=%d\ntotal=%lld\nmemo_hash=%08llx\n\n",
           N, total, digest);
    return 0;
}
