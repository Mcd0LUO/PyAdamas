# Code point boundary indexing for non-ASCII str (/ PYADAMAS_STR_CP_INDEX): correctness + linearity
# Covers: indexing mixed-width chars (1/2/3/4 bytes), negative index, slicing, find/rfind,
# and sequential/random indexing and slicing of >64KB strings (old lazy index limit) must not degrade to O(n^2).
# Output only deterministic numbers/booleans; time not printed, only slope checked.
import time

M = 1000000007


def cs_all(s: str) -> int:
    h: int = 0
    i: int = 0
    n: int = len(s)
    while i < n:
        h = (h * 131 + ord(s[i])) % M
        i += 1
    return h


def cs_step(s: str, step: int) -> int:
    h: int = 0
    n: int = len(s)
    i: int = 0
    while i < n:
        h = (h * 131 + ord(s[i])) % M
        i += step
    return h


def cs_slices(s: str) -> int:
    h: int = 0
    n: int = len(s)
    i: int = 0
    while i < n:
        h = (h * 131 + ord(s[i])) % M
        part: str = s[i:i + 3]
        h = (h * 131 + len(part)) % M
        j: int = 0
        while j < len(part):
            h = (h * 131 + ord(part[j])) % M
            j += 1
        i += 5
    return h


def rand_cs(s: str) -> int:
    h: int = 0
    n: int = len(s)
    k: int = 0
    while k < n // 4:
        idx: int = (k * 7919) % n
        h = (h * 131 + ord(s[idx])) % M
        k += 1
    return h


def main() -> None:
    base: str = "ab中c😀déf"
    print("meta", len(base), len(base.encode()))
    print("all", cs_all(base))
    k: int = 0
    while k < len(base):
        print("idx", k, ord(base[k]), ord(base[k - len(base)]))
        k += 1
    print("slice", base[1:6], base[:4], base[5:], base[::-1], base[::2])
    print("slice2", len(base[1:6]), len(base[::2]), len(base[::-1]))
    print("find", base.find("中"), base.find("😀"), base.find("é"), base.rfind("d"))

    # runtime concatenation (non-literal): boundaries match literal path
    rt: str = base[0:2] + base[2:5] + base[5:]
    print("rt", rt == base, len(rt), cs_all(rt))

    # > 64KB long string (mixed 1/2/3/4 bytes): sequential/random indexing + slicing
    unit: str = "a中β😀"
    long1: str = unit * 8000
    long2: str = unit * 16000
    print("long_meta", len(long1), len(long1.encode()), len(long2), len(long2.encode()))
    print("long_all", cs_all(long1), cs_all(long2))
    print("long_step", cs_step(long1, 3), cs_step(long2, 3))
    print("long_slice", cs_slices(long1), cs_slices(long2))

    # linearity: 2N time <= 2.6x N + 5ms (naive O(n^2) ~ 4x)
    t0: float = time.perf_counter()
    s1: int = cs_all(long1)
    t1: float = time.perf_counter()
    s2: int = cs_all(long2)
    t2: float = time.perf_counter()
    print("seq_ok", s1 == cs_all(long1) and s2 == cs_all(long2))
    print("seq_slope_ok", (t2 - t1) < (t1 - t0) * 2.6 + 0.005)

    t0 = time.perf_counter()
    r1: int = rand_cs(long1)
    t1 = time.perf_counter()
    r2: int = rand_cs(long2)
    t2 = time.perf_counter()
    print("rand_ok", r1 == rand_cs(long1) and r2 == rand_cs(long2))
    print("rand_slope_ok", (t2 - t1) < (t1 - t0) * 2.6 + 0.005)

    t0 = time.perf_counter()
    v1: int = cs_slices(long1)
    t1 = time.perf_counter()
    v2: int = cs_slices(long2)
    t2 = time.perf_counter()
    print("slice_ok", v1 == cs_slices(long1) and v2 == cs_slices(long2))
    print("slice_slope_ok", (t2 - t1) < (t1 - t0) * 2.6 + 0.005)


main()
# --- expect ---
# meta 8 14
# all 744398802
# idx 0 97 97
# idx 1 98 98
# idx 2 20013 20013
# idx 3 99 99
# idx 4 128512 128512
# idx 5 100 100
# idx 6 233 233
# idx 7 102 102
# slice b中c😀d ab中c déf féd😀c中ba a中😀é
# slice2 5 4 8
# find 2 4 6 5
# rt True 8 744398802
# long_meta 32000 80000 64000 160000
# long_all 490000643 233915916
# long_step 147987446 810375358
# long_slice 770664817 315032965
# seq_ok True
# seq_slope_ok True
# rand_ok True
# rand_slope_ok True
# slice_ok True
# slice_slope_ok True
