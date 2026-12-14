# R47 P0：dict[str, dict[str, float]] 嵌套取值（两层 raw_ret）。
d: dict[str, dict[str, float]] = {"in": {"v": 0.75}}
print(d["in"]["v"])
