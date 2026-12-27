# in_unknown_dynamic.py -- `in` on unknown values.
# When the container's static type cannot be derived (json.loads result, Any parameter), lowering dispatches by actual
# runtime kind (pa_any_contains): str/dict/set/list/tuple/range all supported,
# non-containers raise TypeError per CPython. Byte-identical with CPython 3.14.
import json
from typing import Any


def contains(v: Any) -> bool:
    return 3 in v


def main() -> int:
    s = json.loads('"abc/src/def"')
    print("/src/" in s)
    print("/nope/" in s)
    xs = json.loads('["a", "b"]')
    print("a" in xs)
    print("c" in xs)
    m = json.loads('{"k": 1}')
    print("k" in m)
    print("z" in m)
    print(contains(range(0, 6, 2)))
    print(contains(range(1, 6, 2)))
    print(contains([1, 2, 3]))
    print(contains([4, 5]))
    print(contains({"k": 1}))
    print(contains((2, 3)))
    return 0


main()
# --- expect ---
# True
# False
# True
# False
# True
# False
# False
# True
# True
# False
# False
# True
