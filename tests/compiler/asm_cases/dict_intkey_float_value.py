# R47 P0：dict[int, float] 下标读（非 str 键走通用 pa_dict_get，同一 raw_ret 路径）。
d: dict[int, float] = {3: 0.5, 4: 1.5}
print(d[3] + d[4])
