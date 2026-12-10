# for i in range(n) / 嵌套 / 累加
total: int = 0
for i in range(10):
    total += i
print(total)

for i in range(5):
    for j in range(i):
        print(i * 10 + j)

def sum_to(n: int) -> int:
    s: int = 0
    for i in range(n):
        s += i + 1
    return s

print(sum_to(10))
print(sum_to(0))

# 正常耗尽后循环变量保留最后一次迭代值（CPython 语义）
for i in range(3):
    pass
print(i)
for j in range(5, 1, -2):
    pass
print(j)
# 循环体改循环变量不影响迭代次数（range 迭代器与 target 解耦）
for m in range(3):
    print(m)
    m = 10
print(m)
