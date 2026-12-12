# close() 的清理顺序：yield from 链由内到外，重复 close / 已耗尽 / 未启动都不应重跑 finally。

order = []


def a():
    try:
        yield 1
    finally:
        order.append("a")


def b():
    try:
        yield from a()
    finally:
        order.append("b")


def c():
    try:
        yield from b()
    finally:
        order.append("c")


it = c()
print(next(it))
it.close()
print(order)

# 重复 close：已经关闭的生成器直接返回，不再跑 finally。
it.close()
print(order)

exhausted = []


def once():
    try:
        yield 7
    finally:
        exhausted.append("once")


g = once()
print(next(g))
try:
    next(g)
except StopIteration:
    print("StopIteration")
print(exhausted)

# 正常耗尽后再 close 同样是空操作。
g.close()
print(exhausted)

fresh = []


def never_started():
    try:
        yield 8
    finally:
        fresh.append("fresh")


h = never_started()
h.close()
h.close()
print(fresh)

twice = []


def x():
    try:
        yield 1
    finally:
        twice.append("x")


def y():
    try:
        yield from x()
    finally:
        twice.append("y")


it2 = y()
print(next(it2))
it2.close()
it2.close()
print(twice)

# --- expect ---
# 1
# ['a', 'b', 'c']
# ['a', 'b', 'c']
# 7
# StopIteration
# ['once']
# ['once']
# []
# 1
# ['x', 'y']
