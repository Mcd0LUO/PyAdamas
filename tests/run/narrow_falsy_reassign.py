# Assignment inside a falsy guard narrows the type (PYADAMAS_NARROW_FALSY, on by default).
#
# In the true branch of `if not v:`, Optional[T] v may be None or an empty container:
# the static type conservatively stays T|None (empty-container uses are unaffected and not misjudged as None), but once assigned in the branch
# the slot has the exact assigned type; the exit merge then yields a definite type:
#   v = d.get(k)           # list[int] | None
#   if not v: v = [0]      # assignment in branch -> v becomes list[int]
#   len(v)                 # passes (old behavior reported may be None / no len, see
#                          # the other half of the boundary in tests/unsupported/narrow_falsy_use.py)
# Same family: `if v: ... else:`, elif chains, walrus, nested branches, class instances.
# Output matches CPython 3.14.4 byte for byte; only static types change, slot representation is unchanged.


class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def get(self) -> int:
        return self.v


def list_falsy(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if not v:
        v = [0]
    return len(v) + v[0]


def list_falsy_empty(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if not v:
        v = []
    v.append(3)
    return len(v) * 10 + v[0]


def str_falsy(d: dict[str, str], k: str) -> str:
    s = d.get(k)
    if not s:
        s = "abc"
    return s + "!"


def int_falsy(d: dict[str, int], k: str) -> int:
    v = d.get(k)
    if not v:
        v = 0
    return v + 1


def tuple_falsy(d: dict[str, tuple[int, int]], k: str) -> int:
    t = d.get(k)
    if not t:
        t = (0, 0)
    return t[0] * 10 + t[1]


def class_falsy(d: dict[str, Box], k: str) -> int:
    b = d.get(k)
    if not b:
        b = Box(5)
    return b.get()


def else_falsy(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if v:
        return -len(v)
    else:
        v = [1]
    return len(v) * 10 + v[0]


def elif_falsy(d: dict[str, list[int]], k1: str, k2: str) -> int:
    v = d.get(k1)
    if v is None:
        v = d.get(k2)
    if not v:
        v = []
    v.append(7)
    return len(v) * 100 + v[0]


def walrus_falsy(d: dict[str, list[int]], k: str) -> int:
    if not (v := d.get(k)):
        v = [4]
    return len(v) + v[0]


def nested_branch(d: dict[str, list[int]], k: str, flag: bool) -> int:
    v = d.get(k)
    if not v:
        if flag:
            v = [0]
        else:
            v = [1]
    return len(v) + v[0]


def bool_arg(flag: bool) -> int:
    v = None
    if not v:
        v = [2]
    return len(v) + v[0]


print(list_falsy({"a": [1, 2]}, "a"), list_falsy({}, "a"))
print(list_falsy_empty({"a": [7]}, "a"), list_falsy_empty({}, "a"))
print(str_falsy({"a": "x"}, "a"), str_falsy({}, "a"))
print(int_falsy({"a": 41}, "a"), int_falsy({}, "a"))
print(tuple_falsy({"a": (1, 2)}, "a"), tuple_falsy({}, "a"))
print(class_falsy({"a": Box(3)}, "a"), class_falsy({}, "a"))
print(else_falsy({"a": [1, 2]}, "a"), else_falsy({}, "a"))
print(elif_falsy({"a": [5, 6]}, "a", "b"), elif_falsy({"b": [8]}, "a", "b"),
      elif_falsy({}, "a", "b"))
print(walrus_falsy({"a": [2, 3]}, "a"), walrus_falsy({}, "a"))
print(nested_branch({"a": [1, 2]}, "a", True), nested_branch({}, "a", True),
      nested_branch({}, "a", False))
print(bool_arg(True))


def mk_list(n: int) -> list[int] | None:
    if n < 0:
        return None
    return []


def mk_str(n: int) -> str | None:
    if n < 0:
        return None
    return ""


def opt_truth_list(n: int) -> int:
    v = mk_list(n)
    if v:
        return 1
    return 0


def opt_truth_str(n: int) -> int:
    s = mk_str(n)
    if not s:
        return 1
    return 0


print(opt_truth_list(-1), opt_truth_list(0), opt_truth_list(3))
print(opt_truth_str(-1), opt_truth_str(0), opt_truth_str(3))
print(list_falsy({"a": []}, "a"), else_falsy({"a": []}, "a"))

# --- expect ---
# 3 1
# 27 13
# x! abc!
# 42 1
# 12 0
# 3 5
# -2 11
# 305 208 107
# 4 5
# 3 1 2
# 3
# 0 0 0
# 1 1 1
# 1 11
