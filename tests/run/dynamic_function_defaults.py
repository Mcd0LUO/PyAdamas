def factory(flag: bool):
    def first(x: int = 1) -> int:
        return x + 10
    def second(x: int = 2) -> int:
        return x + 20
    if flag:
        return first
    return second

functions = [factory(True), factory(False)]
print(functions[0](), functions[1]())


a = factory(True)
b = factory(False)
print(a(), b())


print(factory(True)(), factory(False)(3))


def inc(x: int = 1) -> int:
    return x + 10

def dec(x: int = 2) -> int:
    return x + 20

d = {"a": inc, "b": dec}
print(d["a"](), d["b"](x=4))


def apply(fn) -> int:
    return fn()

print(apply(inc), apply(dec))

# --- expect ---
# 11 22
# 11 22
# 11 23
# 11 24
# 11 22
