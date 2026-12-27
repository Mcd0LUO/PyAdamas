# pyadamas: inline-list
# PYADAMAS_INLINE_LIST (full container access inlining, off by default) semantics pinning.
# Most of lowering already lowers subscripts to IndexLoad/IndexStore (inlined by default in codegen);
# only a few specialized paths still emit call.rt pa_list_get / pa_list_set:
#   * time.struct_time field/subscript reads -> pa_list_get (kind0 int payload);
#   * os.stat_result field reads -> pa_list_get;
#   * datetime.replace field table writes -> pa_list_set (heap immediate 0, kind0 list).
# This case exercises positive/negative indices and out-of-range (IndexError) on those paths, plus
# inline subscript read/write and slicing on ordinary list[int]/list[float]/list[str]/nested lists
# (slicing is explicitly out of this switch's scope; behavior matches the baseline). Output matches CPython byte-for-byte.
import datetime
import os
import time

# -- 1. call.rt pa_list_get: struct_time subscripts (positive / negative / out of range) --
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

# -- 2. Field reads also go through ListGet --
print(t.tm_year, t.tm_mon, t.tm_mday, t.tm_sec, t.tm_isdst)

# -- 3. call.rt pa_list_get: os.stat_result field reads (also ListGet) --
st = os.stat(".")
print(st.st_mode > 0, st.st_size >= 0, st.st_nlink > 0)
print(st.st_uid >= 0, st.st_gid >= 0, st.st_mtime > 0)
# -- 4. call.rt pa_list_set: datetime.replace field table writes --
d = datetime.datetime(2020, 1, 2, 3, 4, 5)
e = d.replace(year=2021, month=12, day=31, hour=23, minute=59, second=58)
print(e.year, e.month, e.day, e.hour, e.minute, e.second)
e2 = d.replace(year=1999)
print(e2.year, e2.month, e2.day, e2.hour, e2.minute, e2.second)

# -- 5. Regular subscript paths (IndexLoad/IndexStore inlined; identical under both switch states) --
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

# -- 6. Slicing is out of this switch's scope (read/write semantics match the baseline) --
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
