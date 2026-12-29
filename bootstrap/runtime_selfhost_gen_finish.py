def gen(n: int):
    i = 0
    while i < n:
        received = yield i * 2
        if received is not None:
            i = received
        else:
            i = i + 1
    return n


g = gen(3)
print(next(g))
print(g.send(2))
try:
    next(g)
except StopIteration:
    print("stop")

g2 = gen(5)
print(next(g2))
g2.close()
try:
    next(g2)
except StopIteration:
    print("closed")

g3 = gen(5)
print(next(g3))
try:
    g3.throw(ValueError("x"))
except ValueError as e:
    print("threw", str(e))


def sub() -> int:
    yield 1
    return 7


def outer():
    r = yield from sub()
    yield r + 1


o = outer()
print(next(o))
print(next(o))
try:
    next(o)
except StopIteration:
    print("outer-stop")

print(next(iter([4, 5]), 99))
print(next(iter([]), 99))
print(next(iter("ab")))
