# R47 P0：dict[str, float] 两次取值相加作返回。
def f(d: dict[str, float]) -> float:
    return d["a"] + d["b"]
print(f({"a": 0.5, "b": 0.25}))
