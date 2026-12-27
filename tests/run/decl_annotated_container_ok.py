# Explicitly annotated containers: legal literals, append, subscript writes, Optional elements and None clearing.

def total(xs: list[int]) -> int:
    s: int = 0
    for v in xs:
        s = s + v
    return s

class Box:
    items: list[int]
    label: str
    maybe: str | None

    def __init__(self) -> None:
        self.items = [1, 2]
        self.label = "box"
        self.maybe = None

    def sum_items(self) -> int:
        return total(self.items)

def main() -> None:
    xs: list[int] = [1, 2, 3]
    xs.append(4)
    xs[0] = 10
    print("list", xs, total(xs))
    ys: list[float] = [1, 2]
    ys.append(3)
    ys[0] = 5
    print("float_list", ys[0] == 5.0, len(ys) == 3)
    zs: list[int | None] = [1, None, 3]
    print("opt_list", len(zs) == 3)
    ss: list[str] = []
    ss.append("a")
    ss.append("b")
    ss[0] = "c"
    print("str_list", ss)
    d: dict[str, int] = {"a": 1}
    d["b"] = 2
    d = None
    print("dict_cleared")
    li: list[int] = [5]
    li = None
    print("list_cleared")
    b = Box()
    b.items.append(3)
    b.items[0] = 7
    b.label = "new"
    b.maybe = "ok"
    print("box", b.sum_items(), b.label, b.maybe == "ok")
    b.maybe = None
    print("box_none", b.maybe is None)
    opt: list[int] | None = [4, 5]
    if opt is not None:
        opt.append(6)
        print("opt_list_sum", total(opt))

main()

# --- expect ---
# list [10, 2, 3, 4] 19
# float_list True True
# opt_list True
# str_list ['c', 'b']
# dict_cleared
# list_cleared
# box 12 new True
# box_none True
# opt_list_sum 15
