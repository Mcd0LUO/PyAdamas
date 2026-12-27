# big constant folding misc: expression folding, exact semantics, u64 literals, beyond __int128
# Each segment is wrapped in a separate function to avoid same-name variable/class conflicts across segments.

def _case_1() -> None:
    # 438: `x: big = <all-constant integer expression>` evaluates exactly, never wrapping in the int domain.
    # Default int is i64 (docs/reference/compatibility.md: overflow wraps), but storing the wrapped value in a big
    # target is meaningless -- `2 ** 70` used to silently give 0.

    a: big = 2 ** 70
    print(a)
    print(a + 1)
    print(a * 2)

    b: big = (1 << 100) - 1
    print(b)
    print(b // 3)
    print(b % 7)

    c: big = -(2 ** 80)
    print(c)
    print(c + 1)

    d: big = 2 ** 126 - 1
    print(d > 0)

    e: big = 3 * 5 * 7 * 2 ** 60
    print(e)

    f: big = 2 ** 10
    print(f)

    g: int = 2 ** 10
    print(g)

def _case_2() -> None:
    # 442: folding `x: big = <constant integer expression>` must **unconditionally** use the exact value.
    # Replacing only when the result exceeds i64 is not enough: subexpressions may already have wrapped in the int domain
    # (`(2**70) % 3` subexpressions both exceed i64 while the result is 1).
    # Also Python's // and % floor / take the divisor's sign while C++ truncates toward zero.

    a: big = (2 ** 70) % 3
    print(a)
    b: big = (2 ** 70) >> 64
    print(b)
    c: big = (2 ** 70) // (2 ** 70)
    print(c)
    d: big = (2 ** 70) // -3
    print(d)
    e: big = (2 ** 70) % -3
    print(e)
    f: big = 2 ** 70 // (2 ** 69)
    print(f)
    g: big = -5
    print(g)
    h: big = 5
    print(h)
    i: big = 2 ** 70 + 1
    print(i)

def _case_3() -> None:
    # 443: u64-range literals (2^63..2^64-1) must be read unsigned in big constant folding.
    # fold_int_const used to look only at c->i (the unsigned bit pattern mixed into int64),
    # so `x: big = -9223372036854775808` was computed as +2^63.

    a: big = -9223372036854775808
    print(a)
    b: big = 9223372036854775808 - 1
    print(b)
    c: big = 9223372036854775808 + 1
    print(c)
    d: big = -(9223372036854775808) + 1
    print(d)

def _case_4() -> None:
    # 450: constant expressions beyond __int128 must also fold exactly (never silently wrap to 0).
    # The 0.367 version gave up at the __int128 limit and fell back to the int domain -> `2 ** 127` gave 0.
    # Now `**` and `<<` overflow fall back to decimal-string power/multiplication, still exact.

    a: big = 2 ** 127
    print(a)
    b: big = 2 ** 200
    print(b)
    c: big = 10 ** 30
    print(c)
    d: big = 1 << 127
    print(d)
    e: big = 3 << 100
    print(e)
    f: big = 1 << 10
    print(f)

_case_1()
_case_2()
_case_3()
_case_4()

# --- expect ---
# 1180591620717411303424
# 1180591620717411303425
# 2361183241434822606848
# 1267650600228229401496703205375
# 422550200076076467165567735125
# 1
# -1208925819614629174706176
# -1208925819614629174706175
# True
# 121056757983718932480
# 1024
# 1024
# 1
# 64
# 1
# -393530540239137101142
# -2
# 2
# -5
# 5
# 1180591620717411303425
# -9223372036854775808
# 9223372036854775807
# 9223372036854775809
# -9223372036854775807
# 170141183460469231731687303715884105728
# 1606938044258990275541962092341162602522202993782792835301376
# 1000000000000000000000000000000
# 170141183460469231731687303715884105728
# 3802951800684688204490109616128
# 1024
