# R47 P0：dict[str, float] 取值作 bool 返回。
def f(d: dict[str, float]) -> bool:
    return d["a"] > 0.0
print(f({"a": 0.5}))
