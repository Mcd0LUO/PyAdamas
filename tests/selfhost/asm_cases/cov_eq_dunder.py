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
print(p1 == 1)
q1 = Q(1)
q2 = Q(1)
print(q1 == q2, q1 != q2)
print(p1.v + q1.v)
