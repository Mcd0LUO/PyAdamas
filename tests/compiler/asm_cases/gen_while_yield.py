# while loop + yield in generator body (resume at suspension point in loop body)
def gen(n: int):
    i: int = 0
    while i < n:
        yield i * 2
        i += 1

def collect(n: int) -> int:
    c: int = 0
    for v in gen(n):
        c += v
    return c

print(collect(4))
