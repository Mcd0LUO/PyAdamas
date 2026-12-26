# Assignment-aware None narrowing (PYADAMAS_NARROW_FLOW, on by default).
#
# Scenario (selfhost P0, the 13 "may be None" hits in tools/audit_dict_writes.py have this shape):
#   v = d.get(k)              # inferred as T | None
#   if v is None:
#       v = <concrete value>  # inside branch v is None -> assignment changes slot type to concrete type
#   use(v)                    # after branch merge it is T, no longer T | None
# Plus `if v is not None:` / `assert v is not None` / `x = f() or default`.
# Output matches CPython 3.14 byte-for-byte; -O0/-O2 agree (opt_levels covers -O0..-O3).

class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def get(self) -> int:
        return self.v


def list_none_branch(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if v is None:
        v = [0]
    return len(v) + v[0]


def list_empty_assign(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if v is None:
        v = []
    v.append(7)
    return len(v) * 10 + v[0]


def str_none_branch(d: dict[str, str], k: str) -> str:
    s = d.get(k)
    if s is None:
        s = "abc"
    return s + "!"


def int_none_branch(d: dict[str, int], k: str) -> int:
    v = d.get(k)
    if v is None:
        v = 0
    return v + 1


def tuple_none_branch(d: dict[str, tuple[int, int]], k: str) -> int:
    t = d.get(k)
    if t is None:
        t = (0, 0)
    return t[0] * 10 + t[1]


def class_none_branch(d: dict[str, Box], k: str) -> int:
    b = d.get(k)
    if b is None:
        b = Box(5)
    return b.get()


def or_list(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k) or [9]
    return len(v) * 100 + v[0]


def or_int(d: dict[str, int], k: str) -> int:
    v = d.get(k) or 0
    return v * 2


def or_str(d: dict[str, str], k: str) -> str:
    s = d.get(k) or "z"
    return s + "?"


def or_chain(d1: dict[str, list[int]], d2: dict[str, list[int]]) -> int:
    v = d1.get("a") or d2.get("b") or [3]
    return len(v) + v[0] * 10


def or_class(d: dict[str, Box], k: str) -> int:
    b = d.get(k) or Box(7)
    return b.get()


def assert_not_none(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    assert v is not None
    return len(v)


def early_return(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if v is None:
        return -1
    return len(v)


def else_branch(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if v is not None:
        return -len(v)
    else:
        v = [1, 2, 3]
    return len(v)


def walrus_none(d: dict[str, list[int]], k: str) -> int:
    if (v := d.get(k)) is None:
        v = [4]
    return len(v) + v[0]


def annotated_optional(d: dict[str, list[int]], k: str) -> int:
    v: list[int] | None = d.get(k)
    if v is None:
        v = [1]
    return len(v) + v[0]


def two_step(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if v is None:
        v = [0]
    if len(v) > 2:
        v = [1]
    return len(v) * 10 + v[0]


def get_default(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k, [])
    return len(v)


def reassign_after(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if v is None:
        v = [0]
    v = [5, 6]
    return len(v) + v[1]


print(list_none_branch({"a": [1, 2]}, "a"), list_none_branch({}, "a"))
print(list_empty_assign({"a": [1, 2]}, "a"), list_empty_assign({}, "a"))
print(str_none_branch({"a": "x"}, "a"), str_none_branch({}, "a"))
print(int_none_branch({"a": 41}, "a"), int_none_branch({}, "a"))
print(tuple_none_branch({"a": (1, 2)}, "a"), tuple_none_branch({}, "a"))
print(class_none_branch({"a": Box(3)}, "a"), class_none_branch({}, "a"))
print(or_list({"a": [1, 2]}, "a"), or_list({}, "a"))
print(or_int({"a": 21}, "a"), or_int({}, "a"))
print(or_str({"a": "y"}, "a"), or_str({}, "a"))
print(or_chain({"a": [1, 2]}, {"b": [9]}), or_chain({}, {"b": [3]}), or_chain({}, {}))
print(or_class({"a": Box(8)}, "a"), or_class({}, "a"))
print(assert_not_none({"a": [1, 2, 3]}, "a"))
print(early_return({"a": [1, 2]}, "a"), early_return({}, "a"))
print(else_branch({"a": [1, 2]}, "a"), else_branch({}, "a"))
print(walrus_none({"a": [2, 3]}, "a"), walrus_none({}, "a"))
print(annotated_optional({"a": [2, 3]}, "a"), annotated_optional({}, "a"))
print(two_step({"a": [1, 2]}, "a"), two_step({"a": [1, 2, 3]}, "a"), two_step({}, "a"))
print(get_default({"a": [1, 2]}, "a"), get_default({}, "a"))
print(reassign_after({"a": [1, 2]}, "a"), reassign_after({}, "a"))
# --- expect ---
# 3 1
# 31 17
# x! abc!
# 42 1
# 12 0
# 3 5
# 201 109
# 42 0
# y? z?
# 12 31 31
# 8 7
# 3
# 2 -1
# -2 3
# 4 5
# 4 2
# 21 11 10
# 2 0
# 8 8
