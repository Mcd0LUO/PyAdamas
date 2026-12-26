# Regression for dict last-lookup cache invalidation.
#
# Cache hits skip hash+probe, but any mutation changing entry index/meaning must invalidate:
# insert (free entry reuse), erase, reindex (grow/clear tombstones). Uses a deterministic
# pseudo-random op sequence compared against CPython dict semantics, covering contains+get / get+set /
# del+reuse / growth / tombstone cleanup / equal str keys with different pointers / +-0.0 / pop / clear.

def lcg(seed: int) -> int:
    # 32-bit LCG: product < 2^61, no int64 wraparound (pyadamas vs CPython
    # integer semantics differ only on overflow, the test sequence must match on both sides).
    return (seed * 1103515245 + 12345) % 2147483648

def stress() -> int:
    d = {}
    ref = {}
    seed = 12345
    ops = 0
    for i in range(20000):
        seed = lcg(seed)
        k = seed % 40
        op = (seed // 40) % 6
        if op == 0:
            v = (seed // 240) % 1000
            d[k] = v
            ref[k] = v
        elif op == 1:
            a = k in d
            b = k in ref
            if a != b:
                return -1
            if a:
                if d[k] != ref[k]:
                    return -2
        elif op == 2:
            if k in d:
                del d[k]
                del ref[k]
        elif op == 3:
            g = d.get(k, -7)
            r = ref.get(k, -7)
            if g != r:
                return -3
        elif op == 4:
            if k in d:
                p = d.pop(k)
                if p != ref.pop(k):
                    return -4
        else:
            d[k] = d.get(k, 0) + 1
            ref[k] = ref.get(k, 0) + 1
        ops += 1
    s = 0
    for k in ref:
        if d[k] != ref[k]:
            return -5
        s += d[k]
    if len(d) != len(ref):
        return -6
    return s + ops

def edge() -> int:
    s = 0
    # contains+get consecutive hits
    d = {1: 10, 2: 20}
    if 1 in d:
        s += d[1]
    # get+set update path
    d[1] = d.get(1, 0) + 5
    s += d[1]
    # Erasing cached key must miss afterwards
    del d[1]
    s += d.get(1, -1)
    if 1 in d:
        s += 1000
    # Free entry reuse: delete 2 insert 3, old key 1 must not resurrect
    del d[2]
    d[3] = 30
    s += d.get(1, -2) + d[3]
    # Old keys still lookup after growth reindex
    for i in range(100):
        d[i + 100] = i
    s += d[100] + d[199]
    # Tombstone cleanup: repeatedly insert/delete the same batch of keys
    for r in range(50):
        for i in range(20):
            d[i + 1000] = r
        for i in range(20):
            del d[i + 1000]
        s += d.get(1000, -3)
    # Equal str keys with different pointers
    sd = {}
    sd["ab"] = 7
    k = "a" + "b"
    s += sd[k]
    if k in sd:
        s += 1
    # +-0.0 same slot
    fd = {0.0: 9}
    s += fd[-0.0]
    # popitem / clear / update
    d2 = {5: 50, 6: 60}
    kk, vv = d2.popitem()
    s += kk + vv
    d2.clear()
    s += len(d2)
    d2.update({7: 70, 8: 80})
    s += d2[7] + d2[8]
    return s

print(stress())
print(edge())

# --- expect ---
# 31817
# 234
