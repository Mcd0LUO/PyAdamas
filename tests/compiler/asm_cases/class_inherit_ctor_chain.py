# 继承 __init__（pass 子类）与两级继承链的构造/方法直调。
class Base:
    def __init__(self, x: int) -> None:
        self.x = x
    def val(self) -> int:
        return self.x

class Inherit(Base):
    pass

class Inherit2(Inherit):
    pass

b = Base(7)
h = Inherit(8)
h2 = Inherit2(9)
print(b.val(), h.val(), h2.val())
print(h.x, h2.x)
