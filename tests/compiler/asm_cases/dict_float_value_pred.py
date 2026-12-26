# dict[str, float] lookup used as bool return.
def f(d: dict[str, float]) -> bool:
    return d["a"] > 0.0
print(f({"a": 0.5}))
