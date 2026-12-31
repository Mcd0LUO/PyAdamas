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


def ints7_cb(a: int, b: int, x: int, y: int, z: int, w: int, last: int) -> int:
    ok = (a == 1 and b == 2 and x == 3 and y == 4 and z == 5 and w == 6 and last == 7)
    print(ok)
    return a + b + x + y + z + w + last


def floats9_cb(a: float, b: float, x: float, y: float, z: float,
               w: float, u: float, v: float, last: float) -> float:
    ok = (a == 0.5 and b == 1.5 and x == 2.5 and y == 3.5 and z == 4.5 and
          w == 5.5 and u == 6.5 and v == 7.5 and last == 8.5)
    print(ok)
    return a + b + x + y + z + w + u + v + last


def spill_order_cb(f0: float, f1: float, f2: float, f3: float, f4: float,
                   f5: float, f6: float, f7: float, f8: float,
                   a0: int, a1: int, a2: int, a3: int, a4: int, a5: int,
                   a6: int) -> float:
    ok = (f0 == 1.0 and f1 == 2.0 and f2 == 3.0 and f3 == 4.0 and
          f4 == 5.0 and f5 == 6.0 and f6 == 7.0 and f7 == 8.0 and f8 == 9.0 and
          a0 == 11 and a1 == 12 and a2 == 13 and a3 == 14 and a4 == 15 and
          a5 == 16 and a6 == 17)
    print(ok)
    return f8 + a6


print(c.cbm_ints7(ints7_cb))
print(c.cbm_floats9(floats9_cb))
print(c.cbm_spill_order(spill_order_cb))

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
# True
# 28
# True
# 40.5
# True
# 26.0
