#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const int N = 40000000;

static char *build(int n) {
    long long seed = 42;
    char *s = malloc((size_t)n + 4);
    if (!s) return NULL;
    int total = 0;
    while (total < n) {
        seed = (seed * 1103515245LL + 12345) % 2147483648LL;
        switch (seed % 4) {
            case 0: memcpy(s + total, "ACGT", 4); break;
            case 1: memcpy(s + total, "AAAA", 4); break;
            case 2: memcpy(s + total, "CCCC", 4); break;
            default: memcpy(s + total, "GGGG", 4); break;
        }
        total += 4;
    }
    s[total] = '\0';
    return s;
}

int main(void) {
    char *s = build(N);
    if (!s) return 1;
    long long h = 0;
    for (int i = 0; i < N; ++i)
        h = (h * 31 + (unsigned char)s[i]) % 1000000007LL;
    printf("%d\n%lld\n", N, h);
    free(s);
    return 0;
}
