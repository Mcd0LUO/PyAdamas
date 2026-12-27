# Unary dunders on user classes: __neg__ / __pos__ / __invert__ / __abs__ / __bool__ / __len__.
# These had no dispatch in lowering and took the object pointer as a machine integer to negate, then refcounted by the
# result's static type (user class = heap type) -- wild pointer, runtime SIGSEGV.
import operator


# Field annotations written in __init__ (self.x: int = x): when the AnnAssign receiver
# type is not registered, lowering treated it as an unsupported assignment target and errored.
class Ann:
    def __init__(self, x: int) -> None:
        self.x: int = x

    def __neg__(self) -> int:
        return -self.x


class Vec:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def __neg__(self) -> int:
        return -self.x

    def __pos__(self) -> int:
        return self.x

    def __invert__(self) -> int:
        return ~self.x

    def __abs__(self) -> int:
        return abs(self.x)


# The return type is the user class itself: the result must be a normal heap object, assignable and printable.
class Frac:
    n: int
    d: int

    def __init__(self, n: int, d: int) -> None:
        self.n = n
        self.d = d

    def __neg__(self) -> "Frac":
        return Frac(-self.n, self.d)

    def __pos__(self) -> "Frac":
        return Frac(self.n, self.d)

    def __abs__(self) -> "Frac":
        return Frac(abs(self.n), self.d)

    def __str__(self) -> str:
        return str(self.n) + "/" + str(self.d)


class Truthy:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __bool__(self) -> bool:
        return self.v > 0


class Sized:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __len__(self) -> int:
        return self.n


# The literal reproduction shape from the task: the annotation is written in __init__
a: Ann = Ann(3)
print(-a)

v: Vec = Vec(3)
print(-v, +v, ~v, abs(v))
print(-Vec(-5), abs(Vec(-5)))

f: Frac = Frac(-3, 4)
print(-f, +f, abs(f))
g: Frac = -f
print(g, g.n, g.d)

# When the result is int it can take part in later integer arithmetic and annotations.
n: int = -v
print(n, n * 2, n + 1)

# The operator module's four wrapper functions take the same dunder dispatch.
print(operator.neg(v), operator.pos(v), operator.invert(v), operator.abs(v))
print(operator.neg(f), operator.pos(f), operator.abs(f))

# Truthiness: __bool__ first, then __len__ non-zero, and only then the pointer null check.
print(bool(Truthy(1)), bool(Truthy(0)), not Truthy(1), not Truthy(0))
print(bool(Sized(2)), bool(Sized(0)), not Sized(2), not Sized(0))
if Truthy(5):
    print("truthy")
if not Truthy(-5):
    print("falsy")
print(len(Sized(7)))

# Same-named dunders on different classes do not affect each other.
print(-Vec(10) + -Vec(20), -Frac(1, 2))

# --- expect ---
# -3
# -3 3 -4 3
# 5 5
# 3/4 -3/4 3/4
# 3/4 3 4
# -3 -6 -2
# -3 3 -4 3
# 3/4 -3/4 3/4
# True False False True
# True False False True
# truthy
# falsy
# 7
# -30 -1/2
