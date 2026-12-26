# builtin exception value construction (expression position, not raise) + args/str/type attrs.
# multi-arg exception str differs from CPython (pyadamas "(a, b)"); only args printed here.
e = ValueError("x")
print(str(e), len(e.args))

m = TypeError("a", "b")
print(len(m.args), m.args[0], m.args[1])
print(type(m).__name__)

n = KeyError("k")
print(len(n.args), type(n).__name__)

o = OSError("o")
print(o.__cause__ is None, str(o))


def build() -> int:
    v = ValueError("inner")
    print(str(v), v.args[0])
    try:
        raise v
    except ValueError as c:
        print("caught", str(c), len(c.args))
    return 1


print(build())
