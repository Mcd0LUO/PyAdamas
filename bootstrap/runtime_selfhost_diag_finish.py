class E:
    pass


def f(n: int) -> int:
    if n < 0:
        raise ValueError("neg")
    return n * 2


print(f(3))
try:
    f(-1)
except ValueError as e:
    print("caught", str(e))
print([1, "a", 2.5])
obj = E()
print(obj is obj, isinstance(obj, E))
