# CPython oracle for P1-3a integer-key dict and set lookup fast paths.
d: dict[int, int] = {}
i = 0
while i < 64:
    d[i] = i * 3 + 1
    i += 1

print(len(d), d[0], d[17], d[63], 0 in d, 63 in d, 64 in d)
print(d.get(10, -1), d.get(999, -1))

del d[17]
del d[32]
print(len(d), 17 in d, 32 in d, d.get(17, -9), d[18])

d[100000] = 77
print(100000 in d, d[100000], d.get(-5, -2))

s: set[int] = {1, 3, 5, 7, 9, 11, 13, 15, 17, 19}
print(1 in s, 19 in s, 2 in s, 20 in s)

sd: dict[str, int] = {"a": 1, "b": 2}
print("a" in sd, "c" in sd, sd["b"])

try:
    print(d[555])
except KeyError as e:
    print("kerr", len(str(e)) > 0)
