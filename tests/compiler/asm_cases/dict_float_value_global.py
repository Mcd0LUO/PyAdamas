# R47 P0：dict[str, float] 全局 + 下标读 + 浮点比较。
d: dict[str, float] = {"x": -0.25}
v: float = d["x"]
print(v < 0.0, v * 2.0 == -0.5)
