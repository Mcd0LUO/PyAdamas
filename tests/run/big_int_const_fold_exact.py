# Exact folding of integer constant expressions under big annotations beyond __int128.
# Every subexpression keeps its own exact value; a compound expression only folds when
# the whole tree is exact, and results never fall back to fixed-width wrapping.

def _fold_beyond() -> None:
    a: big = (2 ** 128) % 7
    print(a)
    b: big = (2 ** 128) // 7
    print(b)
    c: big = -(1 << 128)
    print(c)
    d: big = (1 << 128) + (1 << 129)
    print(d)
    e: big = ((1 << 128) + 3) % 1000000007
    print(e)
    f: big = (2 ** 200) >> 150
    print(f)
    g: big = (2 ** 200) // (2 ** 128)
    print(g)
    h: big = -((1 << 128) + 1)
    print(h)
    i: big = (-3) ** 129
    print(i)
    j: big = (1 << 128) & 255
    print(j)
    k: big = ((1 << 128) | 1) & 255
    print(k)
    l: big = ((1 << 128) + 1) ^ 3
    print(l)
    m: big = 123456789012345678901234567890 + 1
    print(m)
    n: big = -123456789012345678901234567890 - 1
    print(n)
    o: big = (2 ** 128) % -7
    print(o)
    p: big = (-(2 ** 128)) % 7
    print(p)
    q: big = 0 ** 0
    print(q)
    r: big = (1 << 128) * 0
    print(r)
    s: big = (1 << 128) + (1 << 64) - (1 << 64)
    print(s)
    t: big = ((1 << 128) % 7) + ((1 << 129) % 7)
    print(t)
    u: big = (1 << 130) >> 130
    print(u)
    v: big = (2 ** 128) % 7 * (1 << 200)
    print(v)
    w: big = (10 ** 40 + 1) // 3
    print(w)
    x: big = (10 ** 40 + 1) % 3
    print(x)
    z: big = ~(1 << 128)
    print(z)

_fold_beyond()

# --- expect ---
# 4
# 48611766702991209066196372490252601636
# -340282366920938463463374607431768211456
# 1020847100762815390390123822295304634368
# 279632280
# 1125899906842624
# 4722366482869645213696
# -340282366920938463463374607431768211457
# -35370553733215749514562618584237555997034634776827523327290883
# 0
# 1
# 340282366920938463463374607431768211458
# 123456789012345678901234567891
# -123456789012345678901234567891
# -3
# 3
# 1
# 0
# 340282366920938463463374607431768211456
# 5
# 1
# 6427752177035961102167848369364650410088811975131171341205504
# 3333333333333333333333333333333333333333
# 2
# -340282366920938463463374607431768211457
