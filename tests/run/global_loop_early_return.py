# gpromote must not skip the global writeback when a loop returns early.
g = 0


def f(n):
    global g
    i = 0
    while i < n:
        g += 1
        if g == 2:
            return g
        i += 1
        a0 = i * 3 + 1
        a1 = a0 * a0 + i
        a2 = a1 - a0 + i
        a3 = a2 * 2 + a1
        a4 = a3 - a2 + a0
        a5 = a4 * 3 + a3
        a6 = a5 - a4 + a2
        a7 = a6 * 2 + a5
        a8 = a7 - a6 + a3
        a9 = a8 * 3 + a7
        a10 = a9 - a8 + a4
        a11 = a10 * 2 + a9
        a12 = a11 - a10 + a5
        a13 = a12 * 3 + a11
        a14 = a13 - a12 + a6
        a15 = a14 * 2 + a13
    return g + a15


print(f(5))
print(g)

# --- expect ---
# 2
# 2
