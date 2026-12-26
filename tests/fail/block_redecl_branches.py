# expect: unsupported: declared type mismatch at declaration: str -> int (str/bytes assigned to numeric type)
def f(flag: bool) -> int:
    if flag:
        c: str = "x"
    else:
        c: int = 1
    return 0
