# for-range loop + yield in generator body (loop state across suspend: counter/bound in frame slots)
def gen(n: int):
    for i in range(n):
        yield i * 3

def total(n: int) -> int:
    s: int = 0
    for v in gen(n):
        s += v
    return s

print(total(5))
print(total(0))
