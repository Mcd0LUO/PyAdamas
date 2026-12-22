/* Linux AArch64 runtime for immutable strings and unboxed scalar values. */
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct Literal { uint64_t bytes; unsigned char text[]; };

void pa_print_i64(int64_t n) { printf("%" PRId64, n); }
void pa_print_str(const struct Literal *s) { fwrite(s->text, 1, s->bytes, stdout); }
void pa_print_bool(int64_t n) { fputs(n ? "True" : "False", stdout); }
void pa_print_none(void) { fputs("None", stdout); }
void pa_print_sep(void) { putchar(' '); }
void pa_print_end(void) { putchar('\n'); }
void pa_print_flush(void) { fflush(stdout); }

void pa_print_f64(double n) {
    if (isnan(n)) { fputs("nan", stdout); return; }
    if (isinf(n)) { fputs(signbit(n) ? "-inf" : "inf", stdout); return; }
    char text[64];
    for (int precision = 1; precision <= 17; ++precision) {
        snprintf(text, sizeof text, "%.*g", precision, n);
        if (strtod(text, NULL) == n) break;
    }
    if (fabs(n) < 1e16 && n == trunc(n)) snprintf(text, sizeof text, "%.1f", n);
    fputs(text, stdout);
}

static void fail(const char *reason) {
    fprintf(stderr, "pyadamas: %s\n", reason);
    exit(1);
}

int64_t pa_arm_int(double v) {
    if (!(v >= -0x1p63 && v < 0x1p63)) fail("invalid integer conversion");
    return (int64_t)v;
}

double pa_arm_div(double a, double b) {
    if (b == 0) fail("ZeroDivisionError: division by zero");
    return a / b;
}

int64_t pa_arm_floordiv(int64_t a, int64_t b) {
    if (!b) fail("ZeroDivisionError: integer division by zero");
    if (a == INT64_MIN && b == -1) return INT64_MIN;
    return a / b - (a % b != 0 && (a < 0) != (b < 0));
}

int64_t pa_arm_mod(int64_t a, int64_t b) {
    if (!b) fail("ZeroDivisionError: integer modulo by zero");
    if (b == -1) return 0;
    int64_t r = a % b;
    return r && (r < 0) != (b < 0) ? r + b : r;
}

int64_t pa_arm_shl(int64_t a, int64_t b) {
    if (b < 0) fail("ValueError: negative shift count");
    return b >= 64 ? 0 : (int64_t)((uint64_t)a << b);
}

int64_t pa_arm_shr(int64_t a, int64_t b) {
    if (b < 0) fail("ValueError: negative shift count");
    return a >> (b >= 64 ? 63 : b);
}

