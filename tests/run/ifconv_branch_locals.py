# Regression for O2 slot-register alias clobber exposed by ifconv tail merges.
# The original branch-local shape (constant branch + flag branch + dead store)
# and its nearby variants must match CPython at O0/O2 and pass-limited O2.


def branch_step(flag: int, x: int) -> int:
    a: int = 1
    a = 2
    if 2 < 3:
        b: int = x + a
    else:
        b = x - a
    if flag > 0:
        c: int = b * 2
    else:
        c = b + 3
    d: int = c + c
    e: int = d + 1
    f: int = e + e
    return b + f


def branch_loop(n: int) -> int:
    total: int = 0
    i: int = 0
    while i < n:
        x: int = (i * 19 + 5) % 101
        flag: int = i % 2
        total = (total + branch_step(flag, x)) % 1000003
        i = i + 1
    return total


def branch_step_no_dead(flag: int, x: int) -> int:
    a: int = 2
    if 2 < 3:
        b: int = x + a
    else:
        b = x - a
    if flag > 0:
        c: int = b * 2
    else:
        c = b + 3
    d: int = c + c
    e: int = d + 1
    f: int = e + e
    return b + f


def loop_no_dead(n: int) -> int:
    total: int = 0
    i: int = 0
    while i < n:
        x: int = (i * 19 + 5) % 101
        flag: int = i % 2
        total = (total + branch_step_no_dead(flag, x)) % 1000003
        i = i + 1
    return total


def branch_step_no_const_if(flag: int, x: int) -> int:
    a: int = 1
    a = 2
    if flag > 0:
        b: int = x + a
    else:
        b = x - a
    if flag > 0:
        c: int = b * 2
    else:
        c = b + 3
    d: int = c + c
    e: int = d + 1
    f: int = e + e
    return b + f


def loop_no_const_if(n: int) -> int:
    total: int = 0
    i: int = 0
    while i < n:
        x: int = (i * 19 + 5) % 101
        flag: int = i % 2
        total = (total + branch_step_no_const_if(flag, x)) % 1000003
        i = i + 1
    return total


def branch_step_one_if(flag: int, x: int) -> int:
    a: int = 2
    if flag > 0:
        b: int = x + a
    else:
        b = x - a
    c: int = b * 2
    d: int = c + c
    e: int = d + 1
    f: int = e + e
    return b + f


def loop_one_if(n: int) -> int:
    total: int = 0
    i: int = 0
    while i < n:
        x: int = (i * 19 + 5) % 101
        flag: int = i % 2
        total = (total + branch_step_one_if(flag, x)) % 1000003
        i = i + 1
    return total


def branch_step_float(flag: int, x: float) -> float:
    a: float = 1.0
    a = 2.0
    if 2 < 3:
        b: float = x + a
    else:
        b = x - a
    if flag > 0:
        c: float = b * 2.0
    else:
        c: float = b + 3.0
    d: float = c + c
    e: float = d + 1.0
    f: float = e + e
    return b + f


def loop_float(n: int) -> float:
    total: float = 0.0
    i: int = 0
    while i < n:
        x: float = float((i * 19 + 5) % 101)
        flag: int = i % 2
        total = (total + branch_step_float(flag, x)) % 1000003.0
        i = i + 1
    return total


print(branch_loop(100))
print(loop_no_dead(100))
print(loop_no_const_if(100))
print(loop_one_if(100))
print(loop_float(100))

# --- expect ---
# 36619
# 36619
# 35619
# 44867
# 36619.0
