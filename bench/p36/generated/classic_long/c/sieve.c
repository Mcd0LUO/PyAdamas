#include <stdio.h>
#include <stdlib.h>

static const int N = 30000000;

int main(void) {
    int *flags = malloc((size_t)N * sizeof(int));
    if (!flags) return 1;
    for (int i = 0; i < N; ++i)
        flags[i] = 1;
    flags[0] = 0;
    flags[1] = 0;
    for (int p = 2; p * p < N; ++p) {
        if (flags[p] == 1) {
            for (long long q = 1LL * p * p; q < N; q += p)
                flags[(size_t)q] = 0;
        }
    }
    int count = 0;
    for (int i = 0; i < N; ++i)
        if (flags[i] == 1) ++count;
    printf("%d\n", count);
    free(flags);
    return 0;
}
