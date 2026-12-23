# PyAdamas-only representation boundary regression.
# CPython does not enforce annotations and preserves None/0 as distinct tagged
# objects.  A dynamic object/unknown container that actually carries a tagged
# None cannot be pointer-passed into a numeric Optional container because the
# static numeric slot uses 0/false/0.0 as its empty sentinel.  The runtime guard
# raises TypeError before an element is read as an integer, float, bool, or
# heap-address-like scalar.  Inferred homogeneous literals without a dynamic
# None tag keep the existing zero-sentinel fast path.

from typing import Optional


def check_list() -> None:
    raw: list[object] = [None, 0, 1]
    typed: list[Optional[int]] = raw


def check_dict_value() -> None:
    raw: dict[str, object] = {"a": None, "b": 0}
    typed: dict[str, Optional[int]] = raw


def check_set() -> None:
    raw: set[object] = {None, 0, 1}
    typed: set[Optional[int]] = raw


for label, fn in (
    ("list", check_list),
    ("dict", check_dict_value),
    ("set", check_set),
):
    try:
        fn()
    except BaseException as exc:
        print(label, type(exc).__name__, str(exc))

# --- expect ---
# list TypeError cannot convert a tagged dynamic None in a container element to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep list[object]/list[unknown] or explicitly validate and convert elements
# dict TypeError cannot convert a tagged dynamic None in a container value to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements
# set TypeError cannot convert a tagged dynamic None in a container key to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements
