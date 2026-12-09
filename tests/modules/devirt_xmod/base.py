# 被导入的基类模块：本模块内部对 Shape.area 的调用是 VCall —— 即使本模块里
# Shape 没有子类，也**不能**按「槽实现唯一」直调化：导入方会继承 Shape 并
# 覆盖 area()，覆盖实现编在另一个模块里，本模块的 vtable 看不到它。
# （lower 的 sealed_classes_ 同样只对入口模块生效，理由相同。）
class Shape:
    def __init__(self, n: int) -> None:
        self.n = n

    def area(self) -> int:
        return self.n


def area_of(s: Shape) -> int:
    return s.area()
