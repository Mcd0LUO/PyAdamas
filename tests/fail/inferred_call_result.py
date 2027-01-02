# expect: unsupported: declared type mismatch at argument: list[int] -> list[str] (numeric type assigned to str/bytes (use str()))
def make(value):
    return [value]


def consume(xs: list[str]):
    return len(xs)


consume(make(1))
