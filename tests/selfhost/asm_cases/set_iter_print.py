# R60 cov-set canonical：set 迭代（pa_dict_key_at 借用 + 大小变化检查）与
# print(set)（空 set 打印 set()，已知元素域走 keys 循环）。
s = {3, 1, 2}
total: int = 0
for x in s:
    total = total + x
print(total)
print(len(s))
print({1, 2, 3})
print(set())
print(sorted(frozenset({4, 5})))
print(sorted({"a", "b"}))

# --- expect ---
# 6
# 3
# {1, 2, 3}
# set()
# [4, 5]
# ['a', 'b']
