# hex()/oct()/bin() builtins (int/bool/float/u64/big
# base conversion via pa_int_to_base/pa_uint_to_base/pa_big_to_base).
def f(x: int, b: bool, u: u64, bg: big) -> None:
    print(hex(x), oct(x), bin(x))
    print(hex(b), oct(b), bin(b))
    print(hex(u), oct(u), bin(u))
    print(hex(bg), oct(bg), bin(bg))

f(255, True, 18446744073709551615, 3)
