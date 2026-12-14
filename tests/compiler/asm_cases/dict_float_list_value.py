# R47 P0：dict[str, list[float]] 的两级取值（raw_ret 后再 index.get）。
d: dict[str, list[float]] = {"a": [0.5, 1.5]}
print(d["a"][1])
