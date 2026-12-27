# pyadamas: devirt-guard
# Two-way guarded direct call for multi-implementation VCall (PYADAMAS_DEVIRT_GUARD, off by default) semantics pinning.
#
# Shape taken from obj_dispatch: a base reference calls the same slot in a hot loop, and the closure has exactly two implementations
# (the base implementation + one subclass implementation, another subclass inherits it) -> the opt pass tags two implementation indices on the
# VCall and the backend emits 'compare the implementation pointer in the vtable slot -> direct call on hit / fall back to
# the original vcall on miss'. This case pins:
#   1) Two-implementation slot (weight: takes arguments, does not go through INLINE_OPT's integer leaf inlining): both
#      receivers hit the guard; the direct-call entry must match the overridden slow path;
#   2) Zero-argument integer leaf slot (area): leaf inlining still wins (overlaps with the INLINE_OPT
#      path), output must match CPython;
#   3) Single-implementation slot (rank): enabling the switch runs the A/B rules too -> still a direct call;
#   4) Three implementations in the closure (score): hot polymorphic sites get no guard and must dispatch virtually each time;
#   5) Same-slot non-layout base implementation + inheritance shadowing (val): the B rule direct-calls one call site, the 2-way
#      guard covers the other (both candidates are legal implementation entries).
#
# Note: this case **must not** import (including from typing import Any) -- the 2-way guard and A/B rules
# share the premise 'entry module + no imports => class set and vtable are closed'. Receivers outside the closure
# (non-subclass instances injected via Any) cannot be constructed in a single module; the fallback path is guaranteed by
# 4)'s 'no guard generated' and the linear guard chain; so the Any-injected shape is not pinned here.
# Output matches CPython byte-for-byte.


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


# Single-implementation slot: rank is globally unique (subclasses do not override) -> A/B rule direct call.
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


# Three implementations: score in the closure has 3 distinct entries -> no guard, stays virtual.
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


# Same slot + inheritance shadowing: MA is Multi's layout base -> val_of_a has a unique implementation in the closure (B rule
# direct call); MB is not a layout base and Multi's slot holds MA's implementation -> val_of_b has two implementations in the closure
# (2-way guard: MB's implementation / MA's implementation on Multi); both receivers must dispatch correctly.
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
