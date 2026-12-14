# R60 cov-class：类体字段默认值（字面量）——类体求值点存一份、构造点/ctor
# 重新发射字面量（stage0 0.579 口径）；无 __init__ 与有 __init__ 两种形态。
class Plain:
    x: int = 5
    y: int = 6
    label: str = "p"
    ratio: float = 0.5

class WithInit:
    a: int = 7
    b: str = "hi"

    def __init__(self, k: int) -> None:
        self.k = k

p: Plain = Plain()
w: WithInit = WithInit(3)
print(p.x, p.y, p.label, p.ratio)
print(w.k, w.a, w.b)
