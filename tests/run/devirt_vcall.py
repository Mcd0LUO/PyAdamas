# pyadamas: vdevirt
# 虚调用去虚拟化（PYADAMAS_DEVIRT_VCALL，默认关）的语义钉子：入口模块且无 import 时，
# 同一 vtable 槽的全部非空实现指向同一函数 → VCall 改直调；出现不同实现时必须
# 保持虚分派（误直调会绕过覆盖实现、读到基类的值）。输出与 CPython 逐字节一致。
#
# 覆盖的槽（-O1 IR 里 vtable 的槽号见注释）：
#   1) area   —— 基类实现 + 两个不覆盖的子类共用（唯一 → 直调）；
#   2) scaled —— 同上，带一个整型实参（接收者 + 实参的调用规约不能变）；
#   3) tag    —— 一个子类覆盖（不唯一 → 必须保留 vcall，按运行期类分派）；
#   4) value  —— @property getter，一个子类覆盖（不唯一 → 保留 vcall）；
#   0) __init__ —— 两组类各有不同实现（不唯一 → 构造包装里的 vcall 保留）。
#
# 每个类都有子类 ⇒ 都不是终态类，lower 在调用点不会直接发 call.direct；
# 否则 baseline 上就没有 VCall，这个用例测不到本 pass。


class Shape:
    def __init__(self, n: int) -> None:
        self.n = n

    def area(self) -> int:
        return self.n

    def scaled(self, k: int) -> int:
        return self.n * k

    def tag(self) -> int:
        return 1


class Square(Shape):
    def tag(self) -> int:
        return 2


class Circle(Shape):
    pass


def area_of(s: Shape) -> int:
    return s.area()


def scaled_of(s: Shape, k: int) -> int:
    return s.scaled(k)


def tag_of(s: Shape) -> int:
    return s.tag()


shapes: list[Shape] = [Shape(3), Square(4), Circle(5)]
total: int = 0
for i in range(5):
    for s in shapes:
        total += area_of(s) + scaled_of(s, 2) + tag_of(s)
print("loop", total)

print("area", area_of(Square(7)), area_of(Circle(9)), area_of(Shape(11)))
print("tag", tag_of(Square(7)), tag_of(Circle(9)), tag_of(Shape(11)))
print("scaled", scaled_of(Circle(6), 3))


class Box:
    def __init__(self, v: int) -> None:
        self.v = v

    @property
    def value(self) -> int:
        return self.v


class BoxFlat(Box):
    pass


class BoxDoubled(Box):
    @property
    def value(self) -> int:
        return self.v * 2


def read_value(b: Box) -> int:
    return b.value


print("prop", read_value(Box(4)), read_value(BoxFlat(5)), read_value(BoxDoubled(6)))


# --- expect ---
# loop 200
# area 7 9 11
# tag 2 1 1
# scaled 18
# prop 4 5 12
