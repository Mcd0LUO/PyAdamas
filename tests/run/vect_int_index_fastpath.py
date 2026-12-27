# 32-bit guard fast path for general vectorized int64 index arithmetic (0.418).
#
# Vector body int64 index arithmetic like `(i+j)*(i+j+1)//2 + i + 1`, after the entry guard
# (n <= K and every invariant 0 <= inv < K, K found by binary search on the upper bound) proves all values
# lie in [0, 2^31), uses single pmuludq for multiply, single psrlq for //2^m, and pshufd+cvtdq2pd for i64->f64;
# if the guard fails it jumps to the scalar tail (semantics bit-identical with scalar).
#
# Covers: small n passing the guard, extreme values near the K boundary (i+j near 65534 / 2^31 boundary),
# guard failure (large invariants / negatives / n > K), mixed with reduction, mixed // 2 and % 2,
# int->float without multiply (takes the original path), Sub (may be negative, takes the original path).


def fast_small(n: int) -> int:
    total = 0.0
    for i in range(n):
        for j in range(n):
            total += 1.0 / (((i + j) * (i + j + 1) // 2) + i + 1)
    return int(total * 1000000.0)


def fast_boundary(i0: int, n: int) -> int:
    # When the guard passes (i0 < K, n <= K), deliberately push (i+j) to about 65534:
    # value = 65534*65535//2 + 32767 + 1 = 2147418113 < 2^31-1, still inside the fast path.
    total = 0
    for j in range(n):
        total += ((i0 + j) * (i0 + j + 1) // 2) + i0 + 1
    return total


def fast_neg(i0: int, n: int) -> int:
    # Negative invariant -> guard fails -> scalar path; the value itself is still exactly representable in i64.
    total = 0
    for j in range(n):
        total += ((i0 + j) * (i0 + j + 1) // 2) + i0 + 1
    return total


def guard_fail_big(i0: int, n: int) -> int:
    # Invariant >= K -> guard fails -> scalar (exact in i64).
    total = 0
    for j in range(n):
        total += ((i0 + j) * (i0 + j + 1) // 2) + i0 + 1
    return total


def guard_fail_n(n: int) -> int:
    # n > K -> guard fails -> scalar; the value itself is < 2^31 (otherwise scalar would also overflow i64 semantics).
    total = 0
    for i in range(n):
        total += (i * (i + 1) // 2) + i + 1
    return total


def div_mod_mix(n: int) -> int:
    total = 0
    for i in range(n):
        total += ((i * i) // 2) % 2
    return total


def reduction_mix(n: int) -> int:
    v = []
    for _ in range(n):
        v.append(1.0)
    total = 0.0
    for i in range(n):
        acc = 0.0
        for j in range(n):
            acc += 1.0 / (((i + j) * (i + j + 1) // 2) + i + 1) * v[j]
        total += acc
    return int(total * 1000000.0)


def no_mul(n: int) -> int:
    # int->float without multiply: no guard cost, original conversion path.
    total = 0.0
    for i in range(n):
        total += float(i)
    return int(total)


def sub_expr(n: int) -> int:
    # Sub may be negative -> non-negativity does not hold -> no fast path.
    total = 0
    for i in range(n):
        total += i - 3
    return total


print("fast_small", fast_small(40))
print("fast_boundary", fast_boundary(32767, 32768))
print("fast_neg", fast_neg(-10, 30))
print("guard_fail_big", guard_fail_big(1000000, 30))
print("guard_fail_n", guard_fail_n(40000))
print("div_mod_mix", div_mod_mix(100))
print("reduction_mix", reduction_mix(60))
print("no_mul", no_mul(100))
print("sub_expr", sub_expr(100))

# --- expect ---
# fast_small 7875918
# fast_boundary 41047897243648
# fast_neg 1225
# guard_fail_big 15000480004525
# guard_fail_n 10667466680000
# div_mod_mix 0
# reduction_mix 8686634
# no_mul 4950
# sub_expr 4650
