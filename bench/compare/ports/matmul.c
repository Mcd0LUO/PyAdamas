#include <stdio.h>
#include <stdlib.h>

static const int N = 120;

static long long *make_matrix(int n) {
    size_t count = (size_t)n * (size_t)n;
    long long *out = malloc(count * sizeof(long long));
    if (!out) return NULL;
    for (size_t i = 0; i < count; ++i)
        out[i] = (long long)((i * 7 + 3) % 11);
    return out;
}

int main(void) {
    long long *a = make_matrix(N);
    long long *b = make_matrix(N);
    long long *c = calloc((size_t)N * (size_t)N, sizeof(long long));
    if (!a || !b || !c) return 1;
    for (int i = 0; i < N; ++i) {
        for (int k = 0; k < N; ++k) {
            long long aik = a[i * N + k];
            if (aik != 0) {
                for (int j = 0; j < N; ++j)
                    c[i * N + j] += aik * b[k * N + j];
            }
        }
    }
    long long total = 0;
    for (size_t i = 0; i < (size_t)N * (size_t)N; ++i)
        total += c[i];
    printf("%lld\n", total);
    free(a);
    free(b);
    free(c);
    return 0;
}

