# for i in range(n) / nested / accumulation
total: int = 0
for i in range(10):
    total += i
print(total)

for i in range(5):
    for j in range(i):
        print(i * 10 + j)

def sum_to(n: int) -> int:
    s: int = 0
    for i in range(n):
        s += i + 1
    return s

print(sum_to(10))
print(sum_to(0))

# after normal exhaustion the loop variable keeps its last value (CPython semantics)
for i in range(3):
    pass
print(i)
for j in range(5, 1, -2):
    pass
print(j)
# modifying the loop variable in the body does not affect iteration count (range iterator decoupled from target)
for m in range(3):
    print(m)
    m = 10
print(m)
