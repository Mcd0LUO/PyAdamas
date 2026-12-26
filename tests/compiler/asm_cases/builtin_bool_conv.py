# bool() builtin (int/float/str/bytes/list/dict/None/big/u64
# truth conversion; empty arg const false; bool source is identity).
def f(x: int, y: float, s: str, b: bytes, xs: list[int], d: dict[str, int]) -> None:
    print(bool(x), bool(y), bool(s), bool(b))
    print(bool(xs), bool(d), bool(), bool(3))
    z: bool = bool(x)
    print(z, bool(True))

f(3, 0.0, "a", b"x", [1], {"a": 1})
