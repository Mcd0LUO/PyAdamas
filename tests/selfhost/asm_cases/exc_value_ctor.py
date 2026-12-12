# R60 cov-exc2：内建异常值构造（非 raise 的表达式位置）+ args/str/type 属性。
# 多位置实参异常的 str 口径与 CPython 不同（pyadamas "(a, b)"），这里只打印 args。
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
