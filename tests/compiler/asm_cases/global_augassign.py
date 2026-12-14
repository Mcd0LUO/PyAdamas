# R31 asm3：顶层 int 全局 + 顶层 for + 全局 AugAssign（load/store.global）
total: int = 0
prod: int = 1

for i in range(1, 6):
    total += i
    prod *= i
    if i % 2 == 0:
        total += i // 2

print(total)
print(prod)
print(total % 7)
