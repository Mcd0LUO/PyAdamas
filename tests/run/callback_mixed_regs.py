# SysV mixed scalar callback: C integer args use %rdi/%rsi/..., float args use %xmm0/%xmm1/...,
# the two register sets are counted independently. The trampoline to PyAdamas convention
# (i-th arg -> i-th integer register) must pick sources by class and write targets by position,
# without a written target clobbering a later-needed integer source. cb_mix (int, float, int, float) moved b/x/y all wrong.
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


# Forward C call with same signature: control, direct-call mixed args unaffected.
print(c.cbm_mix_direct(1, 2.5, 3, 4.5))
# cb_mix: int, float, int, float.
print(c.cbm_mix(mix_cb))
# float first: float, int (target %rdi would clobber integer source %rdi).
print(c.cbm_float_first(float_first_cb))
# two floats then an int.
print(c.cbm_two_floats(two_floats_cb))
# int, float, float, int.
print(c.cbm_int_float_float_int(int_float_float_int_cb))
# int return value + mixed args.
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
