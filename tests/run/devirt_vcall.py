# pyadamas: vdevirt
# 虚调用去虚拟化（PYADAMAS_DEVIRT_VCALL，默认关）的语义钉子：入口模块且无 import 时，
# 同一 vtable 槽的全部非空实现指向同一函数 → VCall 改直调；出现不同实现时必须
# 保持虚分派（误直调会绕过覆盖实现、读到基类的值）。输出与 CPython 逐字节一致。
#
# 两条规则都钉：A「槽全局唯一」（P5）与 B「接收者静态类的子类闭包内唯一」（P7）。
# B 的关键：无关类覆盖同名槽不能让本调用点失效（A 失效、B 命中），而**子类**
# 覆盖时必须保留虚分派；多继承 thunk 槽（下标与基类实现不同）保守放过。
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


# ── B 规则（P7：静态接收者类特化）────────────────────────────────────
# 下面前两组刻意让「槽全局唯一」（A 规则）失效：Other 在自己的 vtable 里也
# 覆盖了 weight/kind 这两个槽（槽按方法名全局分配）。但 weight_of/kind_of 的
# 接收者静态类型是 Ledger，闭包 {Ledger, SubLedger} 内实现唯一 → B 规则命中。
# 反向：Meter 覆盖了 weight，Ledger 闭包不再唯一 → 必须保留虚分派（否则
# weight_of(Meter(3)) 会拿到基类实现 3 而不是 30）。


class Ledger:
    def __init__(self, n: int) -> None:
        self.n = n

    def weight(self) -> int:
        return self.n

    def kind(self) -> str:
        return "ledger"


class SubLedger(Ledger):
    pass


class Other:
    def weight(self) -> int:
        return -1

    def kind(self) -> str:
        return "other"


class Meter(Ledger):
    def weight(self) -> int:
        return self.n * 10


def weight_of(x: Ledger) -> int:
    return x.weight()


def kind_of(x: Ledger) -> str:
    return x.kind()


print("static", weight_of(Ledger(7)), weight_of(SubLedger(8)), kind_of(SubLedger(9)))
print("override", weight_of(Meter(3)), weight_of(SubLedger(4)))
print("other", Other().weight(), Other().kind())


# 多继承：BaseB 的槽在 Multi 的 vtable 里是 adjustor thunk（与 BaseB 自己的
# 实现不同下标）→ B 规则保守放过（必须，否则漏掉 self 调整）；BaseA 是布局
# 基类，Multi 的槽里仍是同一个实现 → 可以直调。
class BaseA:
    def val(self) -> int:
        return 3


class BaseB:
    def val(self) -> int:
        return 4


class Multi(BaseA, BaseB):
    pass


def val_of_a(x: BaseA) -> int:
    return x.val()


def val_of_b(x: BaseB) -> int:
    return x.val()


print("mi", val_of_a(Multi()), val_of_b(Multi()), val_of_a(BaseA()))


# 中段静态类型（正例）：PA.m 与 PB.m 全局冲突（A 规则失效），接收者静态类型
# 是 PB，闭包 {PB, PC} 内实现唯一（PC 不覆盖）→ B 规则命中。
class PA:
    def m(self) -> int:
        return 1


class PB(PA):
    def m(self) -> int:
        return 2


class PC(PB):
    pass


def call_pb(x: PB) -> int:
    return x.m()


print("mid", call_pb(PB()), call_pb(PC()))


# 中段静态类型（反例）：NC 覆盖 NB.m，闭包 {NB, NC} 不唯一 → 必须虚分派。
class NA:
    def m(self) -> int:
        return 5


class NB(NA):
    def m(self) -> int:
        return 6


class NC(NB):
    def m(self) -> int:
        return 7


def call_nb(x: NB) -> int:
    return x.m()


print("mid2", call_nb(NB()), call_nb(NC()))

# 属性访问器：CellSub 不覆盖 value，闭包内 getter/setter 唯一；CellOther 是
# 无关类，同时覆盖 getter/setter 槽，A 规则失效、B 规则仍命中。
class Cell:
    def __init__(self, v: int) -> None:
        self.v = v

    @property
    def value(self) -> int:
        return self.v

    @value.setter
    def value(self, x: int) -> None:
        self.v = x


class CellSub(Cell):
    pass


class CellOther:
    @property
    def value(self) -> int:
        return -100


def bump(c: Cell, d: int) -> int:
    c.value = c.value + d
    return c.value


print("prop2", bump(Cell(4), 3), bump(CellSub(5), 6), CellOther().value)


# 绑定方法 / 静态方法 / 类方法不是 VCall 直调候选，B 规则不能误伤。
class Op:
    def __init__(self, base: int) -> None:
        self.base = base

    def apply(self, x: int) -> int:
        return self.base + x

    @staticmethod
    def twice(x: int) -> int:
        return x * 2

    @classmethod
    def hundred(cls) -> int:
        return 100


op = Op(10)
bound = op.apply
print("bound", bound(5), Op.twice(3), op.twice(4), Op.hundred(), op.hundred())


# --- expect ---
# loop 200
# area 7 9 11
# tag 2 1 1
# scaled 18
# prop 4 5 12
# static 7 8 ledger
# override 30 4
# other -1 other
# mi 3 3 3
# mid 2 2
# mid2 6 7
# prop2 7 11 -100
# bound 15 6 8 100 100
