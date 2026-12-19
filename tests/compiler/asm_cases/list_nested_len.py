l: list[int] = [1, 2, 3]
n: int = len(l)
i: int = 0
while i < n:
    l[i] = l[i] * 2
    i += 1
print(n, l[0], l[2])
