// rt_math.c —— math / sys / panic / pow / abs
#include "rt_internal.h"

#include <float.h>  /* DBL_* / FLT_RADIX：sys.float_info（0.520） */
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

/* ── 数学 / 内置模块 ──────────────────────────────────────────── */

double pa_math_sqrt(double x) {
    if (x < 0) pa_raise_c("ValueError", "math domain error");
    return sqrt(x);
}
/* 浮点→int64 的 C 转换对 NaN/越界是 UB（实测 PC 上得 INT64_MIN）。
   math.floor/ceil/trunc 在 CPython 里返回 int 且对 NaN/inf 抛异常，
   这里统一检查；正常值直接截断（-2^63 本身合法，不能误抛）。 */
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
/* 0.952：`math.log(x, base)`。base == 0 是「自然对数」哨兵（见 math.pysig），
   走与单参版**完全相同**的路径，保证 `math.log(x)` 的输出逐位不变。 */
double pa_math_log_base(double x, double base) {
    if (x <= 0) pa_raise_c("ValueError", "math domain error");
    if (base == 0.0) return log(x);
    if (base == 1.0) pa_raise_c("ZeroDivisionError", "float division by zero");
    if (base < 0) pa_raise_c("ValueError", "math domain error");
    return log(x) / log(base);
}
double pa_math_log_OLD(double x) {
    if (x <= 0) pa_raise_c("ValueError", "math domain error");
    return log(x);
}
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
/* 0.952：float.is_integer()。trunc 返回 int64，超大浮点会溢出，这里直接比。 */
/* 0.952：int/float.as_integer_ratio()。float 版用 frexp 精确分解（53 位有效位），
   先约去二的公因子；超出 i64 表示范围时明确 OverflowError（CPython 返回 big，
   本实现暂不做 big 元组）。 */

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
    // Shewchuk 部分和，和 CPython 的 math.fsum 同一套算法：
    // 每个输入与现有 partials 做无误差的 hi/lo 分解，最后从高位往低位
    // 合并并做一次舍入修正。Kahan 在灾难性抵消下不保证正确舍入。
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

/* 0.952：`math.isclose(a, b, rel_tol=1e-9, abs_tol=0.0)`（CPython 口径）。 */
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
    /* elem_kind=0：裸值（float 位模式 / 整数），**不能**按 unknown 追加。
       传 2 会走 pa_unknown_is_heap(bit_pattern)：把 double 的位模式当指针
       查堆索引 → 越界读 → 段错误（实测 math.frexp/modf 一调用就崩）。 */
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

/* sys.argv 惰性构建。入口序言只记录 argc/argv 指针（零分配、零页
   触碰）；首次访问 sys.argv 时才建列表。12 个基准里没有一个读 sys.argv，
   省掉入口的一次 list+str 分配与一次根登记。 */
static int64_t sys_argc;
static char** sys_argv_raw;
static int sys_argv_pending;

/* sys_argv_list 的根只登记一次；登记的是「槽的地址」。 */
static int sys_argv_root_registered;

/* 进程退出时释放 sys.argv。它挂在全局根上、永远不 dec，而 exact-RC 模式下
   字符串不进 GC 堆链（rc_link 直接返回），所以 pa_gc_shutdown 的
   `while (heap_head)` 扫不到它们 —— ASan 会把它们报成 Direct leak
   （实测每个用例 112 字节左右，来自 argv[0]）。
   退出前显式 dec 一次，把引用交还给 RC。 */
void pa_sys_argv_shutdown(void) {
    sys_argv_pending = 0;
    if (!sys_argv_list) return;
    PyAdamasRc* h = (PyAdamasRc*)sys_argv_list - 1;
    void* p = sys_argv_list;
    sys_argv_list = NULL;
    if (h->rc != PYADAMAS_RC_IMMORTAL) pa_rc_dec(p);
}

void pa_sys_set_args(int64_t argc, char** argv) {
    /* 只记录指针，不建表（见上面的惰性说明）。 */
    sys_argc = argc;
    sys_argv_raw = argv;
    sys_argv_pending = 1;
}

#ifdef _WIN32
/* 自带一个与 CommandLineToArgvW 同口径的命令行拆分：避免导入 SHELL32.dll
   （会连带 USER32/GDI32 等约 8MB 依赖，空程序启动多付 ~15M cycles）。
   规则按 Windows shell32 的实测行为：argv[0] 单独解析（首字符为引号时取到
   下一个引号，否则取到空白）；其余参数支持反斜杠转义、引号切换，以及
   闭合引号后紧跟 `"` 时该引号作为字面量且不重新进入引号态。 */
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

/* 返回 1 表示解析到一个参数（长度写入 *out_len，可为 0），0 表示结束。 */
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
        a.v = (char**)malloc(sizeof(char*));  /* 0 参数也返回可 free 的非 NULL 数组 */
        if (!a.v) return NULL;
    }
    *out_argc = a.argc;
    return a.v;
}
#endif

static void sys_argv_build(void) {
    sys_argv_pending = 0;
    if (sys_argv_list) return;   /* 序言前已有人问过 sys.argv：保持同一份 */
    /* 先登记根再分配：pa_list_new / str_new 都走 rc_alloc，可能触发主收集。
       原顺序是「先分配列表、再登记根」，那一步的分配本身不会回收刚返回的
       列表，但随后的 str_new 循环里任何一次主收集都会看不见只挂在
       sys_argv_list 上的列表（以及已 append 进去的字符串，列表是它们的
       唯一持有者），造成 use-after-free。 */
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

/* sys.executable：pa 口径是编译产物自身的路径（argv[0]），与 CPython
   「解释器可执行文件」同概念——自执行重入（153/350 的 print_exc 子进程检查）
   在两种运行时下都能用同一套分支逻辑。与 pa_sys_argv 同口径：借用全局
   argv 列表里的字符串（活到 pa_sys_argv_shutdown），不 inc，调用方按
   builtin_value 的既有约定消费（存槽时自己 retain）。 */
PyAdamasStr* pa_sys_executable(void) {
    PyAdamasList* l = pa_sys_argv();
    if (l->len == 0) return str_new("", 0);
    return (PyAdamasStr*)(uintptr_t)l->data[0];
}

void pa_sys_exit(int64_t code) { exit((int)code); }

/* sys.exit(str) —— CPython 语义：把 str 打到 stderr（带换行）后 exit(1)。
   注意 pyadamas 没有 SystemExit 异常对象：这里直接 exit，try/finally 不执行
   （与既有 pa_sys_exit 相同口径，文档记录为已知限制）。 */
void pa_sys_exit_str(PyAdamasStr* msg) {
    if (msg && msg->len > 0) fwrite(msg->data, 1, (size_t)msg->len, stderr);
    fputc('\n', stderr);
    fflush(stderr);
    exit(1);
}
/* sys.float_info（0.520 B 部分）：属性走原生 getter（float 与 int 分开），值就是
   <float.h> 的 DBL_*，与 CPython 同机同 libc，所以逐位相同。which：0=epsilon 1=max
   2=min（f64）；0=dig 1=mant_dig 2=max_exp 3=max_10_exp 4=min_exp 5=min_10_exp
   6=radix 7=rounds（i64）。 */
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
        default: return 1;  /* rounds：CPython 恒为 1 */
    }
}

/* sys.flags（0.520 B 部分）：pyadamas 没有这些开关，全部返回 0（与 pysig 的
   dont_write_bytecode = False 一致）。 */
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

/* ── 输出 ─────────────────────────────────────────────────────── */

/* print() 每次调用都走这里：printf 的格式解析 + 可变参数 + 锁在
   48_print_sep / 01_print_int 这类循环里占 30%+。直接用共享的十进制
   渲染器写进栈缓冲，再 fwrite 一次。 */
void pa_print_i64(int64_t v) {
    /* 0.941：int-tag 实验模式下 typed 打印路径（tuple/list/struct/Namespace 等）
       可能拿到 tagged int（值来自 unknown 容器），打印前归一。 */
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
    char buf[24];
    int64_t n = pa_i64_to_buf(buf, v);
    fwrite(buf, 1, (size_t)n, stdout);
}

/* 无符号 64 位（定宽 u64）：print() 用。 */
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

// bytes 下标：返回那个字节的整数值（0..255），不是单字节切片。
int64_t pa_bytes_at(PyAdamasStr* s, int64_t i) {
    if (!s) return 0;
    if (i < 0) i += s->len;
    if (i < 0 || i >= s->len) pa_raise_c("IndexError", "bytes index out of range");
    return (unsigned char)s->data[i];
}

// bytes 的 repr：b'...'，不可打印字节转成 \xNN。CPython 的引号选择规则：
// 内容里有单引号且没有双引号时改用双引号，避免转义。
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
    /* 0.900：M>1 并发模式下退出/异常打印可能紧接着发生，行结束即落 fd，避免半行。 */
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

/* ── 数学 ─────────────────────────────────────────────────────── */

/* int(float) 的域检查：cvttsd2siq 对 NaN / 超出 int64 的值返回 INT64_MIN 哨兵，
   codegen 的快路径只比一次哨兵（3 条），撞上才调这里。慢路径已用 ucomisd 排除
   了「输入恰好是 -2^63（合法 MIN）」的情况，所以到这里必是 NaN / ±inf / 有限越界。
   异常类型与 CPython 一致：NaN -> ValueError，±inf -> OverflowError。 */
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

/* abs(int)：回绕语义和整数加减一致。 */
int64_t pa_abs_i64(int64_t v) { return v < 0 ? (int64_t)(0ULL - (uint64_t)v) : v; }
