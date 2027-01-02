# expect: unsupported: declared type mismatch at subscript key: int -> str (numeric type assigned to str/bytes (use str()))
d: dict[str, int] = {}
d[1] = 2
