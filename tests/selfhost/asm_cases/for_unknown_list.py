# R56 covunk：list[unknown] 迭代（空 list 的洞无证据时 stage0 循环变量 unknown）。
a: list = []
print(len(a))
s: int = 0
for v in a:
    s += 1
    print(v)
print(s)
