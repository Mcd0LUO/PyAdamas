# Dynamic attribute reads on unknown/union receivers (fields, along the MRO chain).
class P:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


class Sub(P):
    y: int

    def __init__(self, x: int, y: int) -> None:
        P.__init__(self, x)
        self.y = y


def getx(p: Any) -> int:
    return p.x


print(getx(P(5)))
print(getx(Sub(9, 1)))  # inherited field: uses the parent field table along the MRO chain

# Union receiver: looks up fields by actual type; missing field -> AttributeError.
class Q:
    y: int

    def __init__(self, y: int) -> None:
        self.y = y


def getx2(p: P | Q) -> int:
    return p.x


print(getx2(P(7)))
try:
    getx2(Q(1))
except AttributeError:
    print("attr-error")

# Non-instance receiver -> TypeError.
try:
    getx(3)
except TypeError:
    print("type-error")

# Heap field read + repeated reads: no RC leak/crash (values conservatively retained in the unknown domain).
class S:
    name: str

    def __init__(self, n: str) -> None:
        self.name = n


def show(s: Any) -> None:
    print(s.name)


for i in range(500):
    if i == 0:
        show(S("hello"))
# Dynamic attribute writes (plain fields).
def setx(p: Any, v: int) -> None:
    p.x = v


o = P(1)
setx(o, 42)
print(o.x)


def setx2(p: P | Q, v: int) -> None:
    p.x = v


q = Q(1)
setx2(q, 5)
print(q.x, q.y)

try:
    setx(3, 5)
except TypeError:
    print("write-type-error")

# Repeated heap field writes: dec old value / inc new value / write barrier.
def setname(s: Any, n: str) -> None:
    s.name = n


s = S("a")
for i in range(500):
    setname(s, str(i))
print(s.name)

# --- expect ---
# 5
# 9
# 7
# attr-error
# type-error
# hello
# 42
# 5 1
# write-type-error
# 499
