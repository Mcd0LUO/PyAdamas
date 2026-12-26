# range(start, stop) / range(start, stop, step) / negative step / break / continue
for i in range(5, 0, -1):
    print(i)

for i in range(0, 10, 3):
    print(i)

for i in range(-3, 3):
    print(i)

s: int = 0
for i in range(100):
    if i % 2 == 0:
        continue
    if i > 20:
        break
    s += i
print(s)

for i in range(10, 4, -2):
    print(i)
