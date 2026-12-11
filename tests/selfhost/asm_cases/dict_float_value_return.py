# R47 P0：dict[str, float] 形参下标直接作返回值。
def get(d: dict[str, float], k: str) -> float:
    return d[k]

m: dict[str, float] = {"a": 0.125}
print(get(m, "a") == 0.125)
