# expect: declared type mismatch at list literal element: list[str] -> list[int]
a: list[list[int]] = [["bad"]]
print(a[0][0])
