# R56 covunk：sum(list[float]) —— stage0 -O0 的 pa_list_sum_f64 路径。
fs: list[float] = []
i: int = 0
while i < 6:
    fs.append(1.0 / (i + 1))
    i += 1
print(sum(fs))
print(sum(fs) > 2.0)
