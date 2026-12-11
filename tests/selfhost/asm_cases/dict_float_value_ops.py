# R47 P0：dict[str, float] 的 in / len / 比较混合。
d: dict[str, float] = {"a": 1.5}
print("a" in d, len(d), d["a"] > 1.0)
