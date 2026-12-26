# top-level int globals + top-level for + global AugAssign (load/store.global)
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
