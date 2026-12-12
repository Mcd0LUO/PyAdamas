# 单继承字段拼接 + 方法覆盖（vcall 与终态类直调两种形态）。
class Base:
    x: int
    def __init__(self, x: int) -> None:
        self.x = x
    def val(self) -> int:
        return self.x
    def twice(self) -> int:
        return self.x * 2

class Sub(Base):
    y: int
    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y
    def val(self) -> int:
        return self.x + self.y

def use(b: Base) -> int:
    return b.val() + b.twice()

b = Base(3)
s = Sub(4, 5)
print(use(b), use(s))
print(s.val(), s.twice(), s.y)
