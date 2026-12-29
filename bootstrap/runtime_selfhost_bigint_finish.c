/* Remaining BigInt wrappers closing runtime/rt_big.c (32/32 exports). */
#include "rt_internal.h"
#include <math.h>
#include <stdint.h>
#include <string.h>

#define BIG_FIN_MAX_LIMBS ((int64_t)1 << 28)

extern int64_t kernel_rt_big_i64_to_limbs(uint32_t* out, int64_t v);
extern int64_t kernel_rt_big_u64_to_limbs(uint32_t* out, uint64_t mag);
extern int64_t kernel_rt_big_to_i64_wrap(const uint32_t* a, int64_t na, int64_t sa);
extern int64_t kernel_rt_big_cmp_i64(const uint32_t* a, int64_t na, int64_t sa, int64_t b);
extern int64_t kernel_rt_big_f64_shift_limbs(uint32_t* out, uint64_t mant, int64_t sh);
extern int64_t kernel_rt_big_round_bump(uint64_t q0, int64_t nq, int64_t twice_cmp);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline PyAdamasBig* big_fin_alloc(int64_t n) {
    if (n < 0 || n > BIG_FIN_MAX_LIMBS) panic_c("big: allocation too large");
    PyAdamasBig* r = (PyAdamasBig*)rc_alloc((int64_t)sizeof(PyAdamasBig) + n * 4,
                                            NULL, NULL, PYADAMAS_RC_BIGINT);
    r->nd = 0;
    return r;
}

static inline int64_t big_fin_n(const PyAdamasBig* a) {
    return a->nd < 0 ? -a->nd : a->nd;
}

static inline int big_fin_sign(const PyAdamasBig* a) {
    return (a->nd > 0) - (a->nd < 0);
}

static inline int64_t big_fin_bitlen(const PyAdamasBig* a) {
    int64_t n = big_fin_n(a);
    if (n == 0) return 0;
    uint32_t top = a->d[n - 1];
    int64_t bits = (n - 1) * 32;
    while (top) {
        ++bits;
        top >>= 1;
    }
    return bits;
}

static PyAdamasBig* big_fin_copy(PyAdamasBig* a) {
    int64_t n = big_fin_n(a);
    PyAdamasBig* r = big_fin_alloc(n);
    if (n > 0) memcpy(r->d, a->d, (size_t)n * 4);
    r->nd = a->nd;
    return r;
}

static PyAdamasBig* big_fin_pow10(int64_t k) {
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

PyAdamasBig* pa_big_from_i64(int64_t v) {
    uint32_t limbs[2] = {0, 0};
    int64_t nd = kernel_rt_big_i64_to_limbs(limbs, v);
    int64_t n = nd < 0 ? -nd : nd;
    PyAdamasBig* r = big_fin_alloc(n);
    if (n > 0) memcpy(r->d, limbs, (size_t)n * 4);
    r->nd = nd;
    return r;
}
MARK(pa_big_from_i64);

PyAdamasBig* pa_big_from_u64(uint64_t mag) {
    uint32_t limbs[2] = {0, 0};
    int64_t n = kernel_rt_big_u64_to_limbs(limbs, mag);
    PyAdamasBig* r = big_fin_alloc(n);
    if (n > 0) memcpy(r->d, limbs, (size_t)n * 4);
    r->nd = n;
    return r;
}
MARK(pa_big_from_u64);

int64_t pa_big_to_i64(PyAdamasBig* a) {
    return kernel_rt_big_to_i64_wrap(a->d, big_fin_n(a), big_fin_sign(a));
}
MARK(pa_big_to_i64);

int pa_big_cmp_i64(const PyAdamasBig* a, int64_t b) {
    return (int)kernel_rt_big_cmp_i64(a->d, big_fin_n(a), big_fin_sign(a), b);
}
MARK(pa_big_cmp_i64);

int64_t pa_big_eq(PyAdamasBig* a, PyAdamasBig* b) {
    return pa_big_cmp(a, b) == 0;
}
MARK(pa_big_eq);

int64_t pa_big_truth(PyAdamasBig* a) {
    return a->nd != 0;
}
MARK(pa_big_truth);

PyAdamasBig* pa_big_from_f64(double d) {
    if (isnan(d)) pa_raise_c("ValueError", "cannot convert float NaN to integer");
    if (isinf(d)) pa_raise_c("OverflowError", "cannot convert float infinity to integer");
    int sign = d < 0 ? -1 : 1;
    double ad = d < 0 ? -d : d;
    if (ad < 9223372036854775808.0)
        return pa_big_from_i64(sign * (int64_t)ad);
    int e = 0;
    double m = frexp(ad, &e);
    uint64_t mant = (uint64_t)(m * 18446744073709551616.0);
    int64_t sh = e - 64;
    int64_t cap = sh / 32 + 3;
    PyAdamasBig* r = big_fin_alloc(cap);
    memset(r->d, 0, (size_t)cap * 4);
    int64_t n = kernel_rt_big_f64_shift_limbs(r->d, mant, sh);
    r->nd = n == 0 ? 0 : (sign < 0 ? -n : n);
    return r;
}
MARK(pa_big_from_f64);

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
MARK(pa_big_not);

PyAdamasBig* pa_big_pow(PyAdamasBig* a, PyAdamasBig* b) {
    int sb = big_fin_sign(b);
    if (sb < 0) {
        if (big_fin_n(a) == 0)
            pa_raise_c("ZeroDivisionError", "0.0 cannot be raised to a negative power");
        pa_raise_c("ValueError", "big ** negative exponent is not supported (CPython returns float)");
    }
    if (big_fin_bitlen(b) > 31)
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
MARK(pa_big_pow);

PyAdamasBig* pa_big_pow_mod(PyAdamasBig* base, PyAdamasBig* exp, PyAdamasBig* mod) {
    if (big_fin_n(mod) == 0) pa_raise_c("ValueError", "pow() 3rd argument cannot be 0");
    if (big_fin_sign(exp) < 0)
        pa_raise_c("ValueError",
                   "pow() with negative exponent and modulus is not supported "
                   "(CPython 3.8+ computes the modular inverse)");
    PyAdamasBig* m = big_fin_copy(mod);
    m->nd = big_fin_n(mod);
    pa_gc_pin(m);
    PyAdamasBig* b = pa_big_mod(base, m);
    pa_gc_pin(b);
    PyAdamasBig* one = pa_big_from_i64(1);
    pa_gc_pin(one);
    PyAdamasBig* acc = pa_big_mod(one, m);
    pa_gc_pin(acc);
    int64_t bits = big_fin_n(exp) > 0 ? big_fin_bitlen(exp) : 0;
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
        uint32_t bit = (exp->d[i >> 5] >> (i & 31)) & 1u;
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
    if (big_fin_sign(mod) < 0 && big_fin_n(acc) != 0) {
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
MARK(pa_big_pow_mod);

PyAdamasBig* pa_big_round(PyAdamasBig* a, int64_t nd) {
    if (!a) return pa_big_from_i64(0);
    if (nd >= 0) return big_fin_copy(a);
    if (nd == INT64_MIN || -nd / 10 > big_fin_n(a)) return pa_big_from_i64(0);
    int64_t k = -nd;
    if (k > 1000000) pa_raise_c("ValueError", "round() ndigits too large");
    PyAdamasBig* d = big_fin_pow10(k);
    pa_gc_pin(d);
    PyAdamasBig* q = pa_big_floordiv(a, d);
    pa_gc_pin(q);
    PyAdamasBig* r = pa_big_mod(a, d);
    pa_gc_pin(r);
    PyAdamasBig* twice = pa_big_add(r, r);
    pa_gc_pin(twice);
    int64_t c = pa_big_cmp(twice, d);
    int64_t nq = big_fin_n(q);
    int bump = (int)kernel_rt_big_round_bump(nq ? q->d[0] : 0, nq, c);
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
MARK(pa_big_round);
