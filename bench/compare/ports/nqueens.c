#include <stdio.h>
#include <stdlib.h>

static const int N = 12;

static long long place(int row, int n, int *cols, int *d1, int *d2) {
    if (row == n) return 1;
    long long total = 0;
    for (int c = 0; c < n; ++c) {
        if (cols[c] == 0 && d1[row + c] == 0 && d2[row - c + n] == 0) {
            cols[c] = 1;
            d1[row + c] = 1;
            d2[row - c + n] = 1;
            total += place(row + 1, n, cols, d1, d2);
            cols[c] = 0;
            d1[row + c] = 0;
            d2[row - c + n] = 0;
        }
    }
    return total;
}

int main(void) {
    int *cols = calloc((size_t)N, sizeof(int));
    int *d1 = calloc((size_t)(2 * N), sizeof(int));
    int *d2 = calloc((size_t)(2 * N), sizeof(int));
    if (!cols || !d1 || !d2) return 1;
    printf("%lld\n", place(0, N, cols, d1, d2));
    free(cols);
    free(d1);
    free(d2);
    return 0;
}

