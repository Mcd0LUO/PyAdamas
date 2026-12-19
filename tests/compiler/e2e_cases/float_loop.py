# float 条件循环（值都取二进制精确数，输出与 CPython 逐字节一致）
f: float = 0.5
while f < 4.0:
    f *= 2.0
    print(f)

g: float = 10.0
while g > 1.0:
    g = g / 2.0
print(g)

h: float = 0.0
for i in range(1, 5):
    h += 0.25 * i
print(h)

def harm(n: int) -> float:
    s: float = 0.0
    for i in range(1, n + 1):
        s += 1.0 / float(i)
    return s

print(harm(4))
