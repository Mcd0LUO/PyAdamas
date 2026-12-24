# expect: declared type mismatch at return statement: list[str] -> list[int]
def f() -> list[int]:
    return ["bad"]
print(f()[0])
