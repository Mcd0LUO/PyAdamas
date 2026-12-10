l: list[int] = [1, 2, 3, 4]
i: int = 0
s: int = 0
while i < len(l):
    s += l[i]
    l[i] = s
    i += 1
print(s, l[0], l[3])
