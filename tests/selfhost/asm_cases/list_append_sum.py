l: list[int] = []
i: int = 0
while i < 6:
    l.append(i * i)
    i += 1
print(len(l))
n: int = 0
j: int = 0
while j < len(l):
    n += l[j]
    j += 1
print(n)
