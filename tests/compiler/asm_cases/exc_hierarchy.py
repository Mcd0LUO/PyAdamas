# 自定义异常类层次：多级继承 + 父类捕获（pa_exc_register 名字链）。
class Base(Exception):
    pass


class Mid(Base):
    pass


class Leaf(Mid):
    pass


def throw(n: int) -> int:
    if n == 0:
        raise Leaf("leaf")
    if n == 1:
        raise Mid("mid")
    return n


def run(n: int) -> int:
    c = 0
    try:
        throw(n)
    except Base as e:
        c += 1
        c += len(e.args)
    return c


r0 = run(0)
r1 = run(1)
r2 = run(2)
print(r0, r1, r2)