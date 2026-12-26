# while loop "invariant upper bound => index upper bound" analysis (PYADAMAS_WHILE_BCE) regression.
#
# When while i < n with n invariant in loop and i starts at 0 increments by 1 each round, bounds check for base[i] at body entry
# is eliminated (same as for-range BCE). This case pins semantic equivalence:
#   1. queue advance shape (read + overwrite + truncate);
#   2. empty table / single element boundaries;
#   3. while modifying length in body (falls back to checked path);
#   4. multi-block loop body / continue;
#   5. tuple field access mixed with while + len.

def q1() -> int:
    pending = []
    done = 0
    for t in range(50):
        if t % 3 == 0:
            pending.append((t, t % 5 + 1))
        head = 0
        n = len(pending)
        while head < n:
            item = pending[head]
            if item[0] + item[1] <= t:
                done += 1
                head += 1
            else:
                break
        if head > 0:
            rest = []
            for k in range(head, n):
                rest.append(pending[k])
            pending = rest
    return done + len(pending)
print("q1", q1())

def q2() -> int:
    a = []
    s = 0
    i = 0
    n = len(a)
    while i < n:
        s += a[i]
        i += 1
    a = [7]
    i = 0
    n = len(a)
    while i < n:
        s += a[i]
        i += 1
    return s
print("q2", q2())

def q3() -> int:
    a = [1, 2, 3]
    i = 0
    s = 0
    n = len(a)
    while i < n:
        s += a[i]
        if i == 1:
            a.append(9)
        i += 1
    return s + len(a)
print("q3", q3())

def q4() -> int:
    a = [1, 2, 3, 4, 5]
    i = 0
    n = len(a)
    s = 0
    while i < n:
        if i % 2 == 0:
            i += 1
            continue
        s += a[i]
        i += 1
    return s
print("q4", q4())

def q5() -> int:
    pairs = []
    for t in range(10):
        pairs.append((t, t * t))
    i = 0
    n = len(pairs)
    s = 0
    while i < n:
        p = pairs[i]
        s += p[0] + p[1]
        i += 1
    return s
print("q5", q5())
# --- expect ---
# q1 17
# q2 7
# q3 10
# q4 6
# q5 330
