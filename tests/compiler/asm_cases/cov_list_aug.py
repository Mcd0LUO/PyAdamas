# R56 covmod canonical：list 原地 += / *=（ pa_list_extend / pa_list_inplace_repeat）。
a: list[int] = [1, 2]
a += [3]
print(a)
a *= 2
print(a)

# --- expect ---
# [1, 2, 3]
# [1, 2, 3, 1, 2, 3]
