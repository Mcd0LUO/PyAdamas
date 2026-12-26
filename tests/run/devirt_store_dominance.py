# devirt dominance criterion.
# When a slot holds a function value, only a unique store.slot **dominating** the call site proves uniqueness.
# A parameter slot also has a caller-provided initial value at entry (not in IR): if the store is
# only in one branch, the call site may read that initial value -- must bail out, else wrong direct call.


def dbl(x: int) -> int:
    return x * 2


def plus1(x: int) -> int:
    return x + 1


def apply_cond(use_dbl: int, x: int) -> int:
    # slot store only in a branch -> does not dominate call -> must not devirtualize
    f = plus1
    if use_dbl > 0:
        f = dbl
    return f(x)


def apply_param(f: object, use_dbl: int, x: int) -> int:
    # parameter slot: entry has caller-provided initial value, also must not devirtualize
    if use_dbl > 0:
        f = dbl
    return f(x)


print(apply_cond(1, 10))
print(apply_cond(0, 10))
print(apply_param(plus1, 1, 10))
print(apply_param(plus1, 0, 10))

# control: global written once + direct call should work normally (output unrelated to above)
g = dbl
print(g(21))
# --- expect ---
# 20
# 11
# 20
# 11
# 42
