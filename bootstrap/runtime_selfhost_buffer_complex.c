/* P2-06: scalar buffer accessors (elem_kind 0/1/2) and complex arithmetic kernels.
   Complex allocation/abs/str stay in C. */
#include "rt_internal.h"
#include <string.h>

#define PYADAMAS_BUFFER_MAGIC 0x4255464600000001LL

typedef struct {
    int64_t magic;
    void* data;
    int64_t len;
    int64_t elem_kind;
} PyAdamasBuffer;

extern int64_t kernel_rt_buffer_get_i64(const int64_t* data, int64_t i);
extern int64_t kernel_rt_buffer_set_i64(int64_t* data, int64_t i, int64_t v);
extern double kernel_rt_buffer_get_f64(const double* data, int64_t i);
extern int64_t kernel_rt_buffer_set_f64(double* data, int64_t i, double v);
extern int64_t kernel_rt_buffer_get_i32(const uint32_t* data, int64_t i);
extern int64_t kernel_rt_buffer_get_u32(const uint32_t* data, int64_t i);
extern int64_t kernel_rt_buffer_set_u32(uint32_t* data, int64_t i, int64_t v);
extern double kernel_rt_complex_component(int64_t op, double ar, double ai,
                                          double br, double bi, int64_t part);
extern int64_t kernel_rt_complex_eq(double ar, double ai, double br, double bi);
extern int64_t kernel_rt_complex_truth(double ar, double ai);

extern __typeof__(pa_buffer_get_i64) original_pa_buffer_get_i64;
extern __typeof__(pa_buffer_set_i64) original_pa_buffer_set_i64;
extern __typeof__(pa_buffer_get_f64) original_pa_buffer_get_f64;
extern __typeof__(pa_buffer_set_f64) original_pa_buffer_set_f64;
extern __typeof__(pa_complex_add) original_pa_complex_add;
extern __typeof__(pa_complex_sub) original_pa_complex_sub;
extern __typeof__(pa_complex_mul) original_pa_complex_mul;
extern __typeof__(pa_complex_div) original_pa_complex_div;
extern __typeof__(pa_complex_neg) original_pa_complex_neg;
extern __typeof__(pa_complex_conj) original_pa_complex_conj;
extern __typeof__(pa_complex_eq) original_pa_complex_eq;
extern __typeof__(pa_complex_truth) original_pa_complex_truth;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static PyAdamasBuffer* buf_check_idx(void* p, int64_t* idx) {
    PyAdamasBuffer* b = (PyAdamasBuffer*)p;
    if (!b || b->magic != PYADAMAS_BUFFER_MAGIC) panic_c("not a buffer");
    int64_t i = *idx;
    if (i < 0) i += b->len;
    if (i < 0 || i >= b->len) panic_c("buffer index out of range");
    *idx = i;
    return b;
}

int64_t pa_buffer_get_i64(void* p, int64_t i) {
    PyAdamasBuffer* b = buf_check_idx(p, &i);
    if (b->elem_kind == 1) return kernel_rt_buffer_get_i32((const uint32_t*)b->data, i);
    if (b->elem_kind == 2) {
        uint32_t bits = (uint32_t)kernel_rt_buffer_get_u32((const uint32_t*)b->data, i);
        float f;
        memcpy(&f, &bits, sizeof f);
        double d = (double)f;
        int64_t r;
        memcpy(&r, &d, sizeof r);
        return r;
    }
    return kernel_rt_buffer_get_i64((const int64_t*)b->data, i);
}
MARK(pa_buffer_get_i64);

void pa_buffer_set_i64(void* p, int64_t i, int64_t v) {
    PyAdamasBuffer* b = buf_check_idx(p, &i);
    if (b->elem_kind == 1) {
        if (kernel_rt_buffer_set_u32((uint32_t*)b->data, i, v) != 1)
            panic_c("invalid buffer set");
        return;
    }
    if (b->elem_kind == 2) {
        double d;
        memcpy(&d, &v, sizeof d);
        float f = (float)d;
        uint32_t bits;
        memcpy(&bits, &f, sizeof bits);
        if (kernel_rt_buffer_set_u32((uint32_t*)b->data, i, (int64_t)bits) != 1)
            panic_c("invalid buffer set");
        return;
    }
    if (kernel_rt_buffer_set_i64((int64_t*)b->data, i, v) != 1)
        panic_c("invalid buffer set");
}
MARK(pa_buffer_set_i64);

double pa_buffer_get_f64(void* p, int64_t i) {
    PyAdamasBuffer* b = buf_check_idx(p, &i);
    if (b->elem_kind == 2) {
        uint32_t bits = (uint32_t)kernel_rt_buffer_get_u32((const uint32_t*)b->data, i);
        float f;
        memcpy(&f, &bits, sizeof f);
        return (double)f;
    }
    if (b->elem_kind == 1) return (double)kernel_rt_buffer_get_i32((const uint32_t*)b->data, i);
    return kernel_rt_buffer_get_f64((const double*)b->data, i);
}
MARK(pa_buffer_get_f64);

void pa_buffer_set_f64(void* p, int64_t i, double v) {
    PyAdamasBuffer* b = buf_check_idx(p, &i);
    if (b->elem_kind == 2) {
        float f = (float)v;
        uint32_t bits;
        memcpy(&bits, &f, sizeof bits);
        if (kernel_rt_buffer_set_u32((uint32_t*)b->data, i, (int64_t)bits) != 1)
            panic_c("invalid buffer set");
        return;
    }
    if (b->elem_kind == 1) {
        if (kernel_rt_buffer_set_u32((uint32_t*)b->data, i, (int64_t)(int32_t)v) != 1)
            panic_c("invalid buffer set");
        return;
    }
    if (kernel_rt_buffer_set_f64((double*)b->data, i, v) != 1)
        panic_c("invalid buffer set");
}
MARK(pa_buffer_set_f64);

PyAdamasComplex* pa_complex_add(PyAdamasComplex* a, PyAdamasComplex* b) {
    double re = kernel_rt_complex_component(0, a->re, a->im, b->re, b->im, 0);
    double im = kernel_rt_complex_component(0, a->re, a->im, b->re, b->im, 1);
    return pa_complex_new(re, im);
}
MARK(pa_complex_add);

PyAdamasComplex* pa_complex_sub(PyAdamasComplex* a, PyAdamasComplex* b) {
    double re = kernel_rt_complex_component(1, a->re, a->im, b->re, b->im, 0);
    double im = kernel_rt_complex_component(1, a->re, a->im, b->re, b->im, 1);
    return pa_complex_new(re, im);
}
MARK(pa_complex_sub);

PyAdamasComplex* pa_complex_mul(PyAdamasComplex* a, PyAdamasComplex* b) {
    double re = kernel_rt_complex_component(2, a->re, a->im, b->re, b->im, 0);
    double im = kernel_rt_complex_component(2, a->re, a->im, b->re, b->im, 1);
    return pa_complex_new(re, im);
}
MARK(pa_complex_mul);

PyAdamasComplex* pa_complex_div(PyAdamasComplex* a, PyAdamasComplex* b) {
    double d = b->re * b->re + b->im * b->im;
    if (d == 0.0) pa_raise_c("ZeroDivisionError", "complex division by zero");
    double re = kernel_rt_complex_component(3, a->re, a->im, b->re, b->im, 0);
    double im = kernel_rt_complex_component(3, a->re, a->im, b->re, b->im, 1);
    return pa_complex_new(re, im);
}
MARK(pa_complex_div);

PyAdamasComplex* pa_complex_neg(PyAdamasComplex* a) {
    double re = kernel_rt_complex_component(4, a->re, a->im, 0.0, 0.0, 0);
    double im = kernel_rt_complex_component(4, a->re, a->im, 0.0, 0.0, 1);
    return pa_complex_new(re, im);
}
MARK(pa_complex_neg);

PyAdamasComplex* pa_complex_conj(PyAdamasComplex* a) {
    double ar = a ? a->re : 0.0;
    double ai = a ? a->im : 0.0;
    double re = kernel_rt_complex_component(5, ar, ai, 0.0, 0.0, 0);
    double im = kernel_rt_complex_component(5, ar, ai, 0.0, 0.0, 1);
    return pa_complex_new(re, im);
}
MARK(pa_complex_conj);

int64_t pa_complex_eq(PyAdamasComplex* a, PyAdamasComplex* b) {
    return kernel_rt_complex_eq(a->re, a->im, b->re, b->im);
}
MARK(pa_complex_eq);

int64_t pa_complex_truth(PyAdamasComplex* a) {
    return kernel_rt_complex_truth(a->re, a->im);
}
MARK(pa_complex_truth);
