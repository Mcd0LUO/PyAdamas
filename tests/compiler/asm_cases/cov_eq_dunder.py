# R60 cov-eq：类实例 ==/!= 的 dunder 分派（stage0 lower_dunder_eq）
class P:
    def __init__(self, v: int) -> None:
        self.v = v

    def __eq__(self, other: "P") -> bool:
        return self.v == other.v

    def __ne__(self, other: "P") -> bool:
        return self.v != other.v

    def __lt__(self, other: "P") -> bool:
        return self.v < other.v


class Q:
    def __init__(self, v: int) -> None:
        self.v = v


p1 = P(1)
p2 = P(1)
p3 = P(2)
print(p1 == p2, p1 == p3, p1 != p2)
print(p1 < p3, p3 < p1)
q1 = Q(1)
q2 = Q(1)
print(q1 == q2, q1 != q2)
# 类实例与 int 的比较（无 __eq__ 的类 → 通用 Cmp 机器字比）：CPython 走默认
# 同一性比较给 False，pyadamas 的 Cmp 回退同样是 False，run-ok 口径一致。
# 注：有 __eq__ 的类与 int 比较时 CPython 会真的调用 __eq__（AttributeError），
# pyadamas 在 lower 的可赋值检查处回退通用 Cmp，故该形态不作为 canonical 用例。
print(q1 == 1)
print(p1.v + q1.v)
