def conv_int() -> int:
    x: int = 42
    return cast_i64(x)

def conv_bool() -> int:
    b: bool = True
    return cast_i64(b)

def conv_float() -> int:
    f: float = 3.9
    return cast_i64(f)

def conv_u64() -> int:
    u: u64 = 18446744073709551615
    return cast_i64(u)

def conv_chain() -> int:
    v: u64 = cast_u64(77)
    return cast_i64(v) + 1

def main() -> int:
    print(7)
    return 0

main()
