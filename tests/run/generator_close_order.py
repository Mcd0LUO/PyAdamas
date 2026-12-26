# close() cleanup order: yield from chain from inner to outer; repeated close / exhausted / not started must not rerun finally.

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

# Repeated close: an already-closed generator returns directly without rerunning finally.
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

# close after normal exhaustion is also a no-op.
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
