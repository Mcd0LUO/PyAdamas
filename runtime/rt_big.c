/* Arbitrary-precision immutable integer (BigInt) runtime.
 * Layout: RC header + { int64_t nd; uint32_t d[]; } (signed little-endian base-2^32 limb count,
 * normalized with no leading zero limbs; nd==0 is zero). Tracked leaf (no GC out-edges).
 * Semantics match CPython (floor //, divisor-signed %, arithmetic >>, infinite two's complement).
 * Operands are borrowed; results return rc=1. Intermediate buffers use malloc/free or pa_gc_pin. */

#include "rt_internal.h"

#include <float.h>
#include <math.h>
#include <string.h>


#define BIG_MAX_LIMBS ((int64_t)1 << 28)   /* 2^28 limbs = 8 Gbit cap */

static PyAdamasBig* big_alloc(int64_t n) {
    if (n < 0 || n > BIG_MAX_LIMBS) panic_c("big: allocation too large");
    PyAdamasBig* r = (PyAdamasBig*)rc_alloc((int64_t)sizeof(PyAdamasBig) + n * 4,
                                            NULL, NULL, PYADAMAS_RC_BIGINT);
    r->nd = 0;
    return r;
}

static inline int64_t big_n(const PyAdamasBig* a) {
    return a->nd < 0 ? -a->nd : a->nd;
}
static inline int big_sign(const PyAdamasBig* a) {
    return (a->nd > 0) - (a->nd < 0);
}

/* Strip leading zero limbs and set signed nd (sign: -1/0/1). */
static void big_set_sign(PyAdamasBig* r, int64_t n, int sign) {
    while (n > 0 && r->d[n - 1] == 0) --n;
    r->nd = n == 0 ? 0 : (sign < 0 ? -n : n);
}

/* Raw intermediate limb buffer (malloc; caller frees). */
static uint32_t* limbs_alloc(int64_t n) {
    if (n <= 0) n = 1;
    uint32_t* p = (uint32_t*)malloc((size_t)n * 4);
    if (!p) panic_c("out of memory");
    memset(p, 0, (size_t)n * 4);
    return p;
}


static int mag_cmp(const uint32_t* a, int64_t na, const uint32_t* b, int64_t nb) {
    if (na != nb) return na < nb ? -1 : 1;
    for (int64_t i = na; i-- > 0;)
        if (a[i] != b[i]) return a[i] < b[i] ? -1 : 1;
    return 0;
}

/* out[0..na] = a + b (na >= nb); returns carry (0/1). out may alias a. */
static uint32_t mag_add(uint32_t* out, const uint32_t* a, int64_t na,
                        const uint32_t* b, int64_t nb) {
    uint64_t carry = 0;
    int64_t i = 0;
    for (; i < nb; ++i) {
        uint64_t s = (uint64_t)a[i] + b[i] + carry;
        out[i] = (uint32_t)s;
        carry = s >> 32;
    }
    for (; i < na && carry; ++i) {
        uint64_t s = (uint64_t)a[i] + carry;
        out[i] = (uint32_t)s;
        carry = s >> 32;
    }
    if (out != a)
        for (; i < na; ++i) out[i] = a[i];
    return (uint32_t)carry;
}

/* out[0..na) = a - b (requires a >= b, na >= nb). out may alias a. */
static void mag_sub(uint32_t* out, const uint32_t* a, int64_t na,
                    const uint32_t* b, int64_t nb) {
    int64_t borrow = 0;
    int64_t i = 0;
    for (; i < nb; ++i) {
        int64_t t = (int64_t)a[i] - b[i] - borrow;
        out[i] = (uint32_t)t;
        borrow = t < 0 ? 1 : 0;
    }
    for (; i < na; ++i) {
        int64_t t = (int64_t)a[i] - borrow;
        out[i] = (uint32_t)t;
        borrow = t < 0 ? 1 : 0;
    }
}

/* Schoolbook multiplication (uint64 intermediates). */

static void mag_mul(uint32_t* out, const uint32_t* a, int64_t na,
                    const uint32_t* b, int64_t nb) {
    /* out has capacity na+nb, zero-initialized. */
    for (int64_t i = 0; i < na; ++i) {
        uint64_t carry = 0;
        uint64_t ai = a[i];
        if (ai == 0) continue;
        for (int64_t j = 0; j < nb; ++j) {
            uint64_t cur = (uint64_t)out[i + j] + ai * b[j] + carry;
            out[i + j] = (uint32_t)cur;
            carry = cur >> 32;
        }
        out[i + nb] = (uint32_t)carry;
    }
}

/* Knuth Algorithm D (multi-limb) plus single-limb fast path.
   q = trunc(|a|/|b|), r = |a| - q*|b|; caller ensures |b| > 0 and provides qbuf/rbuf. */

static void mag_divmod(const uint32_t* a, int64_t na, const uint32_t* b, int64_t nb,
                       uint32_t* q, uint32_t* r) {
    if (mag_cmp(a, na, b, nb) < 0) {
        memcpy(r, a, (size_t)na * 4);
        return;   /* q is zeroed */
    }
    if (nb == 1) {
        uint64_t rem = 0;
        uint64_t d = b[0];
        for (int64_t i = na; i-- > 0;) {
            uint64_t cur = (rem << 32) | a[i];
            q[i] = (uint32_t)(cur / d);
            rem = cur % d;
        }
        r[0] = (uint32_t)rem;
        return;
    }
    /* Normalize: shift left by s so divisor MSB >= 2^31. */
    int s = 0;
    uint32_t top = b[nb - 1];
    while ((top & 0x80000000u) == 0) { top <<= 1; ++s; }
    int64_t m = nb, n = na;
    uint32_t* u = limbs_alloc(n + 1);
    uint32_t* v = limbs_alloc(m);
    PA_FREE_SCOPE(u);
    PA_FREE_SCOPE(v);
    if (s) {
        uint64_t carry = 0;
        for (int64_t i = 0; i < n; ++i) {
            uint64_t cur = ((uint64_t)a[i] << s) | carry;
            u[i] = (uint32_t)cur;
            carry = cur >> 32;
        }
        u[n] = (uint32_t)carry;
        carry = 0;
        for (int64_t i = 0; i < m; ++i) {
            uint64_t cur = ((uint64_t)b[i] << s) | carry;
            v[i] = (uint32_t)cur;
            carry = cur >> 32;
        }
    } else {
        memcpy(u, a, (size_t)n * 4);
        u[n] = 0;
        memcpy(v, b, (size_t)m * 4);
    }
    for (int64_t j = n - m; j >= 0; --j) {
        uint64_t num = ((uint64_t)u[j + m] << 32) | u[j + m - 1];
        uint64_t qhat = num / v[m - 1];
        uint64_t rhat = num % v[m - 1];
        while (qhat > 0xFFFFFFFFull ||
               (unsigned __int128)qhat * v[m - 2] >
                   (((unsigned __int128)rhat << 32) | u[j + m - 2])) {
            --qhat;
            rhat += v[m - 1];
            if (rhat > 0xFFFFFFFFull) break;
        }
        /* u[j..j+m] -= qhat * v */
        uint64_t carry = 0;
        int64_t borrow = 0;
        for (int64_t i = 0; i < m; ++i) {
            uint64_t p = qhat * v[i] + carry;
            carry = p >> 32;
            int64_t t = (int64_t)u[j + i] - (int64_t)(uint32_t)p - borrow;
            u[j + i] = (uint32_t)t;
            borrow = t < 0 ? 1 : 0;
        }
        int64_t t = (int64_t)u[j + m] - (int64_t)carry - borrow;
        u[j + m] = (uint32_t)t;
        if (t < 0) {
            /* add-back correction */
            --qhat;
            uint64_t c = 0;
            for (int64_t i = 0; i < m; ++i) {
                uint64_t sm = (uint64_t)u[j + i] + v[i] + c;
                u[j + i] = (uint32_t)sm;
                c = sm >> 32;
            }
            u[j + m] = (uint32_t)((uint64_t)u[j + m] + c);
        }
        q[j] = (uint32_t)qhat;
    }
    /* remainder = u[0..m) >> s */
    if (s) {
        for (int64_t i = m; i-- > 0;) {
            /* splice low s bits of u[i+1] into high s bits of u[i] */
            uint64_t cur = (u[i] >> s) |
                           ((uint64_t)(u[i + 1] & ((1u << s) - 1)) << (32 - s));
            r[i] = (uint32_t)cur;
        }
    } else {
        memcpy(r, u, (size_t)m * 4);
    }
}


PyAdamasBig* pa_big_from_i64(int64_t v) {
    if (v == 0) return big_alloc(0);
    uint64_t mag = v < 0 ? (uint64_t)(-(v + 1)) + 1 : (uint64_t)v;
    int64_t n = mag > 0xFFFFFFFFull ? 2 : 1;
    PyAdamasBig* r = big_alloc(n);
    r->d[0] = (uint32_t)mag;
    if (n == 2) r->d[1] = (uint32_t)(mag >> 32);
    r->nd = v < 0 ? -n : n;
    return r;
}

PyAdamasBig* pa_big_from_u64(uint64_t mag) {
    if (mag == 0) return big_alloc(0);
    int64_t n = mag > 0xFFFFFFFFull ? 2 : 1;
    PyAdamasBig* r = big_alloc(n);
    r->d[0] = (uint32_t)mag;
    if (n == 2) r->d[1] = (uint32_t)(mag >> 32);
    r->nd = n;
    return r;
}

int64_t pa_big_to_i64(PyAdamasBig* a) {
    /* Truncate/wrap to low 64 bits. */
    if (a->nd == 0) return 0;
    int64_t n = big_n(a);
    uint64_t lo = n > 0 ? a->d[0] : 0;
    if (n > 1) lo |= (uint64_t)a->d[1] << 32;
    /* Two's complement low 64 bits for negatives. */
    return a->nd < 0 ? (int64_t)(0u - lo) : (int64_t)lo;
}

/* Bit length of |a| (0 for zero). */
static int64_t big_bitlen(const PyAdamasBig* a) {
    int64_t n = big_n(a);
    if (n == 0) return 0;
    uint32_t top = a->d[n - 1];
    int64_t bits = (n - 1) * 32;
    while (top) { ++bits; top >>= 1; }
    return bits;
}

double pa_big_to_f64(PyAdamasBig* a) {
    int64_t n = big_n(a);
    if (n == 0) return 0.0;
    int sign = big_sign(a);
    double mag;
    if (n <= 2) {
        uint64_t v = a->d[0];
        if (n == 2) v |= (uint64_t)a->d[1] << 32;
        mag = (double)v;   /* uint64 -> double is exact/correctly rounded */
    } else {
        /* Top 64 bits + sticky bit before scaling by 2^shift for correct round-to-even. */
        int64_t bl = big_bitlen(a);
        int64_t shift = bl - 64;
        uint64_t top = 0;
        int64_t limb_off = shift / 32;
        int bit_off = (int)(shift % 32);
        for (int k = 0; k < 2; ++k) {
            int64_t idx = limb_off + k;
            uint64_t part = idx < n ? ((uint64_t)a->d[idx] >> bit_off) : 0;
            if (bit_off && idx + 1 < n)
                part |= (uint64_t)a->d[idx + 1] << (32 - bit_off);
            top |= (part & 0xFFFFFFFFull) << (32 * k);
        }
        /* sticky: OR of all bits below shift */
        int sticky = 0;
        for (int64_t i = 0; i < limb_off && !sticky; ++i)
            if (a->d[i]) sticky = 1;
        if (!sticky && bit_off && (a->d[limb_off] & ((1u << bit_off) - 1)))
            sticky = 1;
        top |= (uint64_t)sticky;
        mag = ldexp((double)top, (int)shift);
    }
    if (isinf(mag))
        pa_raise_c("OverflowError", "int too large to convert to float");
    return sign < 0 ? -mag : mag;
}

/* A hash probe must not round an integer or raise on conversion overflow. */
int pa_big_exact_f64(PyAdamasBig* a, double* out) {
    int64_t bits = big_bitlen(a);
    if (bits > DBL_MAX_EXP) return 0;
    int64_t drop = bits - DBL_MANT_DIG;
    if (drop > 0) {
        for (int64_t i = 0; i < drop / 32; ++i)
            if (a->d[i]) return 0;
        if (a->d[drop / 32] & ((1u << (drop % 32)) - 1)) return 0;
    }
    *out = pa_big_to_f64(a);
    return 1;
}

PyAdamasBig* pa_big_from_f64(double d) {
    /* int(float): truncate toward zero (CPython). */
    if (isnan(d)) pa_raise_c("ValueError", "cannot convert float NaN to integer");
    if (isinf(d)) pa_raise_c("OverflowError", "cannot convert float infinity to integer");
    int sign = d < 0 ? -1 : 1;
    double ad = d < 0 ? -d : d;
    if (ad < 9223372036854775808.0)   /* < 2^63: i64 path (covers INT64_MIN magnitude) */
        return pa_big_from_i64(sign * (int64_t)ad);
    int e = 0;
    double m = frexp(ad, &e);        /* ad = m * 2^e, 0.5 <= m < 1 */
    uint64_t mant = (uint64_t)(m * 18446744073709551616.0);  /* m * 2^64, exact */
    /* ad = mant * 2^(e-64) with e >= 64 */
    int64_t sh = e - 64;
    int64_t limb_sh = sh / 32;
    int bit_sh = (int)(sh % 32);
    int64_t n = limb_sh + 2 + 1;
    PyAdamasBig* r = big_alloc(n);
    if (bit_sh) {
        uint64_t lo = mant << bit_sh;
        r->d[limb_sh] = (uint32_t)lo;
        r->d[limb_sh + 1] = (uint32_t)(lo >> 32);
        r->d[limb_sh + 2] = (uint32_t)(mant >> (64 - bit_sh));
    } else {
        r->d[limb_sh] = (uint32_t)mant;
        r->d[limb_sh + 1] = (uint32_t)(mant >> 32);
    }
    big_set_sign(r, n, sign);
    return r;
}


static int digit_val(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'z') return c - 'a' + 10;
    if (c >= 'A' && c <= 'Z') return c - 'A' + 10;
    return -1;
}

/* acc = acc * mul + add on raw limb buffer (capacity cap). */
static void mag_muladd_small(uint32_t* acc, int64_t* n, int64_t cap,
                             uint32_t mul, uint32_t add) {
    uint64_t carry = add;
    for (int64_t i = 0; i < *n; ++i) {
        uint64_t cur = (uint64_t)acc[i] * mul + carry;
        acc[i] = (uint32_t)cur;
        carry = cur >> 32;
    }
    while (carry) {
        if (*n >= cap) panic_c("big: parse overflow");
        acc[(*n)++] = (uint32_t)carry;
        carry >>= 32;
    }
}

static bool big_parse_space(char c) {
    return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == '\v';
}

static PyAdamasBig* big_from_text(const char* s, size_t len, int64_t base) {
    if (base != 0 && (base < 2 || base > 36))
        pa_raise_c("ValueError", "int() base must be >= 2 and <= 36, or 0");
    const char* end = s + len;
    while (s != end && big_parse_space(*s)) ++s;
    while (s != end && big_parse_space(end[-1])) --end;
    int sign = 1;
    if (s != end && (*s == '+' || *s == '-')) { if (*s == '-') sign = -1; ++s; }
    bool leading_zero = base == 0 && s != end && *s == '0';
    if (end - s >= 2 && s[0] == '0') {
        int prefix = (s[1] == 'x' || s[1] == 'X') ? 16 :
                     (s[1] == 'o' || s[1] == 'O') ? 8 :
                     (s[1] == 'b' || s[1] == 'B') ? 2 : 0;
        if (prefix && (base == 0 || base == prefix)) {
            base = prefix;
            leading_zero = false;
            s += 2;
            if (s != end && *s == '_') ++s;
        }
    }
    if (base == 0) base = 10;
    // Validate before allocating: pa_raise_c can bypass C scope cleanup.
    bool digit = false;
    for (const char* p = s; p != end; ++p) {
        int dv = digit_val(*p);
        if (*p == '_' && digit) digit = false;
        else if (dv >= 0 && dv < base && (!leading_zero || dv == 0)) digit = true;
        else pa_raise_c("ValueError", "invalid literal for big()");
    }
    if (!digit) pa_raise_c("ValueError", "invalid literal for big()");
    int64_t cap = (int64_t)(end - s) * 6 / 32 + 2;
    uint32_t* acc = limbs_alloc(cap);
    PA_FREE_SCOPE(acc);
    int64_t n = 0;
    for (const char* p = s; p != end; ++p)
        if (*p != '_') mag_muladd_small(acc, &n, cap, (uint32_t)base, (uint32_t)digit_val(*p));
    PyAdamasBig* r = big_alloc(n);
    memcpy(r->d, acc, (size_t)n * 4);
    big_set_sign(r, n, sign);
    return r;
}

PyAdamasBig* pa_big_from_cstr(const char* s, int64_t base) {
    return big_from_text(s, strlen(s), base);
}

PyAdamasBig* pa_big_from_str(PyAdamasStr* s, int64_t base) {
    return big_from_text(s->data, (size_t)s->len, base);
}


PyAdamasBig* pa_big_add(PyAdamasBig* a, PyAdamasBig* b) {
    int sa = big_sign(a), sb = big_sign(b);
    int64_t na = big_n(a), nb = big_n(b);
    if (sa == 0) { pa_rc_inc(b); return b; }
    if (sb == 0) { pa_rc_inc(a); return a; }
    if (sa == sb) {
        const uint32_t* x = na >= nb ? a->d : b->d;
        const uint32_t* y = na >= nb ? b->d : a->d;
        int64_t nx = na >= nb ? na : nb, ny = na >= nb ? nb : na;
        PyAdamasBig* r = big_alloc(nx + 1);
        uint32_t carry = mag_add(r->d, x, nx, y, ny);
        r->d[nx] = carry;
        big_set_sign(r, nx + 1, sa);
        return r;
    }
    /* Opposite signs: subtract smaller magnitude from larger; keep larger sign. */
    int c = mag_cmp(a->d, na, b->d, nb);
    if (c == 0) return big_alloc(0);
    const uint32_t* x = c > 0 ? a->d : b->d;
    const uint32_t* y = c > 0 ? b->d : a->d;
    int64_t nx = c > 0 ? na : nb, ny = c > 0 ? nb : na;
    int sign = c > 0 ? sa : sb;
    PyAdamasBig* r = big_alloc(nx);
    mag_sub(r->d, x, nx, y, ny);
    big_set_sign(r, nx, sign);
    return r;
}

PyAdamasBig* pa_big_sub(PyAdamasBig* a, PyAdamasBig* b) {
    PyAdamasBig* nb = pa_big_neg(b);
    pa_gc_pin(nb);
    PyAdamasBig* r = pa_big_add(a, nb);
    pa_gc_unpin(nb);
    pa_rc_dec(nb);
    return r;
}

PyAdamasBig* pa_big_mul(PyAdamasBig* a, PyAdamasBig* b) {
    int64_t na = big_n(a), nb = big_n(b);
    if (na == 0 || nb == 0) return big_alloc(0);
    PyAdamasBig* r = big_alloc(na + nb);
    mag_mul(r->d, a->d, na, b->d, nb);
    big_set_sign(r, na + nb, big_sign(a) * big_sign(b));
    return r;
}

/* Floor division and divisor-signed modulo (CPython semantics). */

static void big_divmod_raw(PyAdamasBig* a, PyAdamasBig* b,
                           PyAdamasBig** qout, PyAdamasBig** rout) {
    if (big_n(b) == 0)
        pa_raise_c("ZeroDivisionError", "integer division or modulo by zero");
    int64_t na = big_n(a), nb = big_n(b);
    uint32_t* q = limbs_alloc(na > 0 ? na : 1);
    uint32_t* r = limbs_alloc(nb);
    PA_FREE_SCOPE(q);
    PA_FREE_SCOPE(r);
    mag_divmod(a->d, na, b->d, nb, q, r);
    PyAdamasBig* qq = big_alloc(na);
    memcpy(qq->d, q, (size_t)na * 4);
    big_set_sign(qq, na, 1);
    pa_gc_pin(qq);
    PyAdamasBig* rr = big_alloc(nb);
    pa_gc_unpin(qq);
    memcpy(rr->d, r, (size_t)nb * 4);
    big_set_sign(rr, nb, 1);
    *qout = qq;
    *rout = rr;
}

PyAdamasBig* pa_big_floordiv(PyAdamasBig* a, PyAdamasBig* b) {
    PyAdamasBig *q, *r;
    big_divmod_raw(a, b, &q, &r);
    int sa = big_sign(a), sb = big_sign(b);
    int sign = sa * sb;
    bool adjust = big_n(r) != 0 && sign < 0;
    pa_rc_dec(r);  /* r is not rooted during the allocations for adjustment. */
    if (adjust) {
        /* Floor: opposite signs with nonzero remainder => q = -(q+1). */
        pa_gc_pin(q);
        PyAdamasBig* one = pa_big_from_i64(1);
        pa_gc_pin(one);
        PyAdamasBig* q1 = pa_big_add(q, one);
        pa_gc_unpin(one);
        pa_rc_dec(one);
        pa_gc_unpin(q);
        pa_rc_dec(q);
        q = q1;
        sign = -1;
    }
    q->nd = big_n(q) == 0 ? 0 : (sign < 0 ? -big_n(q) : big_n(q));
    return q;
}

PyAdamasBig* pa_big_mod(PyAdamasBig* a, PyAdamasBig* b) {
    PyAdamasBig *q, *r;
    big_divmod_raw(a, b, &q, &r);
    pa_rc_dec(q);
    int sa = big_sign(a), sb = big_sign(b);
    if (big_n(r) != 0 && sa != sb) {
        /* Divisor-signed remainder: add b when sign differs. */
        r->nd = sa < 0 ? -big_n(r) : big_n(r);
        pa_gc_pin(r);
        PyAdamasBig* r2 = pa_big_add(r, b);
        pa_gc_unpin(r);
        pa_rc_dec(r);
        return r2;
    }
    r->nd = big_n(r) == 0 ? 0 : (sb < 0 ? -big_n(r) : big_n(r));
    return r;
}

/* Exponentiation by squaring; negative exponent raises ValueError (return type is big). */

PyAdamasBig* pa_big_pow(PyAdamasBig* a, PyAdamasBig* b) {
    int sb = big_sign(b);
    if (sb < 0) {
        if (big_n(a) == 0)
            pa_raise_c("ZeroDivisionError", "0.0 cannot be raised to a negative power");
        /* Static return type is big, so negative exponents raise ValueError instead of returning float. */
        pa_raise_c("ValueError", "big ** negative exponent is not supported (CPython returns float)");
    }
    if (big_bitlen(b) > 31)
        pa_raise_c("ValueError", "big exponent too large");
    int64_t e = pa_big_to_i64(b);
    PyAdamasBig* acc = pa_big_from_i64(1);
    pa_gc_pin(acc);
    PyAdamasBig* base = a;
    pa_rc_inc(base);
    pa_gc_pin(base);
    while (e > 0) {
        if (e & 1) {
            PyAdamasBig* t = pa_big_mul(acc, base);
            pa_gc_unpin(acc);
            pa_rc_dec(acc);
            acc = t;
            pa_gc_pin(acc);
        }
        e >>= 1;
        if (e > 0) {
            PyAdamasBig* t = pa_big_mul(base, base);
            pa_gc_unpin(base);
            pa_rc_dec(base);
            base = t;
            pa_gc_pin(base);
        }
    }
    pa_gc_unpin(base);
    pa_rc_dec(base);
    pa_gc_unpin(acc);
    return acc;
}


/* round(big, ndigits): round half-to-even at 10^(-ndigits) when ndigits < 0.
   pow(b, e, m): modular squaring; m==0 or e<0 raises ValueError; m<0 maps nonzero result to (r - |m|). */

static PyAdamasBig* big_pow10(int64_t k) {
    PyAdamasBig* acc = pa_big_from_i64(1);
    pa_gc_pin(acc);
    PyAdamasBig* base = pa_big_from_i64(10);
    pa_gc_pin(base);
    int64_t e = k;
    while (e > 0) {
        if (e & 1) {
            PyAdamasBig* t = pa_big_mul(acc, base);
            pa_gc_unpin(acc);
            pa_rc_dec(acc);
            acc = t;
            pa_gc_pin(acc);
        }
        e >>= 1;
        if (e > 0) {
            PyAdamasBig* t = pa_big_mul(base, base);
            pa_gc_unpin(base);
            pa_rc_dec(base);
            base = t;
            pa_gc_pin(base);
        }
    }
    pa_gc_unpin(base);
    pa_rc_dec(base);
    pa_gc_unpin(acc);
    return acc;
}

static PyAdamasBig* big_copy(PyAdamasBig* a) {
    int64_t n = big_n(a);
    PyAdamasBig* r = big_alloc(n);
    if (n > 0) memcpy(r->d, a->d, (size_t)n * 4);
    r->nd = a->nd;
    return r;
}

PyAdamasBig* pa_big_round(PyAdamasBig* a, int64_t nd) {
    if (!a) return pa_big_from_i64(0);
    if (nd >= 0) return big_copy(a);
    /* A 32-bit limb has fewer than ten decimal digits. */
    if (nd == INT64_MIN || -nd / 10 > big_n(a)) return pa_big_from_i64(0);
    int64_t k = -nd;
    /* 10^k uses ~0.415*k limbs; cap at 1e6 digits to guard against runaway allocation. */
    if (k > 1000000) pa_raise_c("ValueError", "round() ndigits too large");
    PyAdamasBig* d = big_pow10(k);
    pa_gc_pin(d);
    PyAdamasBig* q = pa_big_floordiv(a, d);  /* floor */
    pa_gc_pin(q);
    PyAdamasBig* r = pa_big_mod(a, d);       /* 0 <= r < d */
    pa_gc_pin(r);
    PyAdamasBig* twice = pa_big_add(r, r);
    pa_gc_pin(twice);
    const int c = (int)pa_big_cmp(twice, d);
    int bump = (c > 0);
    if (c == 0) bump = (big_n(q) != 0) && ((q->d[0] & 1u) != 0);  /* half-to-even */
    pa_gc_unpin(twice);
    pa_rc_dec(twice);
    if (bump) {
        PyAdamasBig* one = pa_big_from_i64(1);
        pa_gc_pin(one);
        PyAdamasBig* q1 = pa_big_add(q, one);
        pa_gc_unpin(one);
        pa_rc_dec(one);
        pa_gc_unpin(q);
        pa_rc_dec(q);
        q = q1;
        pa_gc_pin(q);
    }
    PyAdamasBig* out = pa_big_mul(q, d);
    pa_gc_unpin(q);
    pa_rc_dec(q);
    pa_gc_unpin(r);
    pa_rc_dec(r);
    pa_gc_unpin(d);
    pa_rc_dec(d);
    return out;
}

PyAdamasBig* pa_big_pow_mod(PyAdamasBig* base, PyAdamasBig* exp, PyAdamasBig* mod) {
    if (big_n(mod) == 0) pa_raise_c("ValueError", "pow() 3rd argument cannot be 0");
    if (big_sign(exp) < 0)
        pa_raise_c("ValueError",
                   "pow() with negative exponent and modulus is not supported "
                   "(CPython 3.8+ computes the modular inverse)");
    PyAdamasBig* m = big_copy(mod);
    m->nd = big_n(mod);  /* |mod| */
    pa_gc_pin(m);
    PyAdamasBig* b = pa_big_mod(base, m);   /* [0, m) */
    pa_gc_pin(b);
    PyAdamasBig* one = pa_big_from_i64(1);
    pa_gc_pin(one);
    PyAdamasBig* acc = pa_big_mod(one, m);  /* m == 1 yields 0 */
    pa_gc_pin(acc);
    int64_t bits = 0;
    if (big_n(exp) > 0) {
        bits = big_bitlen(exp);
    }
    for (int64_t i = bits - 1; i >= 0; --i) {
        PyAdamasBig* sq = pa_big_mul(acc, acc);
        pa_gc_pin(sq);
        PyAdamasBig* red = pa_big_mod(sq, m);
        pa_gc_unpin(sq);
        pa_rc_dec(sq);
        pa_gc_unpin(acc);
        pa_rc_dec(acc);
        acc = red;
        pa_gc_pin(acc);
        const uint32_t bit = (exp->d[i >> 5] >> (i & 31)) & 1u;
        if (bit) {
            PyAdamasBig* mul = pa_big_mul(acc, b);
            pa_gc_pin(mul);
            PyAdamasBig* red2 = pa_big_mod(mul, m);
            pa_gc_unpin(mul);
            pa_rc_dec(mul);
            pa_gc_unpin(acc);
            pa_rc_dec(acc);
            acc = red2;
            pa_gc_pin(acc);
        }
    }
    /* Match sign of negative modulus when result is nonzero. */
    if (big_sign(mod) < 0 && big_n(acc) != 0) {
        PyAdamasBig* neg = pa_big_sub(acc, m);
        pa_gc_unpin(acc);
        pa_rc_dec(acc);
        acc = neg;
        pa_gc_pin(acc);
    }
    pa_gc_unpin(b);
    pa_rc_dec(b);
    pa_gc_unpin(one);
    pa_rc_dec(one);
    pa_gc_unpin(m);
    pa_rc_dec(m);
    pa_gc_unpin(acc);
    return acc;
}

int64_t pa_big_cmp(PyAdamasBig* a, PyAdamasBig* b) {
    int sa = big_sign(a), sb = big_sign(b);
    if (sa != sb) return sa < sb ? -1 : 1;
    int c = mag_cmp(a->d, big_n(a), b->d, big_n(b));
    return sa < 0 ? -c : c;
}

/* Compare normalized magnitudes without allocating a temporary bigint. */
int pa_big_cmp_i64(const PyAdamasBig* a, int64_t b) {
    int sa = big_sign(a), sb = (b > 0) - (b < 0);
    if (sa != sb) return sa < sb ? -1 : 1;
    uint64_t mag = b < 0 ? 0 - (uint64_t)b : (uint64_t)b;
    uint32_t limbs[] = {(uint32_t)mag, (uint32_t)(mag >> 32)};
    int c = mag_cmp(a->d, big_n(a), limbs, limbs[1] ? 2 : limbs[0] ? 1 : 0);
    return sa < 0 ? -c : c;
}

int64_t pa_big_eq(PyAdamasBig* a, PyAdamasBig* b) {
    return pa_big_cmp(a, b) == 0;
}

int64_t pa_big_truth(PyAdamasBig* a) { return a->nd != 0; }

PyAdamasBig* pa_big_neg(PyAdamasBig* a) {
    int64_t n = big_n(a);
    PyAdamasBig* r = big_alloc(n);
    memcpy(r->d, a->d, (size_t)n * 4);
    r->nd = -a->nd;
    return r;
}

PyAdamasBig* pa_big_abs(PyAdamasBig* a) {
    if (a->nd >= 0) { pa_rc_inc(a); return a; }
    return pa_big_neg(a);
}

/* ~a = -a - 1 (infinite two's complement). */
PyAdamasBig* pa_big_not(PyAdamasBig* a) {
    PyAdamasBig* n = pa_big_neg(a);
    pa_gc_pin(n);
    PyAdamasBig* one = pa_big_from_i64(1);
    pa_gc_pin(one);
    PyAdamasBig* r = pa_big_sub(n, one);
    pa_gc_unpin(one);
    pa_rc_dec(one);
    pa_gc_unpin(n);
    pa_rc_dec(n);
    return r;
}

/* Exact BigInt vs double comparison: -1/0/1, or -2 for NaN. */
int64_t pa_big_cmp_f64(PyAdamasBig* a, double d) {
    if (isnan(d)) return PA_NUM_UNORDERED;
    if (isinf(d)) return d > 0.0 ? -1 : 1;
    int sa = big_sign(a);
    int sd = d > 0 ? 1 : (d < 0 ? -1 : 0);
    if (sa == 0 && sd == 0) return 0;
    if (sa != sd) {
        /* Zero vs nonzero (when d==0, sign of a decides). */
        if (sa == 0) return sd > 0 ? -1 : 1;
        if (sd == 0) return sa > 0 ? 1 : -1;
        return sa < sd ? -1 : 1;
    }
    /* Same sign: compare magnitude against |d| = mant * 2^(e-64). */
    int e = 0;
    double m = frexp(d < 0 ? -d : d, &e);
    uint64_t mant = (uint64_t)(m * 18446744073709551616.0);
    int64_t na = big_n(a);
    int c;
    if (e >= 64) {
        /* rhs = mant << (e-64) */
        int64_t sh = e - 64;
        int64_t limb_sh = sh / 32;
        int bit_sh = (int)(sh % 32);
        int64_t rn = limb_sh + 3;
        uint32_t* r = limbs_alloc(rn);
        PA_FREE_SCOPE(r);
        uint64_t lo = mant << bit_sh;
        r[limb_sh] = (uint32_t)lo;
        r[limb_sh + 1] = (uint32_t)(lo >> 32);
        r[limb_sh + 2] = bit_sh ? (uint32_t)(mant >> (64 - bit_sh)) : 0;
        while (rn > 0 && r[rn - 1] == 0) --rn;
        c = mag_cmp(a->d, na, r, rn);
    } else {
        /* Compare |a| << (64-e) against mant. */
        int64_t sh = 64 - e;
        int64_t limb_sh = sh / 32;
        int bit_sh = (int)(sh % 32);
        int64_t ln = na + limb_sh + 2;
        uint32_t* l = limbs_alloc(ln);
        PA_FREE_SCOPE(l);
        uint64_t carry = 0;
        for (int64_t i = 0; i < na; ++i) {
            uint64_t cur = ((uint64_t)a->d[i] << bit_sh) | carry;
            l[i + limb_sh] = (uint32_t)cur;
            carry = bit_sh ? cur >> 32 : 0;
        }
        if (carry) l[na + limb_sh] = (uint32_t)carry;
        while (ln > 0 && l[ln - 1] == 0) --ln;
        uint32_t mb[2] = {(uint32_t)mant, (uint32_t)(mant >> 32)};
        int64_t mn = mb[1] ? 2 : (mb[0] ? 1 : 0);
        c = mag_cmp(l, ln, mb, mn);
    }
    return sa < 0 ? -c : c;
}

/* True division to correctly rounded double: scale |a| so quotient has 64/65 bits,
   OR sticky bit into bit 0, then ldexp (subnormals compute round(|a/b|*2^1074) directly). */

/* Shift raw limb buffer left by k bits (returns new buffer, updates *n). */
static uint32_t* mag_lshift_buf(const uint32_t* a, int64_t n, int64_t k, int64_t* on) {
    int64_t limb_sh = k / 32;
    int bit_sh = (int)(k % 32);
    int64_t rn = n + limb_sh + 1;
    uint32_t* r = limbs_alloc(rn);
    uint64_t carry = 0;
    for (int64_t i = 0; i < n; ++i) {
        uint64_t cur = ((uint64_t)a[i] << bit_sh) | carry;
        r[i + limb_sh] = (uint32_t)cur;
        carry = bit_sh ? cur >> 32 : 0;
    }
    if (carry) r[n + limb_sh] = (uint32_t)carry;
    while (rn > 0 && r[rn - 1] == 0) --rn;
    *on = rn;
    return r;
}

double pa_big_truediv(PyAdamasBig* a, PyAdamasBig* b) {
    if (big_n(b) == 0)
        pa_raise_c("ZeroDivisionError", "division by zero");
    int64_t na = big_n(a);
    int sign = big_sign(a) * big_sign(b);
    if (na == 0) return big_sign(b) < 0 ? -0.0 : 0.0;   /* CPython: 0 / -x is -0.0 */
    int64_t abl = big_bitlen(a), bbl = big_bitlen(b);
    if (abl - bbl < -1075) return sign < 0 ? -0.0 : 0.0;
    if (abl - bbl > 1024)
        pa_raise_c("OverflowError", "integer division result too large for a float");
    /* Subnormal range (< 2^-1021): round |a/b|*2^1074 directly to avoid double rounding in ldexp. */
    if (abl - bbl < -1021) {
        int64_t asn2 = 0;
        uint32_t* as2 = mag_lshift_buf(a->d, na, 1074, &asn2);
        PA_FREE_SCOPE(as2);
        int64_t nb0 = big_n(b);
        uint32_t* q2 = limbs_alloc(asn2 > 0 ? asn2 : 1);
        uint32_t* r2 = limbs_alloc(nb0);
        PA_FREE_SCOPE(q2);
        PA_FREE_SCOPE(r2);
        mag_divmod(as2, asn2, b->d, nb0, q2, r2);
        int64_t qn2 = asn2;
        while (qn2 > 0 && q2[qn2 - 1] == 0) --qn2;
        int64_t rn2 = nb0;
        while (rn2 > 0 && r2[rn2 - 1] == 0) --rn2;
        int cmp = -1;   /* compare 2r vs b (r==0 => 2r < b) */
        if (rn2 > 0) {
            int64_t rxn = 0;
            uint32_t* rx = mag_lshift_buf(r2, rn2, 1, &rxn);
            cmp = mag_cmp(rx, rxn, b->d, nb0);
            free(rx);
        }
        uint64_t qv = qn2 > 0 ? q2[0] : 0;
        if (qn2 > 1) qv |= (uint64_t)q2[1] << 32;
        if (cmp > 0 || (cmp == 0 && (qv & 1))) ++qv;
        double mag = (double)qv * 0x1p-1074;
        return sign < 0 ? -mag : mag;
    }
    int64_t shift = 64 - (abl - bbl);
    int sticky = 0;
    uint32_t* as;
    int64_t asn;
    if (shift >= 0) {
        as = mag_lshift_buf(a->d, na, shift, &asn);
    } else {
        /* Shift right by -shift, folding discarded bits into sticky. */
        int64_t k = -shift;
        int64_t limb_sh = k / 32;
        int bit_sh = (int)(k % 32);
        for (int64_t i = 0; i < limb_sh && i < na && !sticky; ++i)
            if (a->d[i]) sticky = 1;
        if (!sticky && bit_sh && limb_sh < na && (a->d[limb_sh] & ((1u << bit_sh) - 1)))
            sticky = 1;
        asn = limb_sh >= na ? 0 : na - limb_sh;
        as = limbs_alloc(asn > 0 ? asn : 1);
        for (int64_t i = 0; i < asn; ++i) {
            uint64_t cur = a->d[i + limb_sh] >> bit_sh;
            if (bit_sh && i + limb_sh + 1 < na)
                cur |= (uint64_t)a->d[i + limb_sh + 1] << (32 - bit_sh);
            as[i] = (uint32_t)cur;
        }
        while (asn > 0 && as[asn - 1] == 0) --asn;
    }
    PA_FREE_SCOPE(as);
    int64_t nb = big_n(b);
    uint32_t* q = limbs_alloc(asn > 0 ? asn : 1);
    uint32_t* r = limbs_alloc(nb);
    PA_FREE_SCOPE(q);
    PA_FREE_SCOPE(r);
    mag_divmod(as, asn, b->d, nb, q, r);
    int64_t qn = asn;
    while (qn > 0 && q[qn - 1] == 0) --qn;
    for (int64_t i = 0; i < nb && !sticky; ++i)
        if (r[i]) sticky = 1;
    int64_t e = -shift;   /* a/b ~= q * 2^e */
    if (qn > 2) {
        /* 65-bit quotient: shift right 1 into 64 bits with LSB folded into sticky. */
        sticky |= (int)(q[0] & 1);
        uint64_t carry = 0;
        for (int64_t i = qn; i-- > 0;) {
            uint64_t cur = (carry << 32) | q[i];
            q[i] = (uint32_t)(cur >> 1);
            carry = cur & 1;
        }
        while (qn > 0 && q[qn - 1] == 0) --qn;
        e += 1;
    }
    uint64_t top = qn > 0 ? q[0] : 0;
    if (qn > 1) top |= (uint64_t)q[1] << 32;
    top |= (uint64_t)sticky;
    double mag = ldexp((double)top, (int)e);
    if (isinf(mag)) {
        free(as);
        free(q);
        free(r);
        pa_raise_c("OverflowError", "integer division result too large for a float");
    }
    return sign < 0 ? -mag : mag;
}

/* Bitwise ops under infinite two's complement. */

/* Read limb i of infinite two's complement; carry propagates +1 for negatives from 0 upward. */
static uint32_t tc_limb(PyAdamasBig* a, int64_t i, uint64_t* carry) {
    int64_t n = big_n(a);
    if (a->nd >= 0) return i < n ? a->d[i] : 0;
    uint64_t mag = i < n ? a->d[i] : 0;
    uint64_t v = (~mag & 0xFFFFFFFFull) + *carry;
    *carry = v >> 32;
    return (uint32_t)v;
}

static PyAdamasBig* big_bitop(PyAdamasBig* a, PyAdamasBig* b, int op) {
    /* op: 0=and, 1=or, 2=xor; result sign applies op to sign bits. */
    int sa = big_sign(a) < 0, sb = big_sign(b) < 0;
    int sr = op == 0 ? (sa & sb) : op == 1 ? (sa | sb) : (sa ^ sb);
    int64_t na = big_n(a), nb = big_n(b);
    int64_t n = (na > nb ? na : nb) + 1;
    uint32_t* r = limbs_alloc(n);
    PA_FREE_SCOPE(r);
    uint64_t ca = 1, cb = 1;   /* initial +1 carry for negative two's complement */
    for (int64_t i = 0; i < n; ++i) {
        uint32_t xa = tc_limb(a, i, &ca);
        uint32_t xb = tc_limb(b, i, &cb);
        r[i] = op == 0 ? (xa & xb) : op == 1 ? (xa | xb) : (xa ^ xb);
    }
    if (sr) {
        /* Convert negative two's complement back to magnitude (~x + 1). */
        uint64_t carry = 1;
        for (int64_t i = 0; i < n; ++i) {
            uint64_t v = (~r[i] & 0xFFFFFFFFull) + carry;
            r[i] = (uint32_t)v;
            carry = v >> 32;
        }
    }
    PyAdamasBig* out = big_alloc(n);
    memcpy(out->d, r, (size_t)n * 4);
    big_set_sign(out, n, sr ? -1 : 1);
    return out;
}

PyAdamasBig* pa_big_and(PyAdamasBig* a, PyAdamasBig* b) { return big_bitop(a, b, 0); }
PyAdamasBig* pa_big_or(PyAdamasBig* a, PyAdamasBig* b) { return big_bitop(a, b, 1); }
PyAdamasBig* pa_big_xor(PyAdamasBig* a, PyAdamasBig* b) { return big_bitop(a, b, 2); }

/* Shifts (negative shift count raises ValueError). */

static int64_t shift_count(PyAdamasBig* cnt) {
    if (big_sign(cnt) < 0)
        pa_raise_c("ValueError", "negative shift count");
    if (big_bitlen(cnt) > 31)
        pa_raise_c("ValueError", "shift count too large");
    return pa_big_to_i64(cnt);
}

PyAdamasBig* pa_big_lshift(PyAdamasBig* a, PyAdamasBig* cnt) {
    int64_t k = shift_count(cnt);
    int64_t na = big_n(a);
    if (na == 0 || k == 0) { pa_rc_inc(a); return a; }
    int64_t limb_sh = k / 32;
    int bit_sh = (int)(k % 32);
    int64_t n = na + limb_sh + 1;
    PyAdamasBig* r = big_alloc(n);
    uint64_t carry = 0;
    for (int64_t i = 0; i < na; ++i) {
        uint64_t cur = ((uint64_t)a->d[i] << bit_sh) | carry;
        r->d[i + limb_sh] = (uint32_t)cur;
        carry = bit_sh ? cur >> 32 : 0;
    }
    if (carry) r->d[na + limb_sh] = (uint32_t)carry;
    big_set_sign(r, n, big_sign(a));
    return r;
}

PyAdamasBig* pa_big_rshift(PyAdamasBig* a, PyAdamasBig* cnt) {
    int64_t k = shift_count(cnt);
    int64_t na = big_n(a);
    if (na == 0 || k == 0) { pa_rc_inc(a); return a; }
    int64_t limb_sh = k / 32;
    int bit_sh = (int)(k % 32);
    if (limb_sh >= na) {
        /* All bits shifted out: -1 for negative (arithmetic floor shift), else 0. */
        return pa_big_from_i64(big_sign(a) < 0 ? -1 : 0);
    }
    int64_t n = na - limb_sh;
    PyAdamasBig* r = big_alloc(n);
    for (int64_t i = 0; i < n; ++i) {
        uint64_t cur = a->d[i + limb_sh] >> bit_sh;
        if (bit_sh && i + limb_sh + 1 < na)
            cur |= (uint64_t)a->d[i + limb_sh + 1] << (32 - bit_sh);
        r->d[i] = (uint32_t)cur;
    }
    big_set_sign(r, n, 1);   /* hold positive magnitude initially */
    if (big_sign(a) < 0) {
        /* Arithmetic floor right shift: nonzero shifted-out bits increment magnitude. */
        int sticky = 0;
        for (int64_t i = 0; i < limb_sh && !sticky; ++i)
            if (a->d[i]) sticky = 1;
        if (!sticky && bit_sh && (a->d[limb_sh] & ((1u << bit_sh) - 1)))
            sticky = 1;
        if (sticky) {
            pa_gc_pin(r);
            PyAdamasBig* one = pa_big_from_i64(1);
            pa_gc_pin(one);
            PyAdamasBig* r2 = pa_big_add(r, one);
            pa_gc_unpin(one);
            pa_rc_dec(one);
            pa_gc_unpin(r);
            pa_rc_dec(r);
            r2->nd = -big_n(r2);
            return r2;
        }
        r->nd = -big_n(r);   /* zero stays zero */
    }
    return r;
}


PyAdamasStr* pa_big_str(PyAdamasBig* a) {
    int64_t n = big_n(a);
    if (n == 0) return pa_char_str('0');
    /* Repeatedly divide by 10^9 to collect 9-digit chunks. */
    int64_t cap = n * 10 + 2;   /* upper bound on decimal digits < n*10 */
    char* buf = (char*)malloc((size_t)cap + 1);
    if (!buf) panic_c("out of memory");
    PA_FREE_SCOPE(buf);
    uint32_t* cur = limbs_alloc(n);
    PA_FREE_SCOPE(cur);
    memcpy(cur, a->d, (size_t)n * 4);
    int64_t cn = n;
    int64_t pos = cap;
    while (cn > 0) {
        uint64_t rem = 0;
        for (int64_t i = cn; i-- > 0;) {
            uint64_t v = (rem << 32) | cur[i];
            cur[i] = (uint32_t)(v / 1000000000u);
            rem = v % 1000000000u;
        }
        while (cn > 0 && cur[cn - 1] == 0) --cn;
        if (cn > 0) {
            for (int k = 0; k < 9; ++k) {
                buf[--pos] = (char)('0' + (int)(rem % 10));
                rem /= 10;
            }
        } else {
            while (rem) {
                buf[--pos] = (char)('0' + (int)(rem % 10));
                rem /= 10;
            }
        }
    }
    if (a->nd < 0) buf[--pos] = '-';
    return str_new_ascii(buf + pos, cap - pos);
}

PyAdamasStr* pa_big_to_base(PyAdamasBig* a, int64_t base) {
    if (base == 10) return pa_big_str(a);
    if (base != 2 && base != 8 && base != 16)
        pa_raise_c("ValueError", "big base conversion supports 2/8/10/16");
    int64_t n = big_n(a);
    if (n == 0) {
        const char* z = base == 16 ? "0x0" : base == 8 ? "0o0" : "0b0";
        return str_new_ascii(z, 3);
    }
    int bits_per = base == 16 ? 4 : base == 8 ? 3 : 1;
    int64_t bl = big_bitlen(a);
    int64_t ndig = (bl + bits_per - 1) / bits_per;
    int64_t cap = ndig + 4;
    char* buf = (char*)malloc((size_t)cap + 1);
    if (!buf) panic_c("out of memory");
    PA_FREE_SCOPE(buf);
    int64_t pos = cap;
    const char* digs = "0123456789abcdef";
    /* Extract consecutive bit groups across limb boundaries (needed for 3-bit octal). */
    for (int64_t j = 0; j < ndig; ++j) {
        int64_t bitpos = j * bits_per;
        int64_t idx = bitpos / 32;
        int off = (int)(bitpos % 32);
        uint64_t w = idx < n ? ((uint64_t)a->d[idx] >> off) : 0;
        if (off && idx + 1 < n) w |= (uint64_t)a->d[idx + 1] << (32 - off);
        uint32_t v = (uint32_t)(w & ((1u << bits_per) - 1));
        buf[--pos] = digs[v];
    }
    if (base == 16) { buf[--pos] = 'x'; buf[--pos] = '0'; }
    else if (base == 8) { buf[--pos] = 'o'; buf[--pos] = '0'; }
    else { buf[--pos] = 'b'; buf[--pos] = '0'; }
    if (a->nd < 0) buf[--pos] = '-';
    return str_new_ascii(buf + pos, cap - pos);
}
