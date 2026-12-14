# R60：yield from 序列形态（range/bytes/list/tuple 归一化 + 下标循环）
def g():
    yield from range(3)
    yield from b"ab"
    yield from [7, 8]
    yield from (9,)

print(list(g()))
