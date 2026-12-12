# R56 covmod canonical：str/list 序列重复（stage0 StrRepeat/ListRepeat）。
s = "ab"
print(s * 3, 3 * s)
xs = [1, 2]
print(xs * 3, 3 * xs)
print("x" * 0, [1] * 0)
n = 4
print(s * n)
print("中" * 2)

# --- expect ---
# ababab ababab
# [1, 2, 1, 2, 1, 2] [1, 2, 1, 2, 1, 2]
#  []
# abababab
# 中中
