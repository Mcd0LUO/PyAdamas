# 常量 trip count 循环全展开（PYADAMAS_UNROLL_CONST）的语义回归。
#
# 命中的形状（range 的 LO/HI/STEP 全为编译期常量、trip<=8、体里还套着循环）
# 会被展开成直线代码；不命中的（动态上界、大 trip、break、最内层循环）走原
# 循环。这里逐项覆盖展开路径与「判据该拒绝」的路径，输出必须与 CPython 一致。

# 1) 基本升序：循环体内用 i，循环后 i 的值
s = 0
for i in range(5):
    s += i
print(s, i)

# 2) 常量起点
s = 0
for i in range(2, 7):
    s += i
print(s, i)

# 3) 空 range（0 次迭代：不展开，也不读循环变量）
n = 0
for i in range(10, 3):
    n += 1
print(n)

# 4) 负步长
s = 0
for i in range(5, 0, -1):
    s += i
print(s, i)

# 5) 正步长 2
s = 0
for i in range(0, 10, 2):
    s += i
print(s, i)

# 6) 负步长 3
s = 0
for i in range(10, 0, -3):
    s += i
print(s, i)

# 7) trip 刚好 8 / 超过 8（后者不展开）
s = 0
for i in range(8):
    s += i
print(s, i)
s = 0
for i in range(12):
    s += i
print(s, i)

# 8) 循环体内给循环变量重新赋值：不影响迭代
s = 0
for i in range(3):
    s += i
    i = 100
print(s, i)

# 9) continue
s = 0
for i in range(6):
    if i % 2 == 0:
        continue
    s += i
print(s, i)

# 10) for-else（正常结束执行 else）
s = 0
for i in range(4):
    s += i
else:
    s += 100
print(s, i)

# 11) 嵌套常量循环
s = 0
for i in range(3):
    for j in range(4):
        s += i * j
print(s, i, j)

# 12) 外层常量循环 + 内层 break（内层不展开，外层照常）
s = 0
for i in range(3):
    for j in range(5):
        if j == 2:
            break
        s += i + j
print(s, i, j)

# 13) 体内 raise：异常时机与展开前一致
try:
    s = 0
    for i in range(5):
        if i == 3:
            raise ValueError("boom")
        s += i
except ValueError as e:
    print("caught", e)

# 14) 体内 append（带副作用调用）
xs = []
for i in range(5):
    xs.append(i * i)
print(xs)

# 15) 常量下标读/写
a = [10, 20, 30, 40, 50]
s = 0
for i in range(5):
    s += a[i]
    a[i] = a[i] + 1
print(s, a)

# 16) while 循环的常量 trip（同一套判据：起始常量 + 常量步长）
i = 0
s = 0
while i < 4:
    s += i
    i += 1
print(s, i)

# --- expect ---
# 10 4
# 20 6
# 0
# 15 1
# 20 8
# 22 1
# 28 7
# 66 11
# 3 100
# 9 5
# 106 3
# 18 2 3
# 9 2 2
# caught boom
# [0, 1, 4, 9, 16]
# 150 [11, 21, 31, 41, 51]
# 6 4
