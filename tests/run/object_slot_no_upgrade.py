# object slots forbid unknown->typed upgrade
#
# Pre-existing RC/type bug: store_slot upgraded an unknown slot to that type on first typed store
# (int specialization). Explicitly object-annotated slots were upgraded too: s: object = 0
# became an int slot, then s = s + x (unknown) stored raw as a non-heap slot -- no retain, old value not released,
# load.slot read back as int: the float box was freed early by cleanup into a dangling pointer, pointer treated as int
# printed (in-function accumulator return shape). Fix:
#   1) slots with explicit object/Any annotations must not upgrade -- determined exactly from the annotated AST (local
#      AnnAssign object/Any + param Param.ann_unknown, including generator params);
#      do not use sym.annotated+unknown (typecheck gives that combo for loop-local j: int too;
#      mislabeling would change asm of 26 benchmarks such as d4_primes);
#   2) fallback: when unknown/heap values flow into an upgraded non-heap slot, revert to unknown (de-upgrade),
#      using retain/release rules (RC safety net for unannotated inferred slots);
#   3) related: the reference a generator yield keeps for the consumer -- unknown elements previously had nobody
#      to release them (next/__next__/send/throw/for-gen/list(gen)/genfor only registered heap elements on the temp
#      stack) -- add push_temp_unknown / RcDecUnknown. The baseline masked this as a UAF chain via "slot upgrade
#      raw store -> box freed early -> pool reuse"; after the slot fix it showed as a clean leak,
#      fixed here too (gen section + ASan detect_leaks=1 pin it).
# Covers: in-function for/while accumulator return (direct / via slot / arithmetic again), object param
# reassignment, int->str->list overwrite, generator object accumulator yield, class field object accumulator,
# closure object slot, unannotated mixed slot. All compared with CPython first then pinned in expect; O0/O2 agree.
def suml(xs: list[object]) -> object:
    s: object = 0
    for x in xs:
        s = s + x
    return s
xs: list[object] = [1.5, 2, 3.5]
print(suml(xs))
v: object = suml(xs)
print(v)
print(suml(xs) + 1)
def f(x: object) -> object:
    x = 0
    x = x + 2.5
    return x
print(f(9))
def g(n: int) -> object:
    s: object = 0
    i: int = 0
    while i < n:
        s = s + i
        i = i + 1
    return s
print(g(5))
print(g(0))
def h() -> object:
    s: object = 1
    s = "a"
    s = s + "b"
    return s
print(h())
def lst() -> object:
    s: object = 0
    s = [1, 2]
    return s
tl: object = lst()
print(tl)
def mixed() -> object:
    s: object = 0
    s = 1.5
    s = s + 1
    s = "z"
    return s
print(mixed())
def gen(n: int):
    s: object = 0
    i: int = 0
    while i < n:
        s = s + 0.5
        yield s
        i = i + 1
for gv in gen(3):
    print(gv)
class Acc:
    def __init__(self):
        self.total: object = 0
    def add(self, x: object) -> object:
        self.total = self.total + x
        return self.total
a: Acc = Acc()
print(a.add(1))
print(a.add(2.5))
a2: Acc = Acc()
print(a2.add(10))
print(a2.add(0.5))
def outer(n: int) -> object:
    s: object = 0
    def inner() -> object:
        return s + 1
    i: int = 0
    while i < n:
        s = s + 0.25
        i = i + 1
    return inner()
print(outer(4))
def unann():
    # Unannotated variables must not switch representation int->float; annotate explicitly here.
    s: float = 0
    s = s + 0.5
    return s
print(unann())
# --- expect ---
# 7.0
# 7.0
# 8.0
# 2.5
# 10
# 0
# ab
# [1, 2]
# z
# 0.5
# 1.0
# 1.5
# 1
# 3.5
# 10
# 10.5
# 2.0
# 0.5
