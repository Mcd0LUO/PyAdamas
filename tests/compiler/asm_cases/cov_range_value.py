# R56 covmod canonical：range 作为值对象（pa_range_new/len/get/属性/to_list）。
r = range(10)
print(len(r), r[0], r[6])
q = range(3, 20, 4)
print(q.start, q.stop, q.step)
print(list(q))
print(list(range(4)))
print(list(range(10, 0, -2)))

# --- expect ---
# 10 0 6
# 3 20 4
# [3, 7, 11, 15, 19]
# [0, 1, 2, 3]
# [10, 8, 6, 4, 2]
