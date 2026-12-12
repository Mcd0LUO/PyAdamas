# R60：生成器体内嵌套 for 循环 + 内层 yield（内外层计数器/上下界都在帧槽）
def pairs(n: int):
    for i in range(n):
        for j in range(i):
            yield i * 10 + j

print(list(pairs(4)))
