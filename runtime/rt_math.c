// math, sys, panic, pow, abs, and scalar printing helpers.
#include "rt_internal.h"

#include <float.h>  /* DBL_* / FLT_RADIX for sys.float_info */
#include <limits.h>
#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

static double checked_math_result(double x, double result) {
    if (isfinite(x) && isinf(result)) pa_raise_c("OverflowError", "math range error");
    if (!isnan(x) && isnan(result)) pa_raise_c("ValueError", "math domain error");
    return result;
}


/* Compute the quotient from the remainder. Rounding x/y first loses a
   unit when an inexact ratio just below an integer rounds up (1 // .1). */
double pa_math_floor_div(double x, double y) {
    if (y == 0.0) pa_raise_c("ZeroDivisionError", "float floor division by zero");
    double rem = fmod(x, y);
    double q = (x - rem) / y;
    if (rem != 0.0 && ((rem < 0.0) != (y < 0.0))) q -= 1.0;
    if (q == 0.0) return copysign(0.0, x / y);
    double integral = floor(q);
    return q - integral > 0.5 ? integral + 1.0 : integral;
}

double pa_math_float_mod(double x, double y) {
    if (y == 0.0) pa_raise_c("ZeroDivisionError", "float modulo");
    double rem = fmod(x, y);
    if (rem == 0.0) return copysign(0.0, y);
    return (rem < 0.0) != (y < 0.0) ? rem + y : rem;
}

static double real_power(double x, double y) {
#if defined(_WIN32) && LDBL_MANT_DIG > DBL_MANT_DIG
    /* MinGW MSVCRT pow may lose several ulps even for an integral exponent.
       Preserve the CRT treatment of special values and domain errors. */
    if (x != 0.0 && isfinite(x) && isfinite(y) && trunc(y) == y)
        return (double)powl((long double)x, (long double)y);
#endif
    return pow(x, y);
}

double pa_math_float_pow(double x, double y) {
    if (x == 0.0 && y < 0.0 && isfinite(y))
        pa_raise_c("ZeroDivisionError", "0.0 cannot be raised to a negative power");
    double result = real_power(x, y);
    if (isfinite(x) && isfinite(y) && isinf(result))
        pa_raise_c("OverflowError", "numerical result out of range");
    return result;
}


double pa_math_sqrt(double x) {
    if (x < 0) pa_raise_c("ValueError", "math domain error");
    return sqrt(x);
}
/* Check NaN/range before float->int64 conversion to avoid UB; -2^63 remains valid. */
static int64_t math_f2i_checked(double v) {
    if (v != v) pa_raise_c("ValueError", "cannot convert float NaN to integer");
    if (v >= 9223372036854775808.0 || v < -9223372036854775808.0)
        pa_raise_c("OverflowError", "cannot convert float infinity to integer");
    return (int64_t)v;
}
int64_t pa_math_floor(double x) { return math_f2i_checked(floor(x)); }
int64_t pa_math_ceil(double x) { return math_f2i_checked(ceil(x)); }
double pa_math_fabs(double x) { return fabs(x); }
double pa_math_sin(double x) { return checked_math_result(x, sin(x)); }
double pa_math_cos(double x) { return checked_math_result(x, cos(x)); }
double pa_math_tan(double x) { return checked_math_result(x, tan(x)); }
double pa_math_log(double x) {
    if (x <= 0) pa_raise_c("ValueError", "math domain error");
    return log(x);
}

double pa_math_log_explicit(double x, double base) {
    if (x <= 0 || base <= 0) pa_raise_c("ValueError", "math domain error");
    if (base == 1.0) pa_raise_c("ZeroDivisionError", "float division by zero");
    return log(x) / log(base);
}

/* Legacy emitters used zero to request the natural logarithm. */
double pa_math_log_base(double x, double base) {
    return base == 0.0 ? pa_math_log(x) : pa_math_log_explicit(x, base);
}
double pa_math_log_OLD(double x) { return pa_math_log(x); }
double pa_math_log2(double x) {
    if (x <= 0) pa_raise_c("ValueError", "math domain error");
    return log2(x);
}
double pa_math_log10(double x) {
    if (x <= 0) pa_raise_c("ValueError", "math domain error");
    return log10(x);
}
double pa_math_exp(double x) { return checked_math_result(x, exp(x)); }
double pa_math_pow(double x, double y) {
    if (isnan(x) || isnan(y)) return pow(x, y);
    if (x == 0.0 && y < 0 && isfinite(y)) pa_raise_c("ValueError", "math domain error");
    double result = real_power(x, y);
    return isfinite(y) ? checked_math_result(x, result) : result;
}
double pa_math_fmod(double x, double y) {
    if (isnan(x) || isnan(y)) return NAN;
    if (y == 0.0 || isinf(x)) pa_raise_c("ValueError", "math domain error");
    return fmod(x, y);
}
double pa_math_atan2(double y, double x) { return atan2(y, x); }
double pa_math_hypot(double x, double y) { return hypot(x, y); }
double pa_math_degrees(double x) { return x * (180.0 / M_PI); }
double pa_math_radians(double x) { return x * (M_PI / 180.0); }
/* Check float.is_integer() without overflowing int64 truncation on huge values. */
/* as_integer_ratio() via frexp; raises OverflowError if reduced numerator/denominator exceeds i64. */

int64_t pa_int_as_integer_ratio(int64_t v) {
    return (int64_t)pa_tuple_new_filled(2, 0, v, 1, 0, 0);
}

int64_t pa_float_as_integer_ratio(double x) {
    if (isinf(x)) pa_raise_c("OverflowError", "cannot convert Infinity to integer ratio");
    if (isnan(x)) pa_raise_c("ValueError", "cannot convert NaN to integer ratio");
    if (x == 0.0) return (int64_t)pa_tuple_new_filled(2, 0, 0, 1, 0, 0);
    int exponent;
    double mantissa = frexp(fabs(x), &exponent);
    uint64_t mag = (uint64_t)ldexp(mantissa, DBL_MANT_DIG);
    int shift = DBL_MANT_DIG - exponent;
    /* Reduce powers of two before checking the final tuple width. */
    while (shift > 0 && (mag & 1) == 0) { mag >>= 1; --shift; }
    if (shift > 62) pa_raise_c("OverflowError", "as_integer_ratio: denominator out of range");
    int64_t den = shift > 0 ? INT64_C(1) << shift : 1;
    uint64_t limit = (uint64_t)INT64_MAX + (x < 0.0);
    if (shift < 0) {
        if (shift <= -64 || mag > (limit >> -shift))
            pa_raise_c("OverflowError", "as_integer_ratio: numerator out of range");
        mag <<= -shift;
    }
    int64_t num = x < 0.0 ? (int64_t)(0ULL - mag) : (int64_t)mag;
    return (int64_t)pa_tuple_new_filled(2, 0, num, den, 0, 0);
}

int64_t pa_float_is_integer(double x) {
    return (isfinite(x) && x == trunc(x)) ? 1 : 0;
}

int64_t pa_math_trunc(double x) { return math_f2i_checked(trunc(x)); }
double pa_math_copysign(double x, double y) { return copysign(x, y); }
int64_t pa_math_isnan(double x) { return isnan(x) ? 1 : 0; }
int64_t pa_math_isinf(double x) { return isinf(x) ? 1 : 0; }
int64_t pa_math_isfinite(double x) { return isfinite(x) ? 1 : 0; }

int64_t pa_math_factorial(int64_t n) {
    if (n < 0) pa_raise_c("ValueError", "factorial() not defined for negative values");
    /* 66! contains 64 factors of two; every later factorial wraps to zero. */
    if (n >= 66) return 0;
    uint64_t r = 1;
    for (int64_t i = 2; i <= n; ++i) r *= (uint64_t)i;
    return (int64_t)r;
}

static uint64_t math_mag(int64_t v) {
    return v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
}

int64_t pa_math_gcd(int64_t a, int64_t b) {
    uint64_t x = math_mag(a), y = math_mag(b);
    while (y) {
        uint64_t t = x % y;
        x = y;
        y = t;
    }
    return (int64_t)x;
}

int64_t pa_math_lcm(int64_t a, int64_t b) {
    if (a == 0 || b == 0) return 0;
    uint64_t g = (uint64_t)pa_math_gcd(a, b);
    return (int64_t)((math_mag(a) / g) * math_mag(b));
}

double pa_math_fsum(PyAdamasList* l) {
    if (!l || l->len == 0) return 0.0;
    // Shewchuk exact partial-sum algorithm matching CPython math.fsum.
    int64_t n = l->len;
    double* p = (double*)malloc(sizeof(double) * (size_t)n);
    if (!p) {
        fputs("pyadamas: panic: out of memory\n", stderr);
        exit(1);
    }
    int64_t m = 0;
    double special = 0.0;
    int infinities = 0;
    for (int64_t k = 0; k < n; ++k) {
        double x;
        memcpy(&x, &l->data[k], sizeof x);
        if (!isfinite(x)) {
            if (isinf(x)) infinities |= signbit(x) ? 1 : 2;
            special += x;
            m = 0;
            continue;
        }
        int64_t i = 0;
        for (int64_t j = 0; j < m; ++j) {
            double y = p[j];
            if (fabs(x) < fabs(y)) {
                double t = x;
                x = y;
                y = t;
            }
            double hi = x + y;
            if (isinf(hi)) {
                free(p);
                pa_raise_c("OverflowError", "intermediate overflow in fsum");
            }
            double lo = y - (hi - x);
            if (lo != 0.0) p[i++] = lo;
            x = hi;
        }
        m = i;
        p[m++] = x;
    }
    if (!isfinite(special)) {
        free(p);
        if (infinities == 3) pa_raise_c("ValueError", "-inf + inf in fsum");
        return special;
    }
    double hi = 0.0;
    if (m > 0) {
        hi = p[--m];
        double lo = 0.0;
        while (m > 0) {
            double x = hi;
            double y = p[--m];
            hi = x + y;
            lo = y - (hi - x);
            if (lo != 0.0) break;
        }
        if (m > 0 && ((lo < 0.0 && p[m - 1] < 0.0) || (lo > 0.0 && p[m - 1] > 0.0))) {
            double y = lo * 2.0;
            double x = hi + y;
            if (y == x - hi) hi = x;
        }
    }
    free(p);
    return hi;
}

double pa_math_acos(double x) {
    if (x < -1.0 || x > 1.0) pa_raise_c("ValueError", "math domain error");
    return acos(x);
}
double pa_math_asin(double x) {
    if (x < -1.0 || x > 1.0) pa_raise_c("ValueError", "math domain error");
    return asin(x);
}
double pa_math_atan(double x) { return atan(x); }
double pa_math_acosh(double x) {
    if (x < 1.0) pa_raise_c("ValueError", "math domain error");
    return acosh(x);
}
double pa_math_asinh(double x) { return asinh(x); }
double pa_math_atanh(double x) {
    if (x <= -1.0 || x >= 1.0) pa_raise_c("ValueError", "math domain error");
    return atanh(x);
}
double pa_math_cbrt(double x) { return cbrt(x); }
double pa_math_cosh(double x) { return checked_math_result(x, cosh(x)); }
double pa_math_sinh(double x) { return checked_math_result(x, sinh(x)); }
double pa_math_tanh(double x) { return tanh(x); }
double pa_math_exp2(double x) { return checked_math_result(x, exp2(x)); }
double pa_math_expm1(double x) { return checked_math_result(x, expm1(x)); }
double pa_math_log1p(double x) {
    if (x <= -1.0) pa_raise_c("ValueError", "math domain error");
    return log1p(x);
}
double pa_math_erf(double x) { return erf(x); }
double pa_math_erfc(double x) { return erfc(x); }

static int math_is_pole(double x) { return x == 0.0 || (x < 0.0 && x == floor(x)); }

double pa_math_gamma(double x) {
    if (math_is_pole(x)) pa_raise_c("ValueError", "math domain error");
    return tgamma(x);
}
double pa_math_lgamma(double x) {
    if (math_is_pole(x)) pa_raise_c("ValueError", "math domain error");
    return lgamma(x);
}

double pa_math_ulp(double x) {
    if (isnan(x)) return x;
    if (isinf(x)) return fabs(x);
    if (x == 0.0) return nextafter(0.0, 1.0);
    double mag = fabs(x);
    double up = nextafter(mag, INFINITY);
    return isinf(up) ? mag - nextafter(mag, 0.0) : up - mag;
}
double pa_math_nextafter(double x, double y) { return nextafter(x, y); }
double pa_math_remainder(double x, double y) {
    if (isnan(x) || isnan(y)) return NAN;
    if (y == 0.0 || isinf(x)) pa_raise_c("ValueError", "math domain error");
    return remainder(x, y);
}
double pa_math_ldexp(double x, int64_t i) {
    int exponent = i > INT_MAX ? INT_MAX : i < INT_MIN ? INT_MIN : (int)i;
    return checked_math_result(x, ldexp(x, exponent));
}
double pa_math_fma(double x, double y, double z) { return fma(x, y, z); }

/* math.isclose(a, b, rel_tol=1e-9, abs_tol=0.0) (CPython semantics). */
int64_t pa_math_isclose(double a, double b, double rel_tol, double abs_tol) {
    if (rel_tol < 0.0 || abs_tol < 0.0) pa_raise_c("ValueError", "tolerances must be non-negative");
    if (a == b) return 1;
    if (isinf(a) || isinf(b)) return 0;
    double diff = fabs(a - b);
    double rel = rel_tol * fmax(fabs(a), fabs(b));
    return diff <= (rel > abs_tol ? rel : abs_tol) ? 1 : 0;
}

static void math_tuple_push_f64(PyAdamasList* l, double v) {
    int64_t bits;
    memcpy(&bits, &v, sizeof bits);
    /* elem_kind=0: raw double bits/ints must never enter the unknown heap probe. */
    pa_list_append(l, bits, 0);
}

PyAdamasList* pa_math_frexp(double x) {
    int e = 0;
    double m = frexp(x, &e);
    PyAdamasList* l = pa_list_new(2, 0);
    math_tuple_push_f64(l, m);
    pa_list_append(l, (int64_t)e, 0);
    return l;
}

PyAdamasList* pa_math_modf(double x) {
    double ip = 0.0;
    double fp = modf(x, &ip);
    PyAdamasList* l = pa_list_new(2, 0);
    math_tuple_push_f64(l, fp);
    math_tuple_push_f64(l, ip);
    return l;
}

int64_t pa_math_isqrt(int64_t n) {
    if (n < 0) pa_raise_c("ValueError", "isqrt() argument must be nonnegative");
    if (n < 2) return n;
    uint64_t r = (uint64_t)sqrt((double)n);
    while (r > 0 && r > (uint64_t)n / r) --r;
    while ((r + 1) <= (uint64_t)n / (r + 1)) ++r;
    return (int64_t)r;
}

static int64_t math_binom(int64_t n, int64_t k) {
    if (k < 0 || k > n) return 0;
    if (k > n - k) k = n - k;
    int64_t r = 1;
    for (int64_t i = 1; i <= k; ++i) r = r * (n - k + i) / i;
    return r;
}

int64_t pa_math_comb(int64_t n, int64_t k) {
    if (n < 0 || k < 0) pa_raise_c("ValueError", "comb() arguments must be nonnegative");
    return math_binom(n, k);
}

int64_t pa_math_perm(int64_t n, int64_t k) {
    if (n < 0 || k < 0) pa_raise_c("ValueError", "perm() arguments must be nonnegative");
    if (k > n) return 0;
    int64_t r = 1;
    for (int64_t i = 0; i < k; ++i) r *= n - i;
    return r;
}

int64_t pa_math_prod(PyAdamasList* l) {
    if (!l) return 1;
    int64_t r = 1;
    for (int64_t i = 0; i < l->len; ++i) r *= l->data[i];
    return r;
}

int64_t pa_math_sumprod(PyAdamasList* a, PyAdamasList* b) {
    if (!a || !b) return 0;
    if (a->len != b->len)
        pa_raise_c("ValueError", "sumprod() inputs must have the same length");
    int64_t r = 0;
    for (int64_t i = 0; i < a->len; ++i) r += a->data[i] * b->data[i];
    return r;
}

double pa_math_dist(PyAdamasList* a, PyAdamasList* b) {
    if (!a || !b) return 0.0;
    if (a->len != b->len)
        pa_raise_c("ValueError", "dist() requires two points of the same dimension");
    double sum = 0.0;
    for (int64_t i = 0; i < a->len; ++i) {
        double x, y;
        memcpy(&x, &a->data[i], sizeof x);
        memcpy(&y, &b->data[i], sizeof y);
        double d = x - y;
        sum += d * d;
    }
    return sqrt(sum);
}

PyAdamasList* sys_argv_list;

/* Lazily materialize sys.argv on first access; prologue only saves argc/argv pointers. */
static int64_t sys_argc;
static char** sys_argv_raw;
static int sys_argv_pending;

/* Register the sys_argv_list slot address as a GC root once. */
static int sys_argv_root_registered;

/* Explicitly dec sys.argv at shutdown because exact-RC strings are not on the GC heap chain. */
void pa_sys_argv_shutdown(void) {
    sys_argv_pending = 0;
    if (!sys_argv_list) return;
    PyAdamasRc* h = (PyAdamasRc*)sys_argv_list - 1;
    void* p = sys_argv_list;
    sys_argv_list = NULL;
    if (h->rc != PYADAMAS_RC_IMMORTAL) pa_rc_dec(p);
}

void pa_sys_set_args(int64_t argc, char** argv) {
    /* Save pointers only; list is built lazily. */
    sys_argc = argc;
    sys_argv_raw = argv;
    sys_argv_pending = 1;
}

#ifdef _WIN32
/* Self-contained CommandLineToArgvW-compatible parser to avoid linking SHELL32.dll
   and its USER32/GDI32 startup dependencies. */
typedef struct {
    char** v;
    int argc;
    int cap;
} SysWinArgVec;

static int sys_win_argvec_push(SysWinArgVec* a, char* s) {
    if (a->argc == a->cap) {
        int ncap = a->cap ? a->cap * 2 : 8;
        char** nv = (char**)realloc(a->v, (size_t)ncap * sizeof(char*));
        if (!nv) return 0;
        a->v = nv;
        a->cap = ncap;
    }
    a->v[a->argc++] = s;
    return 1;
}

static void sys_win_argvec_free(SysWinArgVec* a) {
    for (int i = 0; i < a->argc; ++i) free(a->v[i]);
    free(a->v);
}

static char* sys_win_utf8_span(const wchar_t* w, int len) {
    if (len == 0) {
        char* z = (char*)malloc(1);
        if (z) z[0] = '\0';
        return z;
    }
    int need = WideCharToMultiByte(CP_UTF8, 0, w, len, NULL, 0, NULL, NULL);
    if (need <= 0) return NULL;
    char* out = (char*)malloc((size_t)need + 1);
    if (!out) return NULL;
    if (WideCharToMultiByte(CP_UTF8, 0, w, len, out, need, NULL, NULL) != need) {
        free(out);
        return NULL;
    }
    out[need] = '\0';
    return out;
}

static int sys_win_cmd_space(wchar_t c) { return c == L' ' || c == L'\t'; }

static int sys_win_parse_arg0(const wchar_t** pcur, wchar_t* out) {
    const wchar_t* p = *pcur;
    int n = 0;
    if (*p == L'"') {
        ++p;
        while (*p && *p != L'"') out[n++] = *p++;
        if (*p == L'"') ++p;
    } else {
        while (*p && !sys_win_cmd_space(*p)) out[n++] = *p++;
    }
    out[n] = L'\0';
    *pcur = p;
    return n;
}

/* Returns 1 when an argument is parsed (*out_len may be 0), 0 at end of input. */
static int sys_win_parse_arg(const wchar_t** pcur, wchar_t* out, int* out_len) {
    const wchar_t* p = *pcur;
    while (sys_win_cmd_space(*p)) ++p;
    if (!*p) { *pcur = p; return 0; }
    int n = 0;
    int in_quotes = 0;
    for (;;) {
        wchar_t c = *p;
        if (!c) break;
        if (!in_quotes && sys_win_cmd_space(c)) break;
        if (c == L'\\') {
            const wchar_t* q = p;
            while (*q == L'\\') ++q;
            int cnt = (int)(q - p);
            if (*q == L'"') {
                for (int k = 0; k < cnt / 2; ++k) out[n++] = L'\\';
                if (cnt & 1) {
                    out[n++] = L'"';
                    p = q + 1;
                } else {
                    int was = in_quotes;
                    in_quotes = !in_quotes;
                    p = q + 1;
                    if (was && !in_quotes && *p == L'"') {
                        out[n++] = L'"';
                        ++p;
                    }
                }
            } else {
                for (int k = 0; k < cnt; ++k) out[n++] = L'\\';
                p = q;
            }
        } else if (c == L'"') {
            int was = in_quotes;
            in_quotes = !in_quotes;
            ++p;
            if (was && !in_quotes && *p == L'"') {
                out[n++] = L'"';
                ++p;
            }
        } else {
            out[n++] = c;
            ++p;
        }
    }
    out[n] = L'\0';
    *out_len = n;
    *pcur = p;
    return 1;
}

static char** sys_win_argv_utf8(int* out_argc) {
    const wchar_t* cmd = GetCommandLineW();
    size_t wlen = cmd ? wcslen(cmd) : 0;
    wchar_t* scratch = (wchar_t*)malloc((wlen + 1) * sizeof(wchar_t));
    if (!scratch) return NULL;
    SysWinArgVec a = {0};
    const wchar_t* p = cmd ? cmd : L"";
    if (*p) {
        int n = sys_win_parse_arg0(&p, scratch);
        char* u = sys_win_utf8_span(scratch, n);
        if (!u || !sys_win_argvec_push(&a, u)) {
            free(u);
            free(scratch);
            sys_win_argvec_free(&a);
            return NULL;
        }
        int len = 0;
        while (sys_win_parse_arg(&p, scratch, &len)) {
            u = sys_win_utf8_span(scratch, len);
            if (!u || !sys_win_argvec_push(&a, u)) {
                free(u);
                free(scratch);
                sys_win_argvec_free(&a);
                return NULL;
            }
        }
    }
    free(scratch);
    if (!a.v) {
        a.v = (char**)malloc(sizeof(char*));  /* return freeable non-NULL array even for 0 args */
        if (!a.v) return NULL;
    }
    *out_argc = a.argc;
    return a.v;
}
#endif

static void sys_argv_build(void) {
    sys_argv_pending = 0;
    if (sys_argv_list) return;   /* already initialized before prologue */
    /* Register root slot before allocating list/strings so GC sees them during construction. */
    if (!sys_argv_root_registered) {
        void* root_slot[1] = {(void*)&sys_argv_list};
        pa_gc_add_roots(root_slot, 1);
        sys_argv_root_registered = 1;
    }
#ifdef _WIN32
    int argc = 0;
    char** argv = sys_win_argv_utf8(&argc);
    if (!argv) panic_c("cannot parse Windows command line");
#else
    const int64_t argc = sys_argc;
    char** argv = sys_argv_raw;
#endif
    PyAdamasList* out = pa_list_new(argc > 0 ? argc : 0, 1);
    sys_argv_list = out;
    for (int64_t i = 0; i < argc; ++i) {
#ifdef _WIN32
        const char* s = argv[i];
#else
        const char* s = argv[i] ? argv[i] : "";
#endif
        PyAdamasStr* str = str_new(s, (int64_t)strlen(s));
#ifdef _WIN32
        free(argv[i]);
#endif
        pa_list_append(out, (int64_t)str, 2);
    }
#ifdef _WIN32
    free(argv);
#endif
}

PyAdamasList* pa_sys_argv(void) {
    if (sys_argv_pending) sys_argv_build();
    if (!sys_argv_list) sys_argv_list = pa_list_new(0, 1);
    return sys_argv_list;
}

/* sys.executable returns argv[0], borrowed from sys_argv_list (lives until shutdown). */
PyAdamasStr* pa_sys_executable(void) {
    PyAdamasList* l = pa_sys_argv();
    if (l->len == 0) return str_new("", 0);
    return (PyAdamasStr*)(uintptr_t)l->data[0];
}

void pa_sys_exit(int64_t code) { exit((int)code); }

/* sys.exit(str): print message to stderr and exit(1) (no SystemExit exception class). */
void pa_sys_exit_str(PyAdamasStr* msg) {
    if (msg && msg->len > 0) fwrite(msg->data, 1, (size_t)msg->len, stderr);
    fputc('\n', stderr);
    fflush(stderr);
    exit(1);
}
/* Native getters for sys.float_info backed by <float.h> DBL_* constants. */
double pa_sys_float_info_f(int64_t which) {
    if (which == 0) return DBL_EPSILON;
    if (which == 1) return DBL_MAX;
    return DBL_MIN;
}

int64_t pa_sys_float_info_i(int64_t which) {
    switch (which) {
        case 0: return DBL_DIG;
        case 1: return DBL_MANT_DIG;
        case 2: return DBL_MAX_EXP;
        case 3: return DBL_MAX_10_EXP;
        case 4: return DBL_MIN_EXP;
        case 5: return DBL_MIN_10_EXP;
        case 6: return FLT_RADIX;
        default: return 1;  /* CPython rounds is always 1 */
    }
}

/* sys.flags fields are all 0 (unsupported flags). */
int64_t pa_sys_flag_field(int64_t which) {
    (void)which;
    return 0;
}

static int64_t pa_recursion_limit = 1000;
int64_t pa_sys_getrecursionlimit(void) { return pa_recursion_limit; }
int64_t pa_sys_setrecursionlimit(int64_t n) {
    if (n < 1) panic_c("recursion limit must be >= 1");
    int64_t old = pa_recursion_limit;
    pa_recursion_limit = n;
    return old;
}


/* Render decimal ints directly into a stack buffer + fwrite to avoid printf overhead. */
void pa_print_i64(int64_t v) {
    /* Normalize tagged int if present before typed printing. */
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    char buf[24];
    int64_t n = pa_i64_to_buf(buf, v);
    fwrite(buf, 1, (size_t)n, stdout);
}

/* Unsigned 64-bit print helper. */
void pa_print_u64(uint64_t v) {
    char buf[24];
    int64_t n = pa_u64_to_buf(buf, v);
    fwrite(buf, 1, (size_t)n, stdout);
}

void pa_print_f64(double v) {
    char buf[64];
    format_double(buf, sizeof buf, v);
    fputs(buf, stdout);
}

void pa_print_bool(int64_t v) { fputs(v ? "True" : "False", stdout); }

void pa_print_str(PyAdamasStr* s) { fwrite(s->data, 1, (size_t)s->len, stdout); }

// Bytes indexing returns an int in 0..255.
int64_t pa_bytes_at(PyAdamasStr* s, int64_t i) {
    if (!s) return 0;
    if (i < 0) i += s->len;
    if (i < 0 || i >= s->len) pa_raise_c("IndexError", "bytes index out of range");
    return (unsigned char)s->data[i];
}

// Bytes repr: escape non-printables as \xNN; use double quotes only if content has ' and no ".
void pa_print_bytes(PyAdamasStr* s) {
    int has_s = 0, has_d = 0;
    for (int64_t i = 0; i < s->len; ++i) {
        if (s->data[i] == '\'') has_s = 1;
        if (s->data[i] == '"') has_d = 1;
    }
    char q = (has_s && !has_d) ? '"' : '\'';
    putchar('b');
    putchar(q);
    for (int64_t i = 0; i < s->len; ++i) {
        unsigned char c = (unsigned char)s->data[i];
        if (c == (unsigned char)q) {
            putchar('\\');
            putchar(q);
        } else if (c == '\\') {
            fputs("\\\\", stdout);
        } else if (c == '\n') {
            fputs("\\n", stdout);
        } else if (c == '\r') {
            fputs("\\r", stdout);
        } else if (c == '\t') {
            fputs("\\t", stdout);
        } else if (c >= 0x20 && c < 0x7f) {
            putchar((int)c);
        } else {
            printf("\\x%02x", (unsigned)c);
        }
    }
    putchar(q);
}

void pa_print_none(void) { fputs("None", stdout); }

void pa_print_sep(void) { fputc(' ', stdout); }

void pa_print_flush(void) { fflush(stdout); }
void pa_print_end(void) {
    fputc('\n', stdout);
    /* Flush line immediately so concurrent/exit output does not leave partial lines. */
    if (pa_mt_concurrent_mode()) fflush(stdout);
}

void pa_panic(PyAdamasStr* msg) {
    pa_raise_c("RuntimeError", msg->data);
}

void pa_panic_div0(void) {
    pa_raise_c("ZeroDivisionError", "integer division or modulo by zero");
}

void pa_panic_overflow(void) {
    pa_raise_c("OverflowError", "integer division result too large for int64");
}


/* Domain check slow path for int(float) when cvttsd2siq returns INT64_MIN sentinel
   (valid -2^63 is already filtered out): NaN -> ValueError, +-inf/overflow -> OverflowError. */
void pa_int_from_f64_check(double v) {
    if (isnan(v)) pa_raise_c("ValueError", "cannot convert float NaN to integer");
    if (isinf(v)) pa_raise_c("OverflowError", "cannot convert float infinity to integer");
    pa_raise_c("OverflowError", "integer conversion overflow: value out of int64 range");
}

int64_t pa_pow_i64(int64_t base, int64_t exp) {
    if (exp < 0) return 0;
    uint64_t r = 1, factor = (uint64_t)base;
    while (exp > 0) {
        if (exp & 1) r *= factor;
        factor *= factor;
        exp >>= 1;
    }
    return (int64_t)r;
}

/* Wrapping abs(int), matching two's-complement integer arithmetic. */
int64_t pa_abs_i64(int64_t v) { return v < 0 ? (int64_t)(0ULL - (uint64_t)v) : v; }
