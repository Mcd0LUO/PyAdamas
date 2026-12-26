# pyadamas: vect
# Convert i64->f64 "invariant + j" regression (stage B1):
#   * float(M + j) (M = loop-invariant int: function param / outer computation / global) uses
#     VecI->VecF conversion (invariant broadcast + paddq + cvtdq2pd); previously only j+const
#     j_src fast path could vectorize, this pins the generic path;
#   * compile-time constant M exceeding leaq disp32 encodable range (> kAffMaxOff) must fall back to
#     generic VecI conversion, must not emit out-of-range displacement (old defect: assembler reported
#     "0x... out of range of signed 32bit displacement" and compilation failed).
# Each section is a separate function to avoid name/param conflicts; output compared with CPython.

GM = 11


def _case_param(m: int) -> None:
    a = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5]
    out = [0.0] * 8
    for j in range(8):
        out[j] = float(m + j) * a[j]
    print(out)


def _case_outer(k: int) -> None:
    m = k * 4 - 7
    a = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5]
    out = [0.0] * 8
    for j in range(8):
        out[j] = float(m + j) * a[j]
    print(out)


def _case_global() -> None:
    out = [0.0] * 8
    for j in range(8):
        out[j] = float(GM + j)
    print(out)


def _case_big_const() -> None:
    # 2^40: constant invariant > disp32; must use VecI broadcast conversion (no out-of-range leaq).
    a = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5]
    out = [0.0] * 8
    for j in range(8):
        out[j] = float(1099511627776 + j) * a[j]
    print(out)


def _case_big_const_32() -> None:
    # 3e9: constant invariant > INT32_MAX (also uses generic conversion).
    out = [0.0] * 8
    for j in range(8):
        out[j] = float(3000000000 + j)
    print(out)


def _case_negative(m: int) -> None:
    a = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5]
    out = [0.0] * 8
    for j in range(8):
        out[j] = float(m - j) * a[j]
    print(out)


def _case_reduce(m: int) -> None:
    s = 0.0
    for j in range(8):
        s = s + float(m + j)
    print(s)


def _case_multi_use(m: int) -> None:
    # Same VecI (m+j) used by two Convert ops, pins reuse does not clobber registers.
    a = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5]
    out = [0.0] * 8
    out2 = [0.0] * 8
    for j in range(8):
        out[j] = float(m + j) * a[j]
        out2[j] = float(m + j) + a[j]
    print(out)
    print(out2)


_case_param(3)
_case_outer(2)
_case_global()
_case_big_const()
_case_big_const_32()
_case_negative(5)
_case_reduce(3)
_case_multi_use(3)

# --- expect ---
# [1.5, 6.0, 12.5, 21.0, 31.5, 44.0, 58.5, 75.0]
# [0.5, 3.0, 7.5, 14.0, 22.5, 33.0, 45.5, 60.0]
# [11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0]
# [549755813888.0, 1649267441665.5, 2748779069445.0, 3848290697226.5, 4947802325010.0, 6047313952795.5, 7146825580583.0, 8246337208372.5]
# [3000000000.0, 3000000001.0, 3000000002.0, 3000000003.0, 3000000004.0, 3000000005.0, 3000000006.0, 3000000007.0]
# [2.5, 6.0, 7.5, 7.0, 4.5, 0.0, -6.5, -15.0]
# 52.0
# [1.5, 6.0, 12.5, 21.0, 31.5, 44.0, 58.5, 75.0]
# [3.5, 5.5, 7.5, 9.5, 11.5, 13.5, 15.5, 17.5]
