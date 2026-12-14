# R60 cov-class：字段默认值的继承（构造点按基类链 root→derived 初始化）。
class Base:
    x: int = 4
    y: int = 5

class Sub(Base):
    s: str = "sub"

    def __init__(self, k: int) -> None:
        self.k = k

a: Base = Base()
b: Sub = Sub(1)
print(a.x, a.y)
print(b.k, b.x, b.y, b.s)
