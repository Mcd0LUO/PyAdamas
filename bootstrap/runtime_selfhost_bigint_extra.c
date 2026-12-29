/* Remaining BigInt wrappers backed by leaf kernels: Knuth Algorithm D
   multi-limb division for pa_big_truediv, float conversion/comparison, and
   text parsing. Invalid syntax falls back to original C for exact errors. */
#include "rt_internal.h"
#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define BIG_EX_MAX_LIMBS ((int64_t)1 << 28)

extern int64_t kernel_rt_mag_lshift_bits(uint32_t* out, const uint32_t* a, int64_t n, int64_t s);
extern int64_t kernel_rt_mag_rshift_bits(uint32_t* out, const uint32_t* u, int64_t m, int64_t s);
extern uint64_t kernel_rt_mag_knuth_step(uint32_t* u, const uint32_t* v, int64_t m, int64_t j);
extern uint64_t kernel_rt_big_top64_sticky(const uint32_t* a, int64_t n, int64_t shift);
extern int64_t kernel_rt_big_low_nonzero(const uint32_t* a, int64_t n, int64_t drop);
extern int64_t kernel_rt_big_parse_scan(const uint8_t* s, int64_t n, int64_t base,
                                        int64_t* out, int64_t cap);
extern int64_t kernel_rt_big_muladd1(uint32_t* acc, int64_t n, int64_t cap,
                                     uint64_t mul, uint64_t add);

extern __typeof__(pa_big_truediv) original_pa_big_truediv;
extern __typeof__(pa_big_to_f64) original_pa_big_to_f64;
extern __typeof__(pa_big_exact_f64) original_pa_big_exact_f64;
extern __typeof__(pa_big_cmp_f64) original_pa_big_cmp_f64;
extern __typeof__(pa_big_from_str) original_pa_big_from_str;
extern __typeof__(pa_big_from_cstr) original_pa_big_from_cstr;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline PyAdamasBig* big_ex_alloc(int64_t n) {
    if (n < 0 || n > BIG_EX_MAX_LIMBS) panic_c("big: allocation too large");
    PyAdamasBig* r = (PyAdamasBig*)rc_alloc((int64_t)sizeof(PyAdamasBig) + n * 4,
                                            NULL, NULL, PYADAMAS_RC_BIGINT);
    r->nd = 0;
    return r;
}

static inline int64_t big_ex_n(const PyAdamasBig* a) {
    return a->nd < 0 ? -a->nd : a->nd;
}

static inline int big_ex_sign(const PyAdamasBig* a) {
    return (a->nd > 0) - (a->nd < 0);
}

static inline void big_ex_set_sign(PyAdamasBig* r, int64_t n, int sign) {
    while (n > 0 && r->d[n - 1] == 0) --n;
    r->nd = n == 0 ? 0 : (sign < 0 ? -n : n);
}

static inline uint32_t* big_ex_limbs(int64_t n) {
    if (n <= 0) n = 1;
    uint32_t* p = (uint32_t*)malloc((size_t)n * 4);
    if (!p) panic_c("out of memory");
    memset(p, 0, (size_t)n * 4);
    return p;
}

static inline int64_t big_ex_bitlen(const PyAdamasBig* a) {
    int64_t n = big_ex_n(a);
    if (n == 0) return 0;
    uint32_t top = a->d[n - 1];
    int64_t bits = (n - 1) * 32;
    while (top) {
        ++bits;
        top >>= 1;
    }
    return bits;
}

static inline int big_ex_mag_cmp(const uint32_t* a, int64_t na,
                                 const uint32_t* b, int64_t nb) {
    if (na != nb) return na < nb ? -1 : 1;
    for (int64_t i = na; i-- > 0;)
        if (a[i] != b[i]) return a[i] < b[i] ? -1 : 1;
    return 0;
}

static inline int big_ex_digit_val(uint8_t c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'z') return c - 'a' + 10;
    if (c >= 'A' && c <= 'Z') return c - 'A' + 10;
    return -1;
}

static inline __attribute__((always_inline))
void big_ex_divmod(const uint32_t* a, int64_t na, const uint32_t* b, int64_t nb,
                   uint32_t* q, uint32_t* r) {
    if (big_ex_mag_cmp(a, na, b, nb) < 0) {
        if (na > 0) memcpy(r, a, (size_t)na * 4);
        return;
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
    int64_t s = 0;
    uint32_t top = b[nb - 1];
    while ((top & 0x80000000u) == 0) {
        top <<= 1;
        ++s;
    }
    int64_t m = nb, n = na;
    uint32_t* u = big_ex_limbs(n + 1);
    uint32_t* v = big_ex_limbs(m);
    u[n] = (uint32_t)kernel_rt_mag_lshift_bits(u, a, n, s);
    (void)kernel_rt_mag_lshift_bits(v, b, m, s);
    for (int64_t j = n - m; j >= 0; --j)
        q[j] = (uint32_t)kernel_rt_mag_knuth_step(u, v, m, j);
    (void)kernel_rt_mag_rshift_bits(r, u, m, s);
    free(u);
    free(v);
}

void pilot_big_divmod_multi(const uint32_t* a, int64_t na, const uint32_t* b, int64_t nb,
                            uint32_t* q, uint32_t* r) {
    big_ex_divmod(a, na, b, nb, q, r);
}

static inline uint32_t* big_ex_lshift_buf(const uint32_t* a, int64_t n,
                                          int64_t k, int64_t* on) {
    int64_t limb_sh = k / 32;
    int64_t bit_sh = k % 32;
    int64_t rn = n + limb_sh + 1;
    uint32_t* r = big_ex_limbs(rn);
    if (n > 0) {
        uint32_t carry = (uint32_t)kernel_rt_mag_lshift_bits(r + limb_sh, a, n, bit_sh);
        if (carry) r[n + limb_sh] = carry;
    }
    while (rn > 0 && r[rn - 1] == 0) --rn;
    *on = rn;
    return r;
}

double pa_big_to_f64(PyAdamasBig* a) {
    int64_t n = big_ex_n(a);
    if (n == 0) return 0.0;
    int sign = big_ex_sign(a);
    double mag;
    if (n <= 2) {
        uint64_t v = a->d[0];
        if (n == 2) v |= (uint64_t)a->d[1] << 32;
        mag = (double)v;
    } else {
        int64_t bl = big_ex_bitlen(a);
        int64_t shift = bl - 64;
        uint64_t top = kernel_rt_big_top64_sticky(a->d, n, shift);
        mag = ldexp((double)top, (int)shift);
    }
    if (isinf(mag))
        pa_raise_c("OverflowError", "int too large to convert to float");
    return sign < 0 ? -mag : mag;
}
MARK(pa_big_to_f64);

int pa_big_exact_f64(PyAdamasBig* a, double* out) {
    int64_t bits = big_ex_bitlen(a);
    if (bits > DBL_MAX_EXP) return 0;
    int64_t drop = bits - DBL_MANT_DIG;
    if (drop > 0 && kernel_rt_big_low_nonzero(a->d, big_ex_n(a), drop))
        return 0;
    *out = pa_big_to_f64(a);
    return 1;
}
MARK(pa_big_exact_f64);

int64_t pa_big_cmp_f64(PyAdamasBig* a, double d) {
    if (isnan(d)) return PA_NUM_UNORDERED;
    if (isinf(d)) return d > 0.0 ? -1 : 1;
    int sa = big_ex_sign(a);
    int sd = d > 0 ? 1 : (d < 0 ? -1 : 0);
    if (sa == 0 && sd == 0) return 0;
    if (sa != sd) {
        if (sa == 0) return sd > 0 ? -1 : 1;
        if (sd == 0) return sa > 0 ? 1 : -1;
        return sa < sd ? -1 : 1;
    }
    int e = 0;
    double m = frexp(d < 0 ? -d : d, &e);
    uint64_t mant = (uint64_t)(m * 18446744073709551616.0);
    int64_t na = big_ex_n(a);
    int c;
    if (e >= 64) {
        int64_t sh = e - 64;
        int64_t limb_sh = sh / 32;
        int bit_sh = (int)(sh % 32);
        int64_t rn = limb_sh + 3;
        uint32_t* r = big_ex_limbs(rn);
        uint64_t lo = mant << bit_sh;
        r[limb_sh] = (uint32_t)lo;
        r[limb_sh + 1] = (uint32_t)(lo >> 32);
        r[limb_sh + 2] = bit_sh ? (uint32_t)(mant >> (64 - bit_sh)) : 0;
        while (rn > 0 && r[rn - 1] == 0) --rn;
        c = big_ex_mag_cmp(a->d, na, r, rn);
        free(r);
    } else {
        int64_t ln = 0;
        uint32_t* l = big_ex_lshift_buf(a->d, na, 64 - e, &ln);
        uint32_t mb[2] = {(uint32_t)mant, (uint32_t)(mant >> 32)};
        int64_t mn = mb[1] ? 2 : (mb[0] ? 1 : 0);
        c = big_ex_mag_cmp(l, ln, mb, mn);
        free(l);
    }
    return sa < 0 ? -c : c;
}
MARK(pa_big_cmp_f64);

double pa_big_truediv(PyAdamasBig* a, PyAdamasBig* b) {
    if (big_ex_n(b) == 0)
        pa_raise_c("ZeroDivisionError", "division by zero");
    int64_t na = big_ex_n(a);
    int sign = big_ex_sign(a) * big_ex_sign(b);
    if (na == 0) return big_ex_sign(b) < 0 ? -0.0 : 0.0;
    int64_t abl = big_ex_bitlen(a), bbl = big_ex_bitlen(b);
    if (abl - bbl < -1075) return sign < 0 ? -0.0 : 0.0;
    if (abl - bbl > 1024)
        pa_raise_c("OverflowError", "integer division result too large for a float");
    int64_t nb = big_ex_n(b);
    if (abl - bbl < -1021) {
        int64_t asn2 = 0;
        uint32_t* as2 = big_ex_lshift_buf(a->d, na, 1074, &asn2);
        uint32_t* q2 = big_ex_limbs(asn2 > 0 ? asn2 : 1);
        uint32_t* r2 = big_ex_limbs(nb);
        big_ex_divmod(as2, asn2, b->d, nb, q2, r2);
        int64_t qn2 = asn2;
        while (qn2 > 0 && q2[qn2 - 1] == 0) --qn2;
        int64_t rn2 = nb;
        while (rn2 > 0 && r2[rn2 - 1] == 0) --rn2;
        int cmp = -1;
        if (rn2 > 0) {
            int64_t rxn = 0;
            uint32_t* rx = big_ex_lshift_buf(r2, rn2, 1, &rxn);
            cmp = big_ex_mag_cmp(rx, rxn, b->d, nb);
            free(rx);
        }
        uint64_t qv = qn2 > 0 ? q2[0] : 0;
        if (qn2 > 1) qv |= (uint64_t)q2[1] << 32;
        if (cmp > 0 || (cmp == 0 && (qv & 1))) ++qv;
        free(as2);
        free(q2);
        free(r2);
        double mag = (double)qv * 0x1p-1074;
        return sign < 0 ? -mag : mag;
    }
    int64_t shift = 64 - (abl - bbl);
    int sticky = 0;
    uint32_t* as;
    int64_t asn;
    if (shift >= 0) {
        as = big_ex_lshift_buf(a->d, na, shift, &asn);
    } else {
        int64_t k = -shift;
        int64_t limb_sh = k / 32;
        int bit_sh = (int)(k % 32);
        sticky = (int)kernel_rt_big_low_nonzero(a->d, na, k);
        asn = limb_sh >= na ? 0 : na - limb_sh;
        as = big_ex_limbs(asn > 0 ? asn : 1);
        for (int64_t i = 0; i < asn; ++i) {
            uint64_t cur = a->d[i + limb_sh] >> bit_sh;
            if (bit_sh && i + limb_sh + 1 < na)
                cur |= (uint64_t)a->d[i + limb_sh + 1] << (32 - bit_sh);
            as[i] = (uint32_t)cur;
        }
        while (asn > 0 && as[asn - 1] == 0) --asn;
    }
    uint32_t* q = big_ex_limbs(asn > 0 ? asn : 1);
    uint32_t* r = big_ex_limbs(nb);
    big_ex_divmod(as, asn, b->d, nb, q, r);
    int64_t qn = asn;
    while (qn > 0 && q[qn - 1] == 0) --qn;
    if (!sticky)
        for (int64_t i = 0; i < nb; ++i)
            if (r[i]) {
                sticky = 1;
                break;
            }
    int64_t e = -shift;
    if (qn > 2) {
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
    free(as);
    free(q);
    free(r);
    double mag = ldexp((double)top, (int)e);
    if (isinf(mag))
        pa_raise_c("OverflowError", "integer division result too large for a float");
    return sign < 0 ? -mag : mag;
}
MARK(pa_big_truediv);

static inline __attribute__((always_inline))
PyAdamasBig* big_ex_from_text(const uint8_t* s, int64_t len, int64_t base) {
    int64_t info[4];
    if (!kernel_rt_big_parse_scan(s, len, base, info, 4))
        return NULL;
    int64_t start = info[0], end = info[1], sign = info[2], eff_base = info[3];
    int64_t cap = (end - start) * 6 / 32 + 2;
    uint32_t* acc = big_ex_limbs(cap);
    int64_t n = 0;
    for (int64_t p = start; p < end; ++p) {
        if (s[p] == '_') continue;
        n = kernel_rt_big_muladd1(acc, n, cap, (uint64_t)eff_base,
                                  (uint64_t)big_ex_digit_val(s[p]));
        if (n < 0) {
            free(acc);
            panic_c("big: parse overflow");
        }
    }
    PyAdamasBig* r = big_ex_alloc(n);
    if (n > 0) memcpy(r->d, acc, (size_t)n * 4);
    free(acc);
    big_ex_set_sign(r, n, (int)sign);
    return r;
}

PyAdamasBig* pa_big_from_str(PyAdamasStr* s, int64_t base) {
    PyAdamasBig* r = big_ex_from_text((const uint8_t*)s->data, s->len, base);
    return r ? r : original_pa_big_from_str(s, base);
}
MARK(pa_big_from_str);

PyAdamasBig* pa_big_from_cstr(const char* s, int64_t base) {
    PyAdamasBig* r = big_ex_from_text((const uint8_t*)s, (int64_t)strlen(s), base);
    return r ? r : original_pa_big_from_cstr(s, base);
}
MARK(pa_big_from_cstr);
