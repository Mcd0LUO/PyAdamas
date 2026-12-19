# pyadamas: devirt-guard
# 多实现 VCall 的 2 路守卫直调（PYADAMAS_DEVIRT_GUARD，默认关）的语义钉子。
#
# 形状取自 obj_dispatch：基类引用在热循环里调用同一槽，闭包内恰好两种实现
# （基类实现 + 一个子类实现，另一个子类继承它）→ opt 遍把两个实现下标标到
# VCall 上，后端发射「比较 vtable 槽里的实现指针 → 命中直调 / 未命中回退原
# vcall」。本用例钉住：
#   1) 两实现槽（weight：带实参，不会走 INLINE_OPT 的整数叶子内联）：两种
#      接收者都命中守卫，直调入口必须与被覆盖的慢路径一致；
#   2) 零参整数叶子槽（area）：叶子内联仍然优先（与 INLINE_OPT 路径的
#      overlap），输出必须与 CPython 一致；
#   3) 单实现槽（rank）：开门控时 A/B 规则一并执行 → 仍然是直调；
#   4) 闭包内三种实现（score）：热多态点不生成守卫，必须逐次虚分派；
#   5) 同槽的非布局基类实现 + 继承遮蔽（val）：B 规则直调一个调用点，2 路
#      守卫覆盖另一个调用点（两个候选都是合法实现入口）。
#
# 注意：本用例**不能** import（含 from typing import Any）—— 2 路守卫与 A/B
# 规则共用「入口模块 + 无 import ⇒ 类集合与 vtable 封闭」前提。闭包外的接收
# 者（Any 注入的非子类实例）在单模块内不可构造，回退路径由 4) 的「不生成
# 守卫」与守卫链的线性结构保证；因此这里不钉 Any 注入形态。
# 输出与 CPython 逐字节一致。


class Shape:
    def __init__(self, w: int) -> None:
        self.w = w

    def area(self) -> int:
        return 0

    def weight(self, k: int) -> int:
        return k + 1


class Rect(Shape):
    def __init__(self, w: int, h: int) -> None:
        self.w = w
        self.h = h

    def area(self) -> int:
        return self.w * self.h

    def weight(self, k: int) -> int:
        return self.w * k


class Square(Rect):
    def __init__(self, s: int) -> None:
        self.w = s
        self.h = s


def area_of(s: Shape) -> int:
    return s.area()


def weight_of(s: Shape, k: int) -> int:
    return s.weight(k)


shapes: list[Shape] = [Shape(5), Rect(3, 4), Square(6), Rect(2, 2), Square(1)]
total: int = 0
for r in range(3):
    for s in shapes:
        total += weight_of(s, 2) * 10 + area_of(s)
print("dispatch", total)


# 单实现槽：rank 全局唯一（子类不覆盖）→ A/B 规则直调。
class Ledger:
    def __init__(self, n: int) -> None:
        self.n = n

    def rank(self) -> int:
        return self.n + 1


class SubLedger(Ledger):
    pass


def rank_of(x: Ledger) -> int:
    return x.rank()


r_total: int = 0
for i in range(4):
    r_total += rank_of(Ledger(i)) + rank_of(SubLedger(i))
print("single", r_total)


# 三种实现：闭包内 score 有 3 个不同入口 → 不生成守卫，保持虚分派。
class Base3:
    def __init__(self, n: int) -> None:
        self.n = n

    def score(self) -> int:
        return self.n


class B3One(Base3):
    def score(self) -> int:
        return self.n + 10


class B3Two(Base3):
    def score(self) -> int:
        return self.n + 20


def score_of(x: Base3) -> int:
    return x.score()


objs3: list[Base3] = [Base3(1), B3One(2), B3Two(3), Base3(4)]
s_total: int = 0
for o in objs3:
    s_total += score_of(o)
print("poly", s_total)


# 同槽 + 继承遮蔽：MA 是 Multi 的布局基类 → val_of_a 闭包内实现唯一（B 规则
# 直调）；MB 不是布局基类、Multi 的槽是 MA 的实现 → val_of_b 闭包内两种实现
# （2 路守卫：MB 的实现 / Multi 上的 MA 实现），两种接收者都必须正确分派。
class MB:
    def val(self) -> int:
        return 4


class MA:
    def __init__(self, n: int) -> None:
        self.n = n

    def val(self) -> int:
        return self.n + 3


class Multi(MA, MB):
    pass


def val_of_a(x: MA) -> int:
    return x.val()


def val_of_b(x: MB) -> int:
    return x.val()


print("shadow", val_of_a(MA(1)), val_of_b(Multi(2)), val_of_a(Multi(3)), val_of_b(MB()))


# --- expect ---
# dispatch 969
# single 20
# poly 40
# shadow 4 5 6 4
