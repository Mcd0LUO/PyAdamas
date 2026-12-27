# C callbacks: PyAdamas functions/closures as C function pointers; the trampoline keeps the closure environment.
cimport cstructabi as c


def add(a: int, b: int) -> int:
    return a + b


def twice(x: float) -> float:
    return x * 2.0


def negate(x: bool) -> bool:
    return not x


print(c.cb_apply(20, 22, add))
print(c.cb_apply_f(2.5, twice))
print(c.cb_apply_i32(-5, 7, add))
print(c.cb_fold(5, add, 0))
print(c.cb_apply_b(False, negate))


# Closure capturing an environment: C only gets the trampoline address; the closure itself is passed in a slot.
def make(k: int):
    def bump(a: int, b: int) -> int:
        return a + b + k

    return bump


f = make(10)
print(c.cb_apply(1, 2, f))

# --- expect ---
# 42
# 5.0
# 2
# 10
# True
# 13
