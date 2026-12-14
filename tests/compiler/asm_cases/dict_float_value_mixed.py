# R47 P0：dict[str, float] 取值与整数混合运算/比较。
d: dict[str, float] = {"a": 2.0}
x: int = 3
print(d["a"] * 2.0 + 1.0, d["a"] > x)
