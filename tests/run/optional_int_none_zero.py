# int | None uses the immortal pa_dyn_none() singleton box to distinguish None from integer 0 (compiler-issues #20).
def f(x: int | None = -1) -> str:
    if x is None:
        return "none"
    return "val:" + str(x)


def g(x: int | None = None) -> str:
    return str(x) + ":" + ("T" if x else "F") + ":" + ("E" if x == None else "N")


def h(flag: int) -> int | None:
    if flag == 0:
        return None
    return 0


def m(x: int | None) -> str:
    match x:
        case None:
            return "none"
        case 0:
            return "zero"
        case _:
            return "other"


def check_cmp(x: int | None) -> None:
    print(x is None, None is x, x is not None, None is not x, x == None, None == x, x != None, None != x, x == 0, x != 0)


print(f(0), f(None), f(2), f())
print(g(), g(0), g(None), g(5))
hv0 = h(0)
hv1 = h(1)
print(hv0, hv0 is None, hv1, hv1 is None, hv1 == 0)
print(m(None), m(0), m(3))
check_cmp(None)
check_cmp(0)
check_cmp(2)
xs: list[int | None] = []
xs.append(None)
xs.append(0)
xs.append(2)
print(xs)
ox: object = xs
print(ox)
d: dict[str, int | None] = {}
d["n"] = None
d["z"] = 0
print(d)
raw: list[object] = [None, 0, 1]
typed: list[int | None] = raw
print(typed)

# --- expect ---
# val:0 none val:2 val:-1
# None:F:E 0:F:N None:F:E 5:T:N
# None True 0 False True
# none zero other
# True True False False True True False False False True
# False False True True False False True True True False
# False False True True False False True True False True
# [None, 0, 2]
# [None, 0, 2]
# {'n': None, 'z': 0}
# [None, 0, 1]
