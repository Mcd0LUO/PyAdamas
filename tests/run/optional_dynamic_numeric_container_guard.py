# Dynamic containers can share boxed nullable values, never mismatched words.

from typing import Optional


def check_int_list() -> None:
    raw: list[object] = [None, 0, 1]
    typed: list[Optional[int]] = raw
    print("int-list", typed[0] is None, typed[1] is None, typed[1] == 0, typed[2])


def check_int_dict() -> None:
    raw: dict[str, object] = {"a": None, "b": 0}
    typed: dict[str, Optional[int]] = raw
    print("int-dict", typed["a"] is None, typed["b"] is None, typed["b"] == 0)


def check_bool_list() -> None:
    raw: list[object] = [None, False, True]
    typed: list[Optional[bool]] = raw
    print("bool-list", typed[0] is None, typed[1] is False, typed[2] is True)


def check_float_dict() -> None:
    raw: dict[str, object] = {"a": None, "b": 0.0}
    typed: dict[str, Optional[float]] = raw
    print("float-dict", typed["a"] is None, typed["b"] == 0.0)


def check_bool_set() -> None:
    raw: set[object] = {None, False, True}
    typed: set[Optional[bool]] = raw
    print("bool-set", len(typed))


def write(rows: list[list[Optional[float]]]) -> None:
    rows[0][0] = 3.0


check_int_list()
check_int_dict()
check_bool_list()
check_float_dict()
check_bool_set()
good: list[object] = [None, 0.0]
bad: list[object] = [1.0, "not a float"]
rows: list[object] = [good, bad]
try:
    write(rows)
except TypeError:
    print("unchanged", good[0] is None, bad[1])
write([good])
print("shared", good[0])
flags: list[Optional[bool]] = [False]
mixed: list[object] = [True, 0]
try:
    flags.extend(mixed)
except TypeError:
    print("extend", flags)
try:
    flags[:] = mixed
except TypeError:
    print("slice", flags)
values: dict[str, object] = {"x": 0.0, "bad": 0}
try:
    typed_values: dict[str, Optional[float]] = {**values}
except TypeError:
    print("unpack", values["x"], values["bad"])

# --- expect ---
# int-list True False True 1
# int-dict True False True
# bool-list True True True
# float-dict True True
# bool-set 3
# unchanged True not a float
# shared 3.0
# extend [False]
# slice [False]
# unpack 0.0 0
