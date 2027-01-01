/* callback_mixed_regs.c -- SysV mixed-scalar callback ABI regression
 *
 * C-side integer arguments use %rdi/%rsi/..., float arguments use %xmm0/%xmm1/..., two independent sets.
 * When the trampoline moves C-side arguments to the PyAdamas unified convention (arg i -> integer register i)
 * it must pick sources by class and write targets by position; a target written first must not clobber
 * integer sources needed later.
 */

#include <stdint.h>

double cbm_mix_direct(int64_t a, double b, int64_t c, double d) {
    return a + b + c + d;
}

/* Second round cb_mix: int, float, int, float. Integer sources %rdi/%rsi,
 * float sources %xmm0/%xmm1; unified targets %rdi/%rsi/%rdx/%rcx. */
double cbm_mix(double (*fn)(int64_t, double, int64_t, double)) {
    return fn(1, 2.5, 3, 4.5);
}

/* Float first: double, int64_t. Integer source %rdi is clobbered by the first float's target %rdi. */
double cbm_float_first(double (*fn)(double, int64_t)) {
    return fn(0.5, 7);
}

/* Two floats then an integer: sources %xmm0/%xmm1/%rdi, targets %rdi/%rsi/%rdx. */
double cbm_two_floats(double (*fn)(double, double, int64_t)) {
    return fn(1.25, 2.75, 9);
}

/* int, float, float, int: integer sources %rdi/%rsi, float sources %xmm0/%xmm1. */
double cbm_int_float_float_int(double (*fn)(int64_t, double, double, int64_t)) {
    return fn(10, 1.5, 2.5, 20);
}

/* Integer return value + mixed arguments: the callback return value comes from %rax. */
int64_t cbm_int_ret(int64_t (*fn)(int64_t, double, int64_t)) {
    return fn(4, 0.25, 6);
}

/* Seventh integer argument is passed on the stack. */
int64_t cbm_ints7(int64_t (*fn)(int64_t, int64_t, int64_t, int64_t, int64_t, int64_t, int64_t)) {
    return fn(1, 2, 3, 4, 5, 6, 7);
}

/* Ninth floating argument is passed on the stack. */
double cbm_floats9(double (*fn)(double, double, double, double, double,
                                double, double, double, double)) {
    return fn(0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5);
}

/* Mixed stack args: the spilled float precedes the spilled integer. */
double cbm_spill_order(double (*fn)(double, double, double, double, double,
                                    double, double, double, double,
                                    int64_t, int64_t, int64_t, int64_t, int64_t, int64_t, int64_t)) {
    return fn(1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0,
              11, 12, 13, 14, 15, 16, 17);
}
