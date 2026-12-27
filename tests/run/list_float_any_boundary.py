# list[float] prints as double after crossing an Any boundary: elem_kind=4 regression (OPEN_BUGS A1).
# Covers: list[float] in class fields returned via Any (tolist), direct Any return,
#       Any element access (subscript reads must box), nested list[float], static copy/slice/
#       sort/comprehension, int mixed in degrading kind2, append on an empty table.


class Arr:
    xs: list[float]

    def __init__(self, xs: list[float]) -> None:
        self.xs = xs

    def tolist(self) -> list[float]:
        return self.xs


def make_arr(size: Any = None) -> Any:
    d: list[float] = [0.1, 0.2, 0.3]
    return Arr(d)


def make_list() -> Any:
    d: list[float] = [0.1, 0.2, 0.3]
    return d


# 1) list[float] in class fields still prints as double after the Any method return boundary
a = make_arr(3)
print(a.tolist())

# 2) list[float] returned directly via Any: print/repr/str dynamic paths
x = make_list()
print(x)
print(repr(x))
print(str(x))

# 3) Any element access: bare doubles read by subscript must box when entering the unknown domain
print(x[1])
print(x[-1])
print(x[1] + 1)
print(str(x[1]))
print(repr(x[1]))

# 4) Static list[float] copy/slice/sort/comprehension still carry the float tag
d: list[float] = [0.3, 0.1, 0.2]
print(d)
print(sorted(d))
print(d[1:])
print(list(d))
print(d[::-1])
print([v * 2.0 for v in d])

# 5) Nested list[float]: outer all-heap (kind1), inner all-float (kind4)
nest: list[list[float]] = [[0.1, 0.2], [0.3]]


def make_nest() -> Any:
    return nest


y = make_nest()
print(y)
print(y[0])

# 6) Mixing in int: **kind4 stays kind4 and int values store as double** (current contract).
#
#    It used to be 'Any subscript write degrades kind4 to 2': looked fine when all elements were overwritten,
#    but **partial overwrite** broke -- remaining bare doubles in kind2 were treated as machine words/pointers,
#    measured `[1.5,2.5]` with only index 0 overwritten printed index 1 as 4612811918334230528.
#
#    Now it matches the **static path exactly**: `xs: list[float] = [1.5,2.5]; xs[0] = 9`
#    has static element type float, 9 coerces to 9.0 (measured [9.0, 2.5]),
#    and unknown receivers use the same contract. So this prints `[1.0, 2.0, 3.0]` instead of
# CPython's `[1, 2, 3]` -- the same rule as docs/reference/compatibility.md's 'static slot type decides
#    display type' (`x: float = 1; print(x)` -> `1.0`).


def make_mixed() -> Any:
    d: list[float] = [0.1, 0.2, 0.3]
    return d


z = make_mixed()
z[0] = 1
z[1] = 2
z[2] = 3
print(z)
print(len(z))
print(z[1])

# 7) Empty list[float] through Any: prints [], still a float list after append


def make_empty() -> Any:
    d: list[float] = []
    d.append(1.5)
    d.append(2.5)
    return d


print(make_empty())

# --- expect ---
# [0.1, 0.2, 0.3]
# [0.1, 0.2, 0.3]
# [0.1, 0.2, 0.3]
# [0.1, 0.2, 0.3]
# 0.2
# 0.3
# 1.2
# 0.2
# 0.2
# [0.3, 0.1, 0.2]
# [0.1, 0.2, 0.3]
# [0.1, 0.2]
# [0.3, 0.1, 0.2]
# [0.2, 0.1, 0.3]
# [0.6, 0.2, 0.4]
# [[0.1, 0.2], [0.3]]
# [0.1, 0.2]
# [1.0, 2.0, 3.0]
# 3
# 2.0
# [1.5, 2.5]
