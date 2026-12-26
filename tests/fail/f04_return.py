# expect: unsupported: declared type mismatch at return statement: str -> int (str/bytes assigned to numeric type)
def f() -> int:
    return "s"
