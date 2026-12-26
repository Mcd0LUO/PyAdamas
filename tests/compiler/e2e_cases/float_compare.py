# float comparisons (with int mix, negatives, equality)
a: float = 1.5
b: float = -2.5
print(a < 2.0)
print(a > 2.0)
print(a == 1.5)
print(a != 1.5)
print(a <= 1.5)
print(a >= 1.5)
print(b < 0)
print(b == -2.5)
print(3 > 2.5)
print(2.5 > 3)
print(1.5 + 0.5 == 2.0)
i: int = 0
f: float = 0.0
while f < 2.0:
    i += 1
    f += 0.5
print(i)
if f == 2.0:
    print(100)
else:
    print(200)
