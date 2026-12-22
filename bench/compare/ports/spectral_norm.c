#include <math.h>
#include <stdio.h>
#include <stdlib.h>

static const int N = 600;

static double eval_a(int i, int j) {
    return 1.0 / (double)(((i + j) * (i + j + 1)) / 2 + i + 1);
}

static void mul_ata(const double *v, double *out, int n) {
    for (int i = 0; i < n; ++i) {
        double total = 0.0;
        for (int j = 0; j < n; ++j)
            total += eval_a(i, j) * v[j];
        out[i] = total;
    }
}

static void mul_a(const double *u, double *out, int n) {
    for (int i = 0; i < n; ++i) {
        double total = 0.0;
        for (int j = 0; j < n; ++j)
            total += eval_a(j, i) * u[j];
        out[i] = total;
    }
}

int main(void) {
    double *u = malloc((size_t)N * sizeof(double));
    double *v = malloc((size_t)N * sizeof(double));
    double *tmp = malloc((size_t)N * sizeof(double));
    if (!u || !v || !tmp) return 1;
    for (int i = 0; i < N; ++i) {
        u[i] = 1.0;
        v[i] = 0.0;
        tmp[i] = 0.0;
    }
    for (int k = 0; k < 10; ++k) {
        mul_ata(u, v, N);
        mul_a(v, tmp, N);
    }
    double v_bv = 0.0, v_vv = 0.0;
    for (int i = 0; i < N; ++i) {
        v_bv += u[i] * tmp[i];
        v_vv += tmp[i] * tmp[i];
    }
    printf("%lld\n", (long long)(sqrt(v_bv / v_vv) * 1000000.0));
    free(u);
    free(v);
    free(tmp);
    return 0;
}

