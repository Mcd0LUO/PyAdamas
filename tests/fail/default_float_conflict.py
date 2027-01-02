# expect: unsupported: declared type mismatch at argument: float -> int (implicit float to int narrowing (use int()))
def twice(value=1.25):
    return value + value


twice(3)
twice()
