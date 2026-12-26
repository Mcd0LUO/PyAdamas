# for x in list[int]: variable / literal / accumulation / counting
xs: list[int] = [3, 1, 4, 1, 5]
total: int = 0
for x in xs:
    total += x
print(total)

odd: int = 0
for x in xs:
    if x % 2 == 1:
        odd += 1
print(odd)

for x in [10, 20, 30]:
    print(x)

def total_of(xs2: list[int]) -> int:
    s: int = 0
    for x in xs2:
        s += x
    return s

print(total_of(xs))
print(total_of([7, 8, 9]))
