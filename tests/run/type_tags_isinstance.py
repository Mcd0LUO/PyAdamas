# Runtime type tags: isinstance full-type recognition for unknown values
# pyadamas: type-tags
#
# Gated by PYADAMAS_TYPE_TAGS=1 (test runner toggles from first-line directive, see
# tests/run_tests.sh). With static type known None/bool/int/float/str/bytes/list/
# dict/tuple/set are distinct types; previously bool/None collided with int, tuple had no tag.
# expect generated line by line from CPython 3.14.
def row(x: object) -> None:
    print(isinstance(x, int), isinstance(x, bool), isinstance(x, float),
          isinstance(x, str), isinstance(x, bytes), isinstance(x, list),
          isinstance(x, dict), isinstance(x, tuple), isinstance(x, set),
          isinstance(x, object), repr(x))
row(1)
row(True)
row(False)
row(None)
row(2.5)
row("s")
row(b"xy")
row((1, 2))
row([1, 2])
row({"a": 1})
row({1, 2})
# bool is a subclass of int: isinstance(True, int) is True (CPython behavior)
print(isinstance(True, int), isinstance(1, bool), isinstance(False, int))
# --- expect ---
# True False False False False False False False False True 1
# True True False False False False False False False True True
# True True False False False False False False False True False
# False False False False False False False False False True None
# False False True False False False False False False True 2.5
# False False False True False False False False False True 's'
# False False False False True False False False False True b'xy'
# False False False False False False False True False True (1, 2)
# False False False False False True False False False True [1, 2]
# False False False False False False True False False True {'a': 1}
# False False False False False False False False True True {1, 2}
# True False True
