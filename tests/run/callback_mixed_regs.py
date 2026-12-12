# SysV 混合标量回调：C 侧整数实参走 %rdi/%rsi/...，浮点实参走 %xmm0/%xmm1/...，
# 两套寄存器独立计数。跳板搬到 PyAdamas 统一约定（第 i 个实参 -> 第 i 个整型
# 寄存器）时必须按类别取源、按位置写目标，且不能先写的目标覆盖后面还要用的
# 整数源。第二轮 cb_mix（int, float, int, float）曾把 b/x/y 全部搬错。
cimport callback_mixed_regs as c


def mix_cb(a: int, b: float, x: int, y: float) -> float:
    print(a == 1, b == 2.5, x == 3, y == 4.5)
    return a + b + x + y


def float_first_cb(a: float, b: int) -> float:
    print(a == 0.5, b == 7)
    return a * b


def two_floats_cb(a: float, b: float, x: int) -> float:
    print(a == 1.25, b == 2.75, x == 9)
    return a + b + x


def int_float_float_int_cb(a: int, b: float, x: float, y: int) -> float:
    print(a == 10, b == 1.5, x == 2.5, y == 20)
    return a + b + x + y


def int_ret_cb(a: int, b: float, x: int) -> int:
    print(a == 4, b == 0.25, x == 6)
    return a * 100 + x


# 同签名的正向 C 调用：对照，确认直调侧的混合传参不受影响。
print(c.cbm_mix_direct(1, 2.5, 3, 4.5))
# 第二轮 cb_mix：int, float, int, float。
print(c.cbm_mix(mix_cb))
# 浮点在前：float, int（目标 %rdi 会覆盖整数源 %rdi）。
print(c.cbm_float_first(float_first_cb))
# 两个浮点后跟整数。
print(c.cbm_two_floats(two_floats_cb))
# 整数、浮点、浮点、整数。
print(c.cbm_int_float_float_int(int_float_float_int_cb))
# 整数返回值 + 混合实参。
print(c.cbm_int_ret(int_ret_cb))

# --- expect ---
# 11.0
# True True True True
# 11.0
# True True
# 3.5
# True True True
# 13.0
# True True True True
# 34.0
# True True True
# 406
