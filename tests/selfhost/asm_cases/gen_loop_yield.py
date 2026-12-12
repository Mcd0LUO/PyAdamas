# R60：生成器体内的 for-range 循环 + yield（循环状态跨挂起：计数器/上界落帧槽）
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
