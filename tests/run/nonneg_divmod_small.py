# 非负被除数的常量除法/取模（无符号魔数路径）语义钉子（-O2 档 P0 新增：
# 190_nonneg_divmod 同族，historical design notes §5 的 "prop 51 → -13"）。
#
# 覆盖：range 计数器（可证非负）的 %3/%7/8、//3/7/8 累加；and/shr/mod
# 组合传播（prop）；负 start 走有符号路径；负除数；变量除数；INT64_MAX
# 边界。输出与 CPython 3.14 逐字节一致。

IMAX = 9223372036854775807

s = 0
for i in range(200):
    s += i % 3 + i % 7 + i // 3 + i // 7 + i % 8 + i // 8
print("loop", s)

s = 0
for i in range(20):
    s += (i & 7) % 3 + (i >> 1) % 3 + (i % 5) % 3
print("prop", s)

s = 0
for i in range(-10, 10):
    s += i % 3 + i // 3 + i % 8 + i // 8
print("negstart", s)

s = 0
for i in range(10):
    s += i % -3 + i // -3
print("negdiv", s)

d = 3
s = 0
for i in range(10):
    s += i % d + i // d
print("vardiv", s)

print("imax", IMAX % 3, IMAX // 3, IMAX % 7, IMAX // 7)

# --- expect ---
# loop 13218
# prop 51
# negstart 70
# negdiv -27
# vardiv 21
# imax 1 3074457345618258602 0 1317624576693539401
