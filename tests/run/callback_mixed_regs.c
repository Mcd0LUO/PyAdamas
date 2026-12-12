/* callback_mixed_regs.c —— SysV 混合标量回调 ABI 回归
 *
 * C 侧整数实参走 %rdi/%rsi/...，浮点实参走 %xmm0/%xmm1/...，两套独立。
 * 跳板把 C 侧实参搬到 PyAdamas 统一约定（第 i 个实参 -> 第 i 个整型寄存器）
 * 时，必须按类别取源、按位置写目标；先写的目标还不能覆盖后面要用的整数源。
 */

double cbm_mix_direct(long a, double b, long c, double d) {
    return a + b + c + d;
}

/* 第二轮 cb_mix：int, float, int, float。整数源 %rdi/%rsi，
 * 浮点源 %xmm0/%xmm1；统一目标 %rdi/%rsi/%rdx/%rcx。 */
double cbm_mix(double (*fn)(long, double, long, double)) {
    return fn(1, 2.5, 3, 4.5);
}

/* 浮点在前：double, long。整数源 %rdi 会被第一个浮点的目标 %rdi 覆盖。 */
double cbm_float_first(double (*fn)(double, long)) {
    return fn(0.5, 7);
}

/* 两个浮点后跟整数：源 %xmm0/%xmm1/%rdi，目标 %rdi/%rsi/%rdx。 */
double cbm_two_floats(double (*fn)(double, double, long)) {
    return fn(1.25, 2.75, 9);
}

/* 整数、浮点、浮点、整数：整数源 %rdi/%rsi，浮点源 %xmm0/%xmm1。 */
double cbm_int_float_float_int(double (*fn)(long, double, double, long)) {
    return fn(10, 1.5, 2.5, 20);
}

/* 整数返回值 + 混合实参：回调返回值从 %rax 取。 */
long cbm_int_ret(long (*fn)(long, double, long)) {
    return fn(4, 0.25, 6);
}
