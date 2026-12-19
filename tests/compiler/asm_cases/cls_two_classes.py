class A:
    x: int


class B:
    y: int


a: A = A()
b: B = B()
a.x = 1
b.y = 2
print(a.x, b.y)
b.y = a.x + b.y
print(a.x, b.y)
