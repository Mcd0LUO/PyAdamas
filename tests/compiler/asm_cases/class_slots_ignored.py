# R60 cov-class：__slots__（stage0 口径：双下划线类变量不是类属性，按模块级
# 语句在类定义点求值；无布局语义 = 接受标记、不建模）。
class C:
    __slots__ = ("a", "b")

    def __init__(self) -> None:
        self.a = 1

c: C = C()
print(c.a)
