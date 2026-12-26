# An exception thrown by a subgenerator's finally during close() must propagate outward, not be swallowed;
# before propagating, each delegating finally runs from inner to outer.

log = []


def inner():
    try:
        yield 1
    finally:
        log.append("inner")
        raise ValueError("cleanup")


def outer():
    yield from inner()


it = outer()
print(next(it))
try:
    it.close()
except ValueError as e:
    print("caught ValueError:", e)
print(log)

# close already failed with exception: generator terminated, closing again does not raise.
it.close()
print("second close ok")
print(log)

chain = []


def leaf():
    try:
        yield 3
    finally:
        chain.append("leaf")
        raise ValueError("leaf cleanup")


def middle():
    try:
        yield from leaf()
    finally:
        chain.append("middle")


def top():
    try:
        yield from middle()
    finally:
        chain.append("top")


t = top()
print(next(t))
try:
    t.close()
except ValueError as e:
    print("caught ValueError:", e)
print(chain)

# --- expect ---
# 1
# caught ValueError: cleanup
# ['inner']
# second close ok
# ['inner']
# 3
# caught ValueError: leaf cleanup
# ['leaf', 'middle', 'top']
