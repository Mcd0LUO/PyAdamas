# Buffer loop BCE unchecked fast path regression:
# buffer[float] and buffer[i32] loops promoted from _h to branchless _u,
# while buffer[f32] keeps runtime elem_kind handling, and n=0/1/reassigned work.

def f64_sum(n: int) -> float:
    a = buffer(n)
    for i in range(len(a)):
        a[i] = float(i) * 1.5
    s: float = 0.0
    for i in range(len(a)):
        s += a[i]
    return s


def i32_sum(n: int) -> int:
    b = buffer_i32(n)
    j: int = 0
    while j < len(b):
        b[j] = j * 3 - 5
        j += 1
    tot: int = 0
    for k in range(len(b)):
        tot += b[k]
    return tot


def two_bufs(n: int) -> float:
    x = buffer(n)
    y = buffer(n)
    for i in range(len(x)):
        x[i] = float(i + 1)
    for i in range(len(y)):
        y[i] = float((i + 1) * 2)
    s: float = 0.0
    for i in range(len(x)):
        s += x[i]
    for i in range(len(y)):
        s += y[i]
    return s


def f32_check(n: int) -> float:
    f = buffer_f32(n)
    for i in range(len(f)):
        f[i] = float(i) + 0.25
    s: float = 0.0
    for i in range(len(f)):
        s += f[i]
    return s


def reassigned(n: int, m: int) -> float:
    a = buffer(n)
    a = buffer(m)
    for i in range(len(a)):
        a[i] = float(i + 2)
    s: float = 0.0
    for i in range(len(a)):
        s += a[i]
    return s


print(f64_sum(0), f64_sum(1), f64_sum(8))
print(i32_sum(0), i32_sum(1), i32_sum(8))
print(two_bufs(4))
print(f32_check(4))
print(reassigned(2, 5))

# --- expect ---
# 0.0 0.0 42.0
# 0 -5 44
# 30.0
# 7.0
# 20.0
