# class instance ==/!= dunder dispatch (stage0 lower_dunder_eq)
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
# class instance vs int comparison (class without __eq__ -> generic Cmp machine-word compare): CPython
# identity compare gives False, pyadamas Cmp fallback is also False, run-ok agrees.
# Note: a class with __eq__ compared to int really calls __eq__ in CPython (AttributeError);
# pyadamas falls back to generic Cmp at lowering's assignability check, so not a canonical case.
print(q1 == 1)
print(p1.v + q1.v)
