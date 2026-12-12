# R60：生成器体内迭代另一个生成器并 yield（for-gen 流式迭代）
def inner(n: int):
    for i in range(n):
        yield i + 1

def outer(n: int):
    for x in inner(n):
        yield x * 10

print(list(inner(3)))
print(list(outer(3)))
