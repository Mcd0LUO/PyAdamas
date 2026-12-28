# CPython oracle for P2-03 repr_str, fmt_i64, fmt_u64, and fmt_bool.
texts = [
    "",
    "hello",
    "it's",
    'say "hi"',
    "both ' and \" here",
    "line1\nline2\ttab\r\x00\x07\x1f\x7f",
    "backslash \\\\ and quotes '",
    "unicode \u0080\u0085\u009f\u2028\u2029\u4e2d\U0001f642",
    "abcdefgh",
    "01234567\n89abcdef",
]
for s in texts:
    print(repr(s))

def fmt_i(v: int, sp: str) -> str:
    return format(v, sp)


def fmt_u(v: u64, sp: str) -> str:
    return format(v, sp)


def fmt_b(v: bool, sp: str) -> str:
    return format(v, sp)


ints: list[int] = [0, 1, -1, 42, -42, 255, -255, 1234567, -1234567, (1 << 63) - 1, -(1 << 63)]
specs: list[str] = [
    "",
    "d",
    "10d",
    "<10d",
    ">10d",
    "^10d",
    "=10d",
    "010d",
    "+010d",
    " 010d",
    "*^11d",
    "0>8x",
    "#x",
    "#X",
    "#o",
    "#b",
    "#010x",
    "#010b",
    ",d",
    "_d",
    "_x",
    "_b",
    "_o",
    "+15,d",
    "\u00b7^12d",
    ".2f",
]
for v in ints:
    for sp in specs:
        print(fmt_i(v, sp))

u: u64 = 18446744073709551615
u_specs: list[str] = ["", "d", "020d", ",d", "_d", "x", "#X", "_x", "#_b", "+25d"]
for sp in u_specs:
    print(fmt_u(u, sp))

bools: list[bool] = [False, True]
b_specs: list[str] = ["", "d", "05d", "#x", "+d", ".1f"]
for b in bools:
    for sp in b_specs:
        print(fmt_b(b, sp))

bad_int_specs: list[str] = ["z", "10.2d", ",x", "bad!"]
for sp in bad_int_specs:
    try:
        print(fmt_i(42, sp))
    except ValueError as e:
        print("fmterr", sp, len(str(e)) > 0)

try:
    print(fmt_b(True, "z"))
except ValueError as e:
    print("fmterr", "bool-z", len(str(e)) > 0)
