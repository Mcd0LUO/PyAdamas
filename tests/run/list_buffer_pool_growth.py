# List buffer pool growth regression: cross-class growth / cap raise / bitmap reuse / sort temp area /
# oversized tables fallback outside pool / clear then regrow / GC cyclic lists. Pool blocks are reused across rounds; old contents must not
# leak into data / bitmap semantics; GC sweep frees directly without the pool.

def lcg(seed: int) -> int:
    # 32-bit LCG: product < 2^61, integer sequences agree on both sides.
    return (seed * 1103515245 + 12345) % 2147483648

def churn_tuples(rounds: int) -> int:
    # kind-1 tuple table: 500 elements use a 4000B buffer, above the old 512B pool class. From round two the first growth
    # should pop the large block returned by the previous round's destruction, cap set in one step; contents verified each round.
    s = 0
    for r in range(rounds):
        xs = []
        x = r + 1
        for i in range(500):
            x = lcg(x)
            a = x % 1000
            x = lcg(x)
            b = x % 1000
            xs.append((a, b, a + b))
        xs.sort()
        if len(xs) != 500:
            return -1
        # Tuple sort is lexicographic by element (previously machine-word/pointer order ~ no-op;
        # same for sort_struct) -- checksum is order-independent, so output is unchanged before and after the fix.
        for t in xs:
            s += t[0] + t[1] + t[2]
    return s

def churn_mixed(rounds: int) -> int:
    # kind-2 mixed table (list[object] -> bitmap): bitmap blocks enter the pool on destroy and are reused next round,
    # old bits must be cleared/rewritten semantically. Alternates with churn_tuples so pool blocks cross-use as data/bitmap.
    s = 0
    for r in range(rounds):
        xs: list[object] = []
        for i in range(200):
            if i % 3 == 0:
                xs.append(str(i % 50))
            else:
                xs.append(i)
        if len(xs) != 200:
            return -1
        for v in xs:
            s += len(str(v))
        xs.clear()
        # Clear then regrow: bitmap reuses old blocks, append rewrites bits in [0,len).
        for i in range(150):
            if i % 2 == 0:
                xs.append(i * 2)
            else:
                xs.append("v" + str(i % 20))
        if len(xs) != 150:
            return -2
        for v in xs:
            s += len(str(v))
    return s

def sort_checks() -> int:
    # Sort temp area enters the pool: n>64 triggers timsort tmp; boundaries 0/1/2/64/65 all covered.
    s = 0
    for n in [0, 1, 2, 64, 65, 500]:
        xs = []
        x = 7
        for i in range(n):
            x = lcg(x)
            xs.append(x % 100000)
        xs.sort()
        ok = 1
        for i in range(1, n):
            if xs[i - 1] > xs[i]:
                ok = 0
        s += ok * 1000 + n
        if n > 0:
            s += xs[0] + xs[n - 1]
    fs = []
    x = 3
    for i in range(300):
        x = lcg(x)
        fs.append((x % 10000) / 7.0)
    fs.sort()
    for i in range(1, 300):
        if fs[i - 1] > fs[i]:
            s -= 1
    s += int(fs[0] * 100) + int(fs[299] * 100)
    ss = []
    for i in range(300):
        ss.append("k" + str((i * 37) % 300))
    ss.sort()
    for i in range(1, 300):
        if ss[i - 1] > ss[i]:
            s -= 1
    s += len(ss[0]) + len(ss[299])
    return s

def mod7(v: int) -> int:
    return v % 7

def sorted_key_checks() -> int:
    # sorted(key=): key precomputed in the generation loop, sort body calls no user code.
    # Stability: equal keys keep original relative order.
    xs = []
    for i in range(200):
        xs.append(i)
    ys = sorted(xs, key=mod7)
    s = 0
    for i in range(1, 200):
        if mod7(ys[i - 1]) > mod7(ys[i]):
            return -1
        if mod7(ys[i - 1]) == mod7(ys[i]) and ys[i - 1] >= ys[i]:
            return -2
    s += ys[0] + ys[199]
    ws = []
    for i in range(50):
        ws.append(str(i * i))
    zs = sorted(ws, key=len)
    for i in range(1, 50):
        if len(zs[i - 1]) > len(zs[i]):
            return -3
    s += len(zs) + len(zs[49])
    return s

def big_list() -> int:
    # 3000 elements: cap chain to 4096 elements (32KB) exceeds the 8192B pool limit, uses off-pool
    # malloc/realloc fallback; sort tmp of 1501 elements is off-pool too.
    xs = []
    for i in range(3000):
        xs.append(i * 3 - 1)
    if len(xs) != 3000:
        return -1
    for i in range(3000):
        if xs[i] != i * 3 - 1:
            return -2
    xs.sort()
    for i in range(1, 3000):
        if xs[i - 1] > xs[i]:
            return -3
    s = xs[0] + xs[2999]
    xs.clear()
    for i in range(1200):
        xs.append(i)
    s += len(xs) + xs[1199]
    return s

def extend_checks() -> int:
    # extend / slice / slice-assignment growth paths (copy_range and slice_assign).
    s = 0
    for r in range(200):
        a = []
        for i in range(100):
            a.append(i)
        b = []
        for i in range(400):
            b.append(i * 2)
        a.extend(b)
        if len(a) != 500:
            return -1
        s += a[499]
        c = a[10:400]
        if len(c) != 390:
            return -2
        s += c[0] + c[389]
        # delta=+25 -> 525 > cap 512, grows to 1024 elements (8192B boundary class).
        a[5:10] = b[0:30]
        if len(a) != 525:
            return -3
        s += a[5] + a[524]
    return s

def gc_cycles() -> int:
    # Self-cyclic mixed table: RC cannot free it, GC sweep does. Sweep frees data/bitmap directly,
    # bypassing the pool -- pool blocks must not be double-freed (ASan catches).
    n = 0
    for r in range(30000):
        a: list[object] = []
        a.append(r % 100)
        a.append("s" + str(r % 50))
        a.append(a)
        n += 1
    return n

print(churn_tuples(40))
print(churn_mixed(40))
print(sort_checks())
print(sorted_key_checks())
print(big_list())
print(extend_checks())
print(gc_cycles())

# --- expect ---
# 39874176
# 33160
# 716342
# 249
# 11394
# 440800
# 30000
