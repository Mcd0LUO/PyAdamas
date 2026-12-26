# dict[str, float] two lookups added as return value.
def f(d: dict[str, float]) -> float:
    return d["a"] + d["b"]
print(f({"a": 0.5, "b": 0.25}))
