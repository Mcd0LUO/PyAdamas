# dict[str, float] parameter subscript returned directly.
def get(d: dict[str, float], k: str) -> float:
    return d[k]

m: dict[str, float] = {"a": 0.125}
print(get(m, "a") == 0.125)
