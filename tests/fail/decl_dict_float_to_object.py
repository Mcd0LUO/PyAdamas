# expect: declared type mismatch at global 'd': dict[str, float] -> dict[str, unknown]
s: dict[str, float] = {"x": 2.5}
d: dict[str, object] = s
