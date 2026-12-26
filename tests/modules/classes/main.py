import shapes

p = shapes.Point(3, 4)
print(p.norm2())
print(p.z)
p.move(1, 1)
print(p.x, p.y)

from shapes import Point
q = Point(1)
print(q.x, q.y, q.z)
q.z = 7
print(q.norm2() + q.z)
import shapes

p = shapes.Point(x=3, y=4)
print(p.norm2())

c = shapes.Child()
print(c.n, c.label(), c.total(10))
d = shapes.Child(n=7, tag="d")
print(d.n, d.label(), d.total(1))

from shapes import Child
e = Child(9, "e")
print(e.label(), e.n)

# Cross-module function returning a class instance: interface serializes class ref by name
r = shapes.make_point(5, 12)
print(r.norm2())

# Exported class __init__ with *args/**kwargs
v = shapes.Var(1, 2, 3, tag="v")
print(v.count, v.first, v.tag)
w = shapes.Var()
print(w.count, w.first, w.tag)

# Imported class used as a value: runtime class object, construction and __name__
C = shapes.Point
z = C(6, 8)
print(z.norm2())
print(C.__name__)
print(isinstance(z, C))

from shapes import Point as Q
g = Q
print(g(9).x)

# --- expect ---
# 25
# 5
# 4 5
# 1 0 5
# 8
# 25
# 2 child 12
# 7 d 8
# e 9
# 169
# 3 1 v
# 0 0 -
# 100
# Point
# True
# 9
