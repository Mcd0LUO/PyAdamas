l = []
for i in range(200):
    l.append([i, i * 2])
print(len(l), l[0][1], l[-1][1])

s = ""
for i in range(100):
    s += "x"
print(len(s), s[:3], s[-3:])

d = {}
for i in range(100):
    d[str(i)] = i * i
print(len(d), d["99"], d["10"])

vals: list[object] = []
for i in range(50):
    vals.append(i)
    vals.append(i + 0.5)
    vals.append(str(i))
print(len(vals), vals[0], vals[1], vals[2])

a = []
a.append(a)
b = [a, 1]
del a, b
print("cycle-ok")

print("".join(["a", "b", "c"]))
print([1, 2] + [3])
print({1, 2, 3} == {3, 2, 1})
