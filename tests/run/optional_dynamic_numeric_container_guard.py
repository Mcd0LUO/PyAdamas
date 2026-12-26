# Optional[int] uses the immortal pa_dyn_none() singleton, so dynamic
# object/unknown containers pass into Optional[int] containers without losing
# the None/0 distinction.  Optional[bool] and Optional[float] still use
# 0/false/0.0 empty sentinels and keep raising TypeError at the boundary.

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


def check_float_dict() -> None:
    raw: dict[str, object] = {"a": None, "b": 0.0}
    typed: dict[str, Optional[float]] = raw


def check_bool_set() -> None:
    raw: set[object] = {None, False, True}
    typed: set[Optional[bool]] = raw


check_int_list()
check_int_dict()
for label, fn in (
    ("list", check_bool_list),
    ("dict", check_float_dict),
    ("set", check_bool_set),
):
    try:
        fn()
    except BaseException as exc:
        print(label, type(exc).__name__, str(exc))

# --- expect ---
# int-list True False True 1
# int-dict True False True
# list TypeError cannot convert a tagged dynamic None in a container element to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep list[object]/list[unknown] or explicitly validate and convert elements
# dict TypeError cannot convert a tagged dynamic None in a container value to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements
# set TypeError cannot convert a tagged dynamic None in a container key to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements
