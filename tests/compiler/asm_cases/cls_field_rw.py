class A:
    x: int


a: A = A()
a.x = 7
print(a.x)
a.x = a.x * 3
print(a.x)
