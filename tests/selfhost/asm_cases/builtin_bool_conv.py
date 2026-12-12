# R60 B13 canonical：bool() 内建（int/float/str/bytes/list/dict/None/big/u64
# 真值转换；空实参 const false；bool 源恒等）。
def f(x: int, y: float, s: str, b: bytes, xs: list[int], d: dict[str, int]) -> None:
    print(bool(x), bool(y), bool(s), bool(b))
    print(bool(xs), bool(d), bool(), bool(3))
    z: bool = bool(x)
    print(z, bool(True))

f(3, 0.0, "a", b"x", [1], {"a": 1})
