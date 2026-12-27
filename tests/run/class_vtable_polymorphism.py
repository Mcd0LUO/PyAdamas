# Object model: classes, fields, methods, inheritance, polymorphism
#
# This group pins the places where the object layer most often fails:
#   1. field offsets (including the prefix layout under inheritance)
#   2. vtable slots (overrides reuse the parent slot, new methods append at the end)
#   3. virtual calls when a subclass instance is held by a parent-typed variable
#   4. 8 parameters: those beyond registers go on the stack, self still takes the first
#   5. None checks on Optional fields
#   6. field initializers evaluate at construction; a subclass overriding __init__ still initializes them


class Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def norm2(self) -> int:
        return self.x * self.x + self.y * self.y

    def shift(self, d: int) -> None:
        self.x = self.x + d
        self.y = self.y + d

    def plus(self, o: Point) -> Point:
        return Point(self.x + o.x, self.y + o.y)


p: Point = Point(3, 4)
print("point", p.x, p.y, p.norm2())
p.shift(1)
print("shift", p.x, p.y, p.norm2())

q: Point = p.plus(Point(10, 20))
print("plus", q.x, q.y)


# -- Inheritance and method overrides --

class Animal:
    legs: int = 4

    def speak(self) -> str:
        return "..."

    def describe(self) -> str:
        return self.speak()

    def leg_count(self) -> int:
        return self.legs


class Dog(Animal):
    def speak(self) -> str:
        return "woof"


class Puppy(Dog):
    def speak(self) -> str:
        return "yip"

    def extra(self) -> str:
        return "puppy"


a: Animal = Animal()
d: Animal = Dog()
y: Animal = Puppy()
print("poly", a.describe(), d.describe(), y.describe(), d.leg_count())

# Overriding does not change the slot: names bound in the parent are callable on subclass instances
ps: list[Animal] = [Animal(), Dog(), Puppy()]
for one in ps:
    print("iter", one.speak(), one.leg_count())


# -- Field initializers --

class Defaults:
    a: int = 7
    b: str = "hi"

    def text(self) -> str:
        return self.b


class NoInit(Defaults):
    c: int = 9

    def __init__(self, c: int) -> None:
        self.c = c


n: NoInit = NoInit(42)
print("defaults", n.a, n.b, n.c, n.text())


# -- 8 parameters: self takes rdi, the next 5 go on the stack --

class Big:
    a: int
    b: int
    c: int
    d: int
    e: int
    f: int
    g: int
    h: int

    def __init__(self, a: int, b: int, c: int, d: int, e: int, f: int, g: int, h: int) -> None:
        self.a = a
        self.b = b
        self.c = c
        self.d = d
        self.e = e
        self.f = f
        self.g = g
        self.h = h

    def total(self) -> int:
        return self.a + self.b + self.c + self.d + self.e + self.f + self.g + self.h

    def mix(self, p: Point) -> int:
        return self.total() + p.norm2()


bg: Big = Big(1, 2, 3, 4, 5, 6, 7, 8)
print("big", bg.total(), bg.mix(Point(1, 1)))


# -- Object fields: linked list --

class Node:
    val: int
    next: "Node | None"

    def __init__(self, val: int) -> None:
        self.val = val
        self.next = None

    def total(self) -> int:
        acc: int = 0
        cur: Node | None = self
        while cur is not None:
            acc = acc + cur.val
            cur = cur.next
        return acc


n1: Node = Node(1)
n1.next = Node(2)
n1.next.next = Node(3)
print("list", n1.total())


# -- Default and keyword arguments --

class Vec:
    x: float
    y: float

    def __init__(self, x: float = 0.0, y: float = 0.0) -> None:
        self.x = x
        self.y = y

    def dot(self, o: Vec) -> float:
        return self.x * o.x + self.y * o.y


v1: Vec = Vec(1.5, 2.5)
v2: Vec = Vec(y=4.0)
print("vec", v1.x, v1.y, v2.x, v2.y, v1.dot(v2))


# -- Printing the object itself --

print(Point(0, 0))
print(Animal())

# -- Unannotated fields: self.x = ... grows in place --
# Most stdlib classes write no field annotations; this pins that 'assign then use' also works.

class Lazy:
    def __init__(self, n: int) -> None:
        self.n = n
        self.label = "lazy"

    def bump(self) -> None:
        self.n = self.n + 1

lz: Lazy = Lazy(1)
lz.bump()
lz.bump()
print("implicit", lz.n, lz.label)

# --- expect ---
# point 3 4 25
# shift 4 5 41
# plus 14 25
# poly ... woof yip 4
# iter ... 4
# iter woof 4
# iter yip 4
# defaults 7 hi 42 hi
# big 36 38
# list 6
# vec 1.5 2.5 0.0 4.0 10.0
# <Point object>
# <Animal object>
# implicit 3 lazy
