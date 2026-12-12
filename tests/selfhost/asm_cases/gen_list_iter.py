# R60：生成器体内遍历 list 参数（序列/长度/下标落帧槽 + cond 每轮重读 len）
def doubled(xs: list[int]):
    for x in xs:
        yield x * 2

def total(xs: list[int]) -> int:
    s: int = 0
    for v in doubled(xs):
        s += v
    return s

print(total([1, 2, 3]))
