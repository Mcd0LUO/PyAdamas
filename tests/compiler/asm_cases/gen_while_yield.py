# R60：生成器体内的 while 循环 + yield（循环体挂起点续跑）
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
