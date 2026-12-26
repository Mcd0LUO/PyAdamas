# pyadamas: loop-opt
# pyadamas: bce
# BCE extension (PYADAMAS_BCE) semantic regression: arbitrary positive-coefficient affine indexing + list[float]
# kind4 guard merging + non-zero IV initial value (range(i+1, n) shape) loop versioning.
#
# Every case covers both "guard passes (unchecked clone)" and "guard fails (fallback to
# checked loop)": out-of-bounds/negative index/variable length changes must still raise IndexError
# or wrap per CPython semantics; the cloned loop must not compute wrong values. Output compared byte-for-byte with CPython.


def nbody_like() -> int:
    # nbody shape: list[float] (kind4) + coeff=7; inner j loop IV starts at i+1
    # (non-zero loop invariant), body has 24 indexed accesses (18 reads + 6 writes).
    b = []
    for i in range(35):
        b.append(float(i))
    acc = 0.0
    for _ in range(3):
        for i in range(5):
            for j in range(i + 1, 5):
                dx = b[i * 7] - b[j * 7]
                dy = b[i * 7 + 1] - b[j * 7 + 1]
                dz = b[i * 7 + 2] - b[j * 7 + 2]
                d2 = dx * dx + dy * dy + dz * dz
                mag = 1.0 / (d2 + 1.0)
                b[i * 7 + 3] += dx * b[j * 7 + 6] * mag
                b[i * 7 + 4] += dy * b[j * 7 + 6] * mag
                b[i * 7 + 5] += dz * b[j * 7 + 6] * mag
                b[j * 7 + 3] -= dx * b[i * 7 + 6] * mag
                b[j * 7 + 4] -= dy * b[i * 7 + 6] * mag
                b[j * 7 + 5] -= dz * b[i * 7 + 6] * mag
                acc += dx + dy + dz
    # Shape 2: coeff=7, constant bound=5, constant initial value 0, single loop (9 accesses).
    for i in range(5):
        b[i * 7 + 3] = b[i * 7 + 3] + 0.25
        b[i * 7 + 6] = b[i * 7 + 6] - 0.5
    total = 0
    for i in range(5):
        total += int(b[i * 7 + 3] * 4.0) + int(b[i * 7 + 6] * 2.0)
    return total + int(acc)


def affine_int() -> int:
    # list[int] (kind0) + coeff=7 + constant bound: guard should pass.
    a = []
    for i in range(40):
        a.append(i)
    s = 0
    for i in range(5):
        a[i * 7 + 3] = a[i * 7 + 3] + 1
        s += (a[i * 7] + a[i * 7 + 1] + a[i * 7 + 2] +
              a[i * 7 + 3] + a[i * 7 + 4] + a[i * 7 + 5])
    return s


def dyn_bound(n: int) -> int:
    # Runtime bound + coeff=1: guard proves (n-1) < len.
    a = []
    for i in range(n):
        a.append(i * 2)
    s = 0
    for i in range(n):
        s += a[i * 1] + a[i * 1 + 0]
    return s


def oob_upper() -> str:
    # Upper-bound counterexample: coeff=7 range max index exceeds len, guard must fail and fall back to checked loop.
    a = [10] * 20
    try:
        for i in range(6):
            a[i * 7 + 3] = i
    except IndexError:
        return "IndexError"
    return "no"


def oob_small_len() -> str:
    # Constant bound=5 but len is only 3: guard's "max index < len" fails.
    a = [1, 2, 3]
    try:
        for i in range(5):
            a[i * 2] = i
    except IndexError:
        return "IndexError"
    return "no"


def neg_offset_wrap() -> int:
    # Negative constant offset (cst<0): extension path conservatively rejects, falls back to checked loop
    # and follows CPython negative index wrap semantics (-2 -> len-2).
    a = []
    for i in range(35):
        a.append(i)
    s = 0
    for i in range(5):
        s += a[i * 7 - 2]
    return s


def oob_dense() -> str:
    # Dense loop (24 accesses) but len below guard upper bound: guard fails, falls back to checked loop,
    # the out-of-bounds iteration still raises IndexError per CPython semantics.
    b = []
    for i in range(30):
        b.append(float(i))
    try:
        for i in range(5):
            for j in range(i + 1, 5):
                dx = b[i * 7] - b[j * 7]
                dy = b[i * 7 + 1] - b[j * 7 + 1]
                dz = b[i * 7 + 2] - b[j * 7 + 2]
                d2 = dx * dx + dy * dy + dz * dz
                mag = 1.0 / (d2 + 1.0)
                b[i * 7 + 3] += dx * b[j * 7 + 6] * mag
                b[i * 7 + 4] += dy * b[j * 7 + 6] * mag
                b[i * 7 + 5] += dz * b[j * 7 + 6] * mag
                b[j * 7 + 3] -= dx * b[i * 7 + 6] * mag
                b[j * 7 + 4] -= dy * b[i * 7 + 6] * mag
                b[j * 7 + 5] -= dz * b[i * 7 + 6] * mag
    except IndexError:
        return "IndexError"
    return "no"


def neg_oob() -> str:
    # Negative index out of bounds (-100 < -len): must still raise IndexError.
    a = []
    for i in range(10):
        a.append(i)
    try:
        for i in range(3):
            a[i * 7 - 100] = 0
    except IndexError:
        return "IndexError"
    return "no"


def kind_mixed() -> int:
    # Two base slots in the same loop with different element kinds (kind0 int / kind4 float): guard each slot
    # separately, both inline store fast paths must be correct.
    a = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
    b = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5,
         8.5, 9.5, 10.5, 11.5, 12.5, 13.5, 14.5, 15.5]
    total = 0
    for i in range(8):
        a[i * 2] = a[i * 2] + 1
        b[i * 2 + 1] = b[i * 2 + 1] + 0.5
        total += a[i * 2] + int(b[i * 2 + 1] * 2.0)
    return total


def grows(a: list, n: int) -> int:
    # append in loop body: len is not loop-invariant => shape analysis rejects versioning.
    for i in range(n):
        a.append(i)
        a[i] = a[i] + 1
    return len(a)


def push(a: list, v: int) -> None:
    a.append(v)


def grows_call(a: list, n: int) -> int:
    # Calling a shape-changing function in the loop body => cannot version.
    for i in range(n):
        push(a, i)
        a[i] = a[i] + 1
    return len(a)


def len_change() -> int:
    a = []
    r = grows(a, 10)
    b = []
    r2 = grows_call(b, 7)
    return r + r2 + a[9] + b[6]


print(nbody_like())
print(affine_int())
print(dyn_bound(12))
print(dyn_bound(0))
print(oob_upper())
print(oob_small_len())
print(oob_dense())
print(neg_offset_wrap())
print(neg_oob())
print(kind_mixed())
print(len_change())

# --- expect ---
# -762
# 500
# 264
# 0
# IndexError
# IndexError
# IndexError
# 95
# IndexError
# 216
# 34
