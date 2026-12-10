# in_unknown_dynamic.py —— unknown 值上的 `in`（R20）。
# 容器静态类型推不出来（json.loads 的结果、Any 形参）时，降级层按运行期
# 实际种类分派（pa_any_contains）：str/dict/set/list/tuple/range 都支持，
# 非容器按 CPython 抛 TypeError。与 CPython 3.14 逐字节一致。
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
