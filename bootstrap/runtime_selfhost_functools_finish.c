/* functools.reduce wrappers and closure trampolines closing runtime/rt_functools.c
   (4/4 exports). Start index and empty-iterable error decisions run as kernels. */
#include "rt_internal.h"

extern int64_t kernel_rt_reduce_start(int64_t has_init, int64_t length);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

/* Closure ABI trampoline: passes closure pointer in %r10 and forwards callback args.
   C callers use the platform C ABI while generated bodies expect the PyAdamas register ABI. */
/* Map Win64 C ABI args (fn in rcx, ints in rdx/r8, floats in xmm1/xmm2) to body ABI (rdi/rcx, xmm0/xmm1). */
#if defined(_WIN32)
__asm__(
    ".text\n"
    ".globl pa_call2\n"
    ".globl pilot_pa_call2\n"
    PA_TYPE_FUNC(pa_call2)
    PA_TYPE_FUNC(pilot_pa_call2)
    "pa_call2:\n"
    "pilot_pa_call2:\n"
    "\tmovq %rcx, %r10\n"
    "\tmovq (%rcx), %r11\n"
    "\tmovq %rdx, %rcx\n"
    "\tmovq %r8, %rdx\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call2));
#else
__asm__(
    ".text\n"
    ".globl pa_call2\n"
    ".globl pilot_pa_call2\n"
    PA_TYPE_FUNC(pa_call2)
    PA_TYPE_FUNC(pilot_pa_call2)
    "pa_call2:\n"
    "pilot_pa_call2:\n"
    "\tmovq %rdi, %r10\n"
    "\tmovq (%rdi), %r11\n"
    "\tmovq %rsi, %rdi\n"
    "\tmovq %rdx, %rsi\n"
    "\txorl %eax, %eax\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call2));
#endif

extern int64_t pa_call2(void* fn, int64_t a, int64_t b);
extern double pa_call2_f(void* fn, double a, double b);
/* Pass double bit patterns in integer registers and move %rax back to %xmm0 per unified closure ABI. */
#if defined(_WIN32)
__asm__(
    ".text\n"
    ".globl pa_call2_f\n"
    ".globl pilot_pa_call2_f\n"
    PA_TYPE_FUNC(pa_call2_f)
    PA_TYPE_FUNC(pilot_pa_call2_f)
    "pa_call2_f:\n"
    "pilot_pa_call2_f:\n"
    "\tsubq $8, %rsp\n"
    "\tmovq %rcx, %r10\n"
    "\tmovq (%rcx), %r11\n"
    "\tmovq %xmm1, %rcx\n"
    "\tmovq %xmm2, %rdx\n"
    "\txorl %eax, %eax\n"
    "\tcall *%r11\n"
    "\tmovq %rax, %xmm0\n"
    "\taddq $8, %rsp\n"
    "\tret\n"
    PA_SIZE_FUNC(pa_call2_f));
#else
__asm__(
    ".text\n"
    ".globl pa_call2_f\n"
    ".globl pilot_pa_call2_f\n"
    PA_TYPE_FUNC(pa_call2_f)
    PA_TYPE_FUNC(pilot_pa_call2_f)
    "pa_call2_f:\n"
    "pilot_pa_call2_f:\n"
    "\tsubq $8, %rsp\n"
    "\tmovq %rdi, %r10\n"
    "\tmovq (%rdi), %r11\n"
    "\tmovq %xmm0, %rdi\n"
    "\tmovq %xmm1, %rsi\n"
    "\txorl %eax, %eax\n"
    "\tcall *%r11\n"
    "\tmovq %rax, %xmm0\n"
    "\taddq $8, %rsp\n"
    "\tret\n"
    PA_SIZE_FUNC(pa_call2_f));
#endif

/* acc owns one reference across iterations; release the previous value on each step. */
int64_t pa_functools_reduce(void* fn, PyAdamasList* xs, int64_t init, int64_t has_init) {
    if (!fn) pa_raise_c("TypeError", "reduce() arg 1 must be a function");
    int64_t n = xs ? xs->len : 0;
    int64_t start = kernel_rt_reduce_start(has_init, n);
    if (start < 0)
        pa_raise_c("TypeError", "reduce() of empty iterable with no initial value");
    if (n == 0) {
        pa_rc_inc_unknown(init);
        return init;
    }
    int64_t acc;
    int64_t i;
    if (start == 0) {
        acc = init;
        i = 0;
    } else {
        acc = xs->data[0];
        i = 1;
    }
    pa_rc_inc_unknown(acc);
    for (; i < xs->len; ++i) {
        int64_t nx = pa_call2(fn, acc, xs->data[i]);
        pa_rc_dec_unknown(acc);
        acc = nx;
    }
    return acc;
}
MARK(pa_functools_reduce);

/* Float variant: elements hold double bit patterns, callback uses xmm registers. */
double pa_functools_reduce_f(void* fn, PyAdamasList* xs, double init, int64_t has_init) {
    if (!fn) pa_raise_c("TypeError", "reduce() arg 1 must be a function");
    int64_t n = xs ? xs->len : 0;
    int64_t start = kernel_rt_reduce_start(has_init, n);
    if (start < 0)
        pa_raise_c("TypeError", "reduce() of empty iterable with no initial value");
    if (n == 0) return init;
    double* d = (double*)xs->data;
    double acc;
    int64_t i;
    if (start == 0) {
        acc = init;
        i = 0;
    } else {
        acc = d[0];
        i = 1;
    }
    for (; i < xs->len; ++i) acc = pa_call2_f(fn, acc, d[i]);
    return acc;
}
MARK(pa_functools_reduce_f);
