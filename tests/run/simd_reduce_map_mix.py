# pyadamas: simd
# SIMD reduction/map misc: reductions with scalar fallback, int maps with scalar fallback
# Each segment is wrapped in a separate function to avoid same-name variable conflicts across segments.

def _case_1() -> None:
    # SIMD reduction vectorization regression (0.333, PYADAMAS_SIMD): spectral_norm shape N=5 (odd)
    # pins the eval_A multiply-add accumulation reduction output. Order-preserving accumulation -> bit-identical with scalar, flag-on/off
    # output same and compared with CPython. mul_ata(a_is_j=0)+mul_a(a_is_j=1) two vector paths + odd tail loop.
    N = 5
    def eval_a(i: int, j: int) -> float:
        return 1.0 / (((i + j) * (i + j + 1) // 2) + i + 1)
    def mul_ata(v: list[float], out: list[float], n: int) -> None:
        for i in range(n):
            total = 0.0
            for j in range(n):
                total += eval_a(i, j) * v[j]
            out[i] = total
    def mul_a(u: list[float], out: list[float], n: int) -> None:
        for i in range(n):
            total = 0.0
            for j in range(n):
                total += eval_a(j, i) * u[j]
            out[i] = total
    u = []
    v = []
    tmp = []
    for _ in range(N):
        u.append(1.0)
        v.append(0.0)
        tmp.append(0.0)
    for _ in range(10):
        mul_ata(u, v, N)
        mul_a(v, tmp, N)
    v_bv = 0.0
    v_vv = 0.0
    for i in range(N):
        v_bv += u[i] * tmp[i]
        v_vv += tmp[i] * tmp[i]
    print(int((v_bv / v_vv) ** 0.5 * 1000000.0))

def _case_2() -> None:
    # SIMD reduction scalar correctness regression (0.333): covers the vectorization guard fallback paths and
    # boundary n. These shapes go scalar (inner constant not hoisted / wide range guard fails / len<n);
    # output pinned against CPython, ensuring fallback and exception semantics are unchanged.

    def eval_a(i: int, j: int) -> float:
        return 1.0 / (((i + j) * (i + j + 1) // 2) + i + 1)

    def spec_scalar(n: int) -> int:
        a = []
        b = []
        t = []
        for _ in range(n):
            a.append(1.0)
            b.append(0.0)
            t.append(0.0)
        for _ in range(10):
            for i in range(n):
                s = 0.0
                for j in range(n):
                    s += eval_a(i, j) * a[j]
                b[i] = s
            for i in range(n):
                s = 0.0
                for j in range(n):
                    s += eval_a(j, i) * b[j]
                t[i] = s
        bv = 0.0
        vv = 0.0
        for i in range(n):
            bv += a[i] * t[i]
            vv += t[i] * t[i]
        return 0 if vv == 0.0 else int((bv / vv) ** 0.5 * 1000000.0)

    # n<=1 (vector guard j+1<n fails -> scalar), even, odd.
    print("n1", spec_scalar(1))
    print("n2", spec_scalar(2))
    print("n3", spec_scalar(3))
    print("n8", spec_scalar(8))
    print("n17", spec_scalar(17))

    # Wide range fallback: when i+n > 46341 the range guard fails and goes scalar (result still correct).
    def row_sum(v: list[float], i: int, n: int) -> float:
        total = 0.0
        for j in range(n):
            total += eval_a(i, j) * v[j]
        return total

    vv = [1.0] * 12
    print("small", format(row_sum(vv, 0, 12), ".12f"))
    print("big", format(row_sum(vv, 50000, 12), ".12f"))

    # len < n: IndexError semantics and timing preserved.
    def mul_ata_chk(v: list[float], out: list[float], n: int) -> None:
        for i in range(n):
            total = 0.0
            for j in range(n):
                total += eval_a(i, j) * v[j]
            out[i] = total

    short = [1.0, 2.0]
    try:
        mul_ata_chk(short, [0.0] * 5, 5)
        print("no error")
    except IndexError:
        print("IndexError ok")

def _case_3() -> None:
    # SIMD int map vectorization regression (0.334, PYADAMAS_SIMD): matmul shape c[base+j] += aik*b[base2+j].
    # Inside the guard range (aik in [0,2^31), b/c small non-negative) takes the vector path: N=7 odd tail + N=4 full + N=1.
    # pmuludq combined multiply + paddq is bit-identical with scalar imulq/addq; output compared with CPython.
    def mm(a: list[int], b: list[int], c: list[int], n: int) -> None:
        for i in range(n):
            for k in range(n):
                aik = a[i * n + k]
                if aik != 0:
                    for j in range(n):
                        c[i * n + j] += aik * b[k * n + j]

    def mk(n: int, seed: int) -> list[int]:
        out = []
        for i in range(n * n):
            out.append((i * seed + 3) % 11)
        return out

    def total(c: list[int]) -> int:
        t = 0
        for v in c:
            t += v
        return t

    for n in (7, 4, 1):
        a = mk(n, 7)
        b = mk(n, 5)
        c = []
        for _ in range(n * n):
            c.append(0)
        mm(a, b, c, n)
        print(n, total(c))

def _case_4() -> None:
    # SIMD int map scalar fallback / boundary regression (0.334): when the guard fails the whole segment must go scalar,
    # semantics and timing unchanged. Expected output is pyadamas i64 wraparound semantics (flag-on==off==O0==O1);
    # overflow/large cases differ from CPython arbitrary precision (design contract, see docs section 10), the rest compared with CPython.
    def mm(a: list[int], b: list[int], c: list[int], n: int) -> None:
        for i in range(n):
            for k in range(n):
                aik = a[i * n + k]
                if aik != 0:
                    for j in range(n):
                        c[i * n + j] += aik * b[k * n + j]

    def mmu(a, b, c, n: int) -> None:
        for i in range(n):
            for k in range(n):
                aik = a[i * n + k]
                if aik != 0:
                    for j in range(n):
                        c[i * n + j] += aik * b[k * n + j]

    imax = (1 << 62) * 2 - 1
    imin = (1 << 62) * -2
    # 1) negative aik -> guard fallback (n=5 odd)
    a = []
    b = []
    c = []
    for i in range(25):
        a.append((i * 7 + 3) % 13 - 6)
        b.append((i * 5 + 3) % 13 - 6)
        c.append(0)
    mm(a, b, c, 5)
    t = 0
    for v in c:
        t += v
    print('neg', t)
    # 2) aik >= 2^31 -> guard fallback; b large
    a2 = [2147483648, 0, 0, 5]
    b2 = [3, 0, 0, 4294967299]
    c2 = [0, 0, 0, 0]
    mm(a2, b2, c2, 2)
    print('bigaik', c2[0], c2[3])
    # 3) b and c are the same object -> alias guard fallback (scalar order semantics)
    a3 = [1, 1, 1, 1]
    c3 = [1, 2, 3, 4]
    mm(a3, c3, c3, 2)
    print('alias', c3[0], c3[1], c3[2], c3[3])
    # 4) small positive aik + b over 2^32/negative -> vector path pmuludq combined exact reconstruction (wraparound)
    a4 = [1, 2, 0, 3]
    b4 = [4294967296, -4294967297, imax, imin]
    c4 = [0, 0, 0, 0]
    mm(a4, b4, c4, 2)
    print('bigb', c4[0], c4[1], c4[2], c4[3])
    # 5) accumulation past 2^63 -> paddq wraparound == addq
    a5 = [(1 << 62), 0, 0, (1 << 62)]
    b5 = [2, 0, 0, 3]
    c5 = [imax - 7, 0, 0, 0]
    mm(a5, b5, c5, 2)
    print('wrap', c5[0], c5[3])
    # 6) IndexError timing: c short / b short, throws at the first out-of-range j
    a6 = [1, 1, 1, 1]
    b6 = [1, 1, 1, 1]
    c6 = [0, 0, 0]
    try:
        mm(a6, b6, c6, 2)
    except IndexError:
        print('idxc', c6[0], c6[1], c6[2])
    c7 = [0, 0, 0, 0]
    b7 = [1, 1, 1]
    try:
        mm(a6, b7, c7, 2)
    except IndexError:
        print('idxb', c7[0])
    # 7) kind mixed (c contains float) -> kind!=0 guard fallback
    a8 = [1, 1, 1, 1]
    b8 = [1, 1, 1, 1]
    c8 = [0, 0, 0, 0]
    c8[1] = 0.5
    mmu(a8, b8, c8, 2)
    print('kind', c8[0], c8[1], c8[2], c8[3])
    # 8) n=0 zero iterations
    c9 = [7]
    mm(a6, b6, c9, 0)
    print('zero', c9[0])

_case_1()
_case_2()
_case_3()
_case_4()

# --- expect ---
# 794176
# n1 1000000
# n2 845083
# n3 810840
# n8 790822
# n17 793975
# small 2.207752211295
# big 0.000000009597
# IndexError ok
# 7 8694
# 4 1584
# 1 9
# neg -31
# bigaik 6442450944 21474836495
# alias 5 8 16 24
# bigb 4294967294 -4294967297 9223372036854775805 -9223372036854775808
# wrap -8 -4611686018427387904
# idxc 2 2 1
# idxb 2
# kind 2.0 2.5 2.0 2.0
# zero 7
