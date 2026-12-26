# Legal assignments to explicit annotations: numeric widening, Optional, return, params, fields, unannotated rebinding.

g_count: int = 10
g_text: str = "top"
g_ratio: float = 1
top_dyn = "first"
top_dyn = 2.5

def widen(x: float, n: int) -> float:
    return x + n

def label(s: str, n: int) -> str:
    return s + str(n)

def pick(v: int | None) -> int:
    if v is None:
        return -1
    return v

class Counter:
    value: int = 0
    name: str

    def __init__(self, start: int, name: str) -> None:
        self.value = start
        self.name = name
        self.extra: int = 1

    def add(self, delta: int) -> int:
        self.value = self.value + delta
        return self.value

    def describe(self) -> str:
        return label(self.name, self.value)

def main() -> None:
    print("globals", g_count + 1, g_text == "top", g_ratio == 1.0)
    a: int = 3
    b: str = "n=" + str(a)
    c: float = 2
    c = 4
    print("locals", b, c == 4.0)
    print("widen", widen(2, 3) == 5.0, widen(1.5, 2) == 3.5)
    print("label", label("k", 7), label("v", 8))
    print("pick", pick(None), pick(9))
    t: int | None = None
    t = 12
    if t is not None:
        u: int = t
        print("narrow", u + 1)
    z: str | None = "hi"
    if z is not None:
        z = "there"
        print("optstr", z)
    print("int_cast", int(3.7), int(-2.7))
    print("unann_rebind", top_dyn == 2.5)
    cnt = Counter(5, "c")
    print("field", cnt.add(3), cnt.describe(), cnt.extra)
    cnt.value = 20
    cnt.extra = 4
    print("field_set", cnt.value == 20, cnt.extra == 4)

main()

# --- expect ---
# globals 11 True True
# locals n=3 True
# widen True True
# label k7 v8
# pick -1 9
# narrow 13
# optstr there
# int_cast 3 -2
# unann_rebind True
# field 8 c8 1
# field_set True True
