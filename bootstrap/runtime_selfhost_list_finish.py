l: list[int] = []
for i in range(100):
    l.append(i * 2)
print(len(l), l[0], l[-1], l[50])
l[10] = 99
print(l[10], l[11])
del l[:5]
print(len(l), l[0], l[-1])
print(l[1:6])
t = (1, "a", 3.5, None)
print(len(t), t[0], t[1], t[2], t[3])
big: list[str] = []
for i in range(80):
    big.append("s" + str(i))
print(len(big), big[0], big[-1])
big[1] = "X"
print(big[0], big[1], big[2])
print(len(big[5:20]), big[5:8])
del big[:10]
print(len(big), big[0], big[-1])
mixed: list[object] = []
mixed.append(1)
mixed.append(1.5)
mixed.append("x")
mixed.append(True)
print(mixed)
print(list(range(0)), list(range(1)))
