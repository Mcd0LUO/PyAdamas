a: str = "p"
b: str = a + "q"
c: str = b + a
print(b, c, len(c))
a += b
print(a, len(a))
