/* P1-3b: arbitrary-precision BigInt limb kernels (cmp/add/sub/mul/strip).
   Allocation, RC, sign handling, division, and string conversion remain in C. */
#define PA_RC_NO_INLINE
#include "rt_internal.h"
#include <string.h>

#define BIG_MAX_LIMBS ((int64_t)1 << 28)

extern int64_t kernel_rt_mag_cmp(const uint32_t* a, int64_t na, const uint32_t* b, int64_t nb);
extern int64_t kernel_rt_mag_add(uint32_t* out, const uint32_t* a, int64_t na,
                                 const uint32_t* b, int64_t nb);
extern int64_t kernel_rt_mag_sub(uint32_t* out, const uint32_t* a, int64_t na,
                                 const uint32_t* b, int64_t nb);
extern int64_t kernel_rt_mag_mul(uint32_t* out, const uint32_t* a, int64_t na,
                                 const uint32_t* b, int64_t nb);
extern int64_t kernel_rt_big_strip(const uint32_t* d, int64_t n);

extern __typeof__(pa_big_cmp) original_pa_big_cmp;
extern __typeof__(pa_big_add) original_pa_big_add;
extern __typeof__(pa_big_sub) original_pa_big_sub;
extern __typeof__(pa_big_mul) original_pa_big_mul;
extern __typeof__(pa_big_neg) original_pa_big_neg;
extern __typeof__(pa_big_abs) original_pa_big_abs;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static PyAdamasBig* alloc_big(int64_t n) {
    if (n < 0 || n > BIG_MAX_LIMBS) panic_c("big: allocation too large");
    PyAdamasBig* r = (PyAdamasBig*)rc_alloc((int64_t)sizeof(PyAdamasBig) + n * 4,
                                            NULL, NULL, PYADAMAS_RC_BIGINT);
    r->nd = 0;
    return r;
}

static inline int64_t b_len(const PyAdamasBig* a) {
    return a->nd < 0 ? -a->nd : a->nd;
}

static inline int b_sign(const PyAdamasBig* a) {
    return (a->nd > 0) - (a->nd < 0);
}

static void finish_sign(PyAdamasBig* r, int64_t n, int sign) {
    int64_t k = kernel_rt_big_strip(r->d, n);
    r->nd = k == 0 ? 0 : (sign < 0 ? -k : k);
}

static __attribute__((noinline)) PyAdamasBig* add_signed(const PyAdamasBig* a, int sa,
                                                         const PyAdamasBig* b, int sb) {
    int64_t na = b_len(a), nb = b_len(b);
    if (sa == sb) {
        const uint32_t* x = na >= nb ? a->d : b->d;
        const uint32_t* y = na >= nb ? b->d : a->d;
        int64_t nx = na >= nb ? na : nb, ny = na >= nb ? nb : na;
        PyAdamasBig* r = alloc_big(nx + 1);
        uint32_t carry = (uint32_t)kernel_rt_mag_add(r->d, x, nx, y, ny);
        r->d[nx] = carry;
        finish_sign(r, nx + 1, sa);
        return r;
    }
    int64_t c = kernel_rt_mag_cmp(a->d, na, b->d, nb);
    if (c == 0) return alloc_big(0);
    const uint32_t* x = c > 0 ? a->d : b->d;
    const uint32_t* y = c > 0 ? b->d : a->d;
    int64_t nx = c > 0 ? na : nb, ny = c > 0 ? nb : na;
    PyAdamasBig* r = alloc_big(nx);
    if (kernel_rt_mag_sub(r->d, x, nx, y, ny) != nx) panic_c("invalid big sub");
    finish_sign(r, nx, c > 0 ? sa : sb);
    return r;
}

int64_t pa_big_cmp(PyAdamasBig* a, PyAdamasBig* b) {
    int sa = b_sign(a), sb = b_sign(b);
    if (sa != sb) return sa < sb ? -1 : 1;
    int64_t c = kernel_rt_mag_cmp(a->d, b_len(a), b->d, b_len(b));
    return sa < 0 ? -c : c;
}
MARK(pa_big_cmp);

PyAdamasBig* pa_big_add(PyAdamasBig* a, PyAdamasBig* b) {
    int sa = b_sign(a), sb = b_sign(b);
    if (sa == 0) { pa_rc_inc(b); return b; }
    if (sb == 0) { pa_rc_inc(a); return a; }
    return add_signed(a, sa, b, sb);
}
MARK(pa_big_add);

PyAdamasBig* pa_big_sub(PyAdamasBig* a, PyAdamasBig* b) {
    int sa = b_sign(a), sb = -b_sign(b);
    if (sa == 0) return pa_big_neg(b);
    if (sb == 0) { pa_rc_inc(a); return a; }
    return add_signed(a, sa, b, sb);
}
MARK(pa_big_sub);

PyAdamasBig* pa_big_mul(PyAdamasBig* a, PyAdamasBig* b) {
    int64_t na = b_len(a), nb = b_len(b);
    if (na == 0 || nb == 0) return alloc_big(0);
    PyAdamasBig* r = alloc_big(na + nb);
    memset(r->d, 0, (size_t)(na + nb) * 4);
    if (kernel_rt_mag_mul(r->d, a->d, na, b->d, nb) != na + nb)
        panic_c("invalid big mul");
    finish_sign(r, na + nb, b_sign(a) * b_sign(b));
    return r;
}
MARK(pa_big_mul);

PyAdamasBig* pa_big_neg(PyAdamasBig* a) {
    int64_t n = b_len(a);
    PyAdamasBig* r = alloc_big(n);
    if (n) memcpy(r->d, a->d, (size_t)n * 4);
    r->nd = -a->nd;
    return r;
}
MARK(pa_big_neg);

PyAdamasBig* pa_big_abs(PyAdamasBig* a) {
    if (a->nd >= 0) { pa_rc_inc(a); return a; }
    return pa_big_neg(a);
}
MARK(pa_big_abs);
