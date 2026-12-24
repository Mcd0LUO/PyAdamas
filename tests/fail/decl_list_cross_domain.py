# expect: declared type mismatch at global 'b': list[str] -> list[int]
a: list[str] = ["bad"]
b: list[int] = a
