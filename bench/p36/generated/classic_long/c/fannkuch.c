#include <stdio.h>
#include <stdlib.h>

static const int N = 10;

static void fannkuch(int n, int *checksum, int *max_flip) {
    int *perm = malloc((size_t)n * sizeof(int));
    int *count = calloc((size_t)n, sizeof(int));
    int *temp = malloc((size_t)n * sizeof(int));
    if (!perm || !count || !temp) {
        free(perm);
        free(count);
        free(temp);
        *checksum = 0;
        *max_flip = 0;
        return;
    }
    for (int i = 0; i < n; ++i)
        perm[i] = i;
    *max_flip = 0;
    *checksum = 0;
    int perm_count = 0;
    for (;;) {
        int k = perm[0];
        if (k != 0) {
            for (int i = 0; i < n; ++i)
                temp[i] = perm[i];
            int flips = 0;
            while (temp[0] != 0) {
                int m = temp[0];
                for (int i = 0; i < m; ++i, --m) {
                    int t = temp[i];
                    temp[i] = temp[m];
                    temp[m] = t;
                }
                ++flips;
            }
            if (flips > *max_flip) *max_flip = flips;
            if (perm_count % 2 == 0)
                *checksum += flips;
            else
                *checksum -= flips;
        }
        ++perm_count;
        int i = 1;
        for (;;) {
            if (i >= n) {
                free(perm);
                free(count);
                free(temp);
                return;
            }
            if (count[i] < i) break;
            count[i] = 0;
            ++i;
        }
        int first = perm[0];
        for (int j = 0; j < i; ++j)
            perm[j] = perm[j + 1];
        perm[i] = first;
        ++count[i];
    }
}

int main(void) {
    int checksum = 0, max_flip = 0;
    fannkuch(N, &checksum, &max_flip);
    printf("%d\n%d\n", checksum, max_flip);
    return 0;
}
