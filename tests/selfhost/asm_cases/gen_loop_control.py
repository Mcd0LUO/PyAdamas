# R60：生成器循环体里的 break/continue + if 分支 + 循环内多次 yield
def gen(n: int):
    for i in range(n):
        if i == 1:
            continue
        if i == 4:
            break
        yield i
        yield i + 100

print(list(gen(8)))
