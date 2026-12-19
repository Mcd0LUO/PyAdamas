# pyadamas: inline-list
# PYADAMAS_INLINE_LIST（R2 容器访问全内联，默认关）的语义钉子。
# 降级器大多已把下标降成 IndexLoad/IndexStore（codegen 侧默认内联），
# 仍发 call.rt pa_list_get / pa_list_set 的只有少数特化路径：
#   * time.struct_time 的字段/下标读 -> pa_list_get（kind0 int 载荷）；
#   * os.stat_result 的字段读 -> pa_list_get；
#   * datetime.replace 的字段表写 -> pa_list_set（heap 立即数 0、kind0 列表）。
# 本用例把这些路径的正向/负下标/越界（IndexError）都跑到，再顺带覆盖
# 常规 list[int]/list[float]/list[str]/嵌套列表的内联下标读写与切片
# （切片明确不在本开关范围内，行为与基线一致）。输出与 CPython 逐字节一致。
import datetime
import os
import time

# ── 1. call.rt pa_list_get：struct_time 下标（正向 / 负 / 越界）──
t = time.gmtime(0)
print(t[0], t[1], t[5], t[8])
print(t[-1], t[-9])
try:
    t[9]
    print("no error")
except IndexError:
    print("IndexError get")
try:
    t[-10]
    print("no error")
except IndexError:
    print("IndexError get neg")

# ── 2. 字段读同样走 ListGet ──
print(t.tm_year, t.tm_mon, t.tm_mday, t.tm_sec, t.tm_isdst)

# ── 3. call.rt pa_list_get：os.stat_result 的字段读（同样 ListGet）──
st = os.stat(".")
print(st.st_mode > 0, st.st_size >= 0, st.st_nlink > 0)
print(st.st_uid >= 0, st.st_gid >= 0, st.st_mtime > 0)
# ── 4. call.rt pa_list_set：datetime.replace 的字段表写 ──
d = datetime.datetime(2020, 1, 2, 3, 4, 5)
e = d.replace(year=2021, month=12, day=31, hour=23, minute=59, second=58)
print(e.year, e.month, e.day, e.hour, e.minute, e.second)
e2 = d.replace(year=1999)
print(e2.year, e2.month, e2.day, e2.hour, e2.minute, e2.second)

# ── 5. 常规下标路径（IndexLoad/IndexStore 内联；两种门控状态语义一致）──
a = [10, 20, 30]
a[0] = 11
a[-1] = 33
print(a[0], a[1], a[2], a[-3])
try:
    a[3] = 1
    print("no error")
except IndexError:
    print("IndexError set")
try:
    a[-4] = 1
    print("no error")
except IndexError:
    print("IndexError set neg")

f = [1.5, 2.5, 3.5]
f[1] = 9.25
print(f[0], f[1], f[2])

s = ["a", "b"]
s[1] = "c"
print(s[0], s[1])

nested = [[1, 2], [3, 4]]
nested[0][1] = 9
print(nested[0][0], nested[0][1], nested[1][0], nested[1][1])

# ── 6. 切片不涉及本开关（读/写语义与基线一致）──
a2 = [1, 2, 3, 4, 5]
print(a2[1:4])
a2[1:3] = [7, 8, 9]
print(a2)
# --- expect ---
# 1970 1 0 0
# 0 1970
# IndexError get
# IndexError get neg
# 1970 1 1 0 0
# True True True
# True True True
# 2021 12 31 23 59 58
# 1999 1 2 3 4 5
# 11 20 33 11
# IndexError set
# IndexError set neg
# 1.5 9.25 3.5
# a c
# 1 9 3 4
# [2, 3, 4]
# [1, 7, 8, 9, 4, 5]
