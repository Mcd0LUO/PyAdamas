/* BigInt divmod (single-limb and Knuth D multi-limb), bitwise, shift, str, and base 2/8/16 wrappers. */
#include "rt_internal.h"
#include <stdlib.h>
#include <string.h>

#define BIG_OPS_MAX_LIMBS ((int64_t)1 << 28)

extern int64_t kernel_rt_big_bitlen(const uint32_t* a, int64_t na);
extern uint64_t kernel_rt_mag_div1(uint32_t* q, const uint32_t* a, int64_t na, uint64_t d);
extern int64_t kernel_rt_mag_bitop(uint32_t* out, const uint32_t* a, int64_t na, int64_t sa,
                                   const uint32_t* b, int64_t nb, int64_t sb, int64_t op);
extern int64_t kernel_rt_mag_lshift(uint32_t* out, const uint32_t* a, int64_t na,
                                    int64_t limb_sh, int64_t bit_sh);
extern int64_t kernel_rt_mag_rshift(uint32_t* out, const uint32_t* a, int64_t na,
                                    int64_t limb_sh, int64_t bit_sh);
extern int64_t kernel_rt_big_to_base_digits(const uint32_t* a, int64_t na, int64_t bits_per,
                                            int64_t ndig, uint8_t* out, int64_t cap);
extern void pilot_big_divmod_multi(const uint32_t* a, int64_t na, const uint32_t* b, int64_t nb,
                                   uint32_t* q, uint32_t* r);

extern __typeof__(pa_big_floordiv) original_pa_big_floordiv;
extern __typeof__(pa_big_mod) original_pa_big_mod;
extern __typeof__(pa_big_and) original_pa_big_and;
extern __typeof__(pa_big_or) original_pa_big_or;
extern __typeof__(pa_big_xor) original_pa_big_xor;
extern __typeof__(pa_big_lshift) original_pa_big_lshift;
extern __typeof__(pa_big_rshift) original_pa_big_rshift;
extern __typeof__(pa_big_str) original_pa_big_str;
extern __typeof__(pa_big_to_base) original_pa_big_to_base;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline PyAdamasBig* big_ops_alloc(int64_t n) {
    if (n < 0 || n > BIG_OPS_MAX_LIMBS) panic_c("big: allocation too large");
    PyAdamasBig* r = (PyAdamasBig*)rc_alloc((int64_t)sizeof(PyAdamasBig) + n * 4,
                                            NULL, NULL, PYADAMAS_RC_BIGINT);
    r->nd = 0;
    return r;
}

static inline int64_t big_ops_n(const PyAdamasBig* a) {
    return a->nd < 0 ? -a->nd : a->nd;
}

static inline int big_ops_sign(const PyAdamasBig* a) {
    return (a->nd > 0) - (a->nd < 0);
}

static inline void big_ops_set_sign(PyAdamasBig* r, int64_t n, int sign) {
    while (n > 0 && r->d[n - 1] == 0) --n;
    r->nd = n == 0 ? 0 : (sign < 0 ? -n : n);
}

static int64_t big_ops_shift_count(PyAdamasBig* cnt) {
    if (big_ops_sign(cnt) < 0)
        pa_raise_c("ValueError", "negative shift count");
    int64_t nc = big_ops_n(cnt);
    if (kernel_rt_big_bitlen(cnt->d, nc) > 31)
        pa_raise_c("ValueError", "shift count too large");
    return pa_big_to_i64(cnt);
}

PyAdamasBig* pa_big_floordiv(PyAdamasBig* a, PyAdamasBig* b) {
    int64_t nb = big_ops_n(b);
    if (nb == 0) pa_raise_c("ZeroDivisionError", "integer division or modulo by zero");
    int64_t na = big_ops_n(a);
    if (na == 0) return big_ops_alloc(0);
    PyAdamasBig* q = NULL;
    int rem_nz = 0;
    if (nb > 1) {
        uint32_t* qbuf = (uint32_t*)calloc((size_t)na, 4);
        uint32_t* rbuf = (uint32_t*)calloc((size_t)nb, 4);
        if (!qbuf || !rbuf) panic_c("out of memory");
        pilot_big_divmod_multi(a->d, na, b->d, nb, qbuf, rbuf);
        for (int64_t i = 0; i < nb; ++i)
            if (rbuf[i]) {
                rem_nz = 1;
                break;
            }
        free(rbuf);
        q = big_ops_alloc(na);
        memcpy(q->d, qbuf, (size_t)na * 4);
        free(qbuf);
    } else {
        q = big_ops_alloc(na);
        uint64_t rem = kernel_rt_mag_div1(q->d, a->d, na, (uint64_t)b->d[0]);
        rem_nz = rem != 0;
    }
    big_ops_set_sign(q, na, 1);
    int sign = big_ops_sign(a) * big_ops_sign(b);
    if (rem_nz && sign < 0) {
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
    int64_t qn = big_ops_n(q);
    q->nd = qn == 0 ? 0 : (sign < 0 ? -qn : qn);
    return q;
}
MARK(pa_big_floordiv);

PyAdamasBig* pa_big_mod(PyAdamasBig* a, PyAdamasBig* b) {
    int64_t nb = big_ops_n(b);
    if (nb == 0) pa_raise_c("ZeroDivisionError", "integer division or modulo by zero");
    int64_t na = big_ops_n(a);
    if (na == 0) return big_ops_alloc(0);
    PyAdamasBig* r = NULL;
    if (nb > 1) {
        uint32_t* qtmp = (uint32_t*)calloc((size_t)na, 4);
        uint32_t* rbuf = (uint32_t*)calloc((size_t)nb, 4);
        if (!qtmp || !rbuf) panic_c("out of memory");
        pilot_big_divmod_multi(a->d, na, b->d, nb, qtmp, rbuf);
        free(qtmp);
        r = big_ops_alloc(nb);
        memcpy(r->d, rbuf, (size_t)nb * 4);
        free(rbuf);
        big_ops_set_sign(r, nb, 1);
        if (big_ops_n(r) == 0) return r;
    } else {
        uint32_t* qtmp = (uint32_t*)malloc((size_t)na * 4);
        if (!qtmp) panic_c("out of memory");
        uint64_t rem = kernel_rt_mag_div1(qtmp, a->d, na, (uint64_t)b->d[0]);
        free(qtmp);
        if (rem == 0) return big_ops_alloc(0);
        r = pa_big_from_u64(rem);
    }
    int sa = big_ops_sign(a), sb = big_ops_sign(b);
    if (sa != sb) {
        r->nd = sa < 0 ? -r->nd : r->nd;
        pa_gc_pin(r);
        PyAdamasBig* r2 = pa_big_add(r, b);
        pa_gc_unpin(r);
        pa_rc_dec(r);
        return r2;
    }
    r->nd = sb < 0 ? -r->nd : r->nd;
    return r;
}
MARK(pa_big_mod);

static inline __attribute__((always_inline))
PyAdamasBig* big_ops_bitop(PyAdamasBig* a, PyAdamasBig* b, int64_t op) {
    int64_t na = big_ops_n(a), nb = big_ops_n(b);
    int64_t n = (na > nb ? na : nb) + 1;
    PyAdamasBig* out = big_ops_alloc(n);
    out->nd = kernel_rt_mag_bitop(out->d, a->d, na, a->nd < 0 ? 1 : 0,
                                  b->d, nb, b->nd < 0 ? 1 : 0, op);
    return out;
}

PyAdamasBig* pa_big_and(PyAdamasBig* a, PyAdamasBig* b) { return big_ops_bitop(a, b, 0); }
MARK(pa_big_and);

PyAdamasBig* pa_big_or(PyAdamasBig* a, PyAdamasBig* b) { return big_ops_bitop(a, b, 1); }
MARK(pa_big_or);

PyAdamasBig* pa_big_xor(PyAdamasBig* a, PyAdamasBig* b) { return big_ops_bitop(a, b, 2); }
MARK(pa_big_xor);

PyAdamasBig* pa_big_lshift(PyAdamasBig* a, PyAdamasBig* cnt) {
    int64_t k = big_ops_shift_count(cnt);
    int64_t na = big_ops_n(a);
    if (na == 0 || k == 0) {
        pa_rc_inc(a);
        return a;
    }
    int64_t limb_sh = k / 32;
    int64_t bit_sh = k % 32;
    int64_t n = na + limb_sh + 1;
    PyAdamasBig* r = big_ops_alloc(n);
    int64_t rn = kernel_rt_mag_lshift(r->d, a->d, na, limb_sh, bit_sh);
    r->nd = rn == 0 ? 0 : (a->nd < 0 ? -rn : rn);
    return r;
}
MARK(pa_big_lshift);

PyAdamasBig* pa_big_rshift(PyAdamasBig* a, PyAdamasBig* cnt) {
    int64_t k = big_ops_shift_count(cnt);
    int64_t na = big_ops_n(a);
    if (na == 0 || k == 0) {
        pa_rc_inc(a);
        return a;
    }
    int64_t limb_sh = k / 32;
    int64_t bit_sh = k % 32;
    if (limb_sh >= na)
        return pa_big_from_i64(a->nd < 0 ? -1 : 0);
    int64_t n = na - limb_sh;
    PyAdamasBig* r = big_ops_alloc(n);
    int64_t info = kernel_rt_mag_rshift(r->d, a->d, na, limb_sh, bit_sh);
    int64_t rn = info >> 1;
    int64_t sticky = info & 1;
    r->nd = rn;
    if (a->nd < 0) {
        if (sticky) {
            pa_gc_pin(r);
            PyAdamasBig* one = pa_big_from_i64(1);
            pa_gc_pin(one);
            PyAdamasBig* r2 = pa_big_add(r, one);
            pa_gc_unpin(one);
            pa_rc_dec(one);
            pa_gc_unpin(r);
            pa_rc_dec(r);
            r2->nd = -big_ops_n(r2);
            return r2;
        }
        r->nd = -rn;
    }
    return r;
}
MARK(pa_big_rshift);

PyAdamasStr* pa_big_str(PyAdamasBig* a) {
    int64_t n = big_ops_n(a);
    if (n == 0) return pa_char_str('0');
    int64_t cap = n * 10 + 2;
    char* buf = (char*)malloc((size_t)cap + 1);
    uint32_t* cur = (uint32_t*)malloc((size_t)n * 4);
    if (!buf || !cur) panic_c("out of memory");
    memcpy(cur, a->d, (size_t)n * 4);
    int64_t cn = n;
    int64_t pos = cap;
    while (cn > 0) {
        uint64_t rem = kernel_rt_mag_div1(cur, cur, cn, 1000000000ull);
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
    PyAdamasStr* out = str_new_ascii(buf + pos, cap - pos);
    free(cur);
    free(buf);
    return out;
}
MARK(pa_big_str);

PyAdamasStr* pa_big_to_base(PyAdamasBig* a, int64_t base) {
    if (base == 10) return pa_big_str(a);
    if (base != 2 && base != 8 && base != 16)
        pa_raise_c("ValueError", "big base conversion supports 2/8/10/16");
    int64_t n = big_ops_n(a);
    if (n == 0) {
        const char* z = base == 16 ? "0x0" : base == 8 ? "0o0" : "0b0";
        return str_new_ascii(z, 3);
    }
    int64_t bits_per = base == 16 ? 4 : base == 8 ? 3 : 1;
    int64_t bl = kernel_rt_big_bitlen(a->d, n);
    int64_t ndig = (bl + bits_per - 1) / bits_per;
    int64_t pref = (a->nd < 0 ? 1 : 0) + 2;
    char* buf = (char*)malloc((size_t)(pref + ndig) + 1);
    if (!buf) panic_c("out of memory");
    int64_t p = 0;
    if (a->nd < 0) buf[p++] = '-';
    buf[p++] = '0';
    buf[p++] = base == 16 ? 'x' : base == 8 ? 'o' : 'b';
    if (kernel_rt_big_to_base_digits(a->d, n, bits_per, ndig,
                                     (uint8_t*)buf + p, ndig) != ndig) {
        free(buf);
        panic_c("big base buffer overflow");
    }
    PyAdamasStr* out = str_new_ascii(buf, pref + ndig);
    free(buf);
    return out;
}
MARK(pa_big_to_base);
