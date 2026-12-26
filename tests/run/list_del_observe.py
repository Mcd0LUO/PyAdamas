# list.clear() / del list[i] "detach then release" semantics (clear, observe audit).
# __del__ sees post-deletion state; elements appended in callback stay in list, not swallowed by this cleanup.
# Expected output verified with CPython 3.14 (clear __del__ order matches CPython list_clear, reverse order).
class Item:
    def __init__(self, n: int) -> None:
        self.n = n

    def __del__(self) -> None:
        print("del", self.n, len(xs))


xs: list[Item] = [Item(1), Item(2), Item(3)]
del xs[0]
print("after del", len(xs))
xs.clear()
print("after clear", len(xs))


class Appender:
    def __init__(self, n: int) -> None:
        self.n = n

    def __del__(self) -> None:
        print("app del", self.n, len(zs))
        if self.n == 1:
            zs.append(Appender(2))


zs: list[Appender] = [Appender(1)]
zs.clear()
print("app after clear", len(zs))
zs.clear()
print("app final", len(zs))


class Grower:
    def __init__(self, n: int) -> None:
        self.n = n

    def __del__(self) -> None:
        print("grow del", self.n, len(ys))
        if self.n <= 3:
            ys.append(Grower(10 + self.n))


ys: list[Grower] = [Grower(1), Grower(2), Grower(3)]
ys.clear()
print("grow after clear", len(ys))
ys.clear()
print("grow final", len(ys))

# Plain scalar list (no callbacks, no heap elements) takes zero-allocation fast path, behavior unchanged.
ints: list[int] = [1, 2, 3]
ints.clear()
print("ints", len(ints), ints)
floats: list[float] = [1.5, 2.5]
floats.clear()
print("floats", len(floats), floats)

# --- expect ---
# del 1 2
# after del 2
# del 3 0
# del 2 0
# after clear 0
# app del 1 0
# app after clear 1
# app del 2 0
# app final 0
# grow del 3 0
# grow del 2 1
# grow del 1 2
# grow after clear 3
# grow del 11 0
# grow del 12 0
# grow del 13 0
# grow final 0
# ints 0 []
# floats 0 []
