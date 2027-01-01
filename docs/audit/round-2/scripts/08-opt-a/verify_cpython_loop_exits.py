"""CPython semantics for global updates across non-normal loop exits.

This script does not import or run PyAdamas. It records the language behavior
that gpromote must preserve when a scalar global is promoted into a loop slot.
"""

from __future__ import annotations

import json


def run_case(name: str, source: str) -> dict[str, object]:
    namespace: dict[str, object] = {}
    exec(compile(source, f"<{name}>", "exec"), namespace)
    return {"name": name, "result": namespace.get("result"), "g": namespace["g"]}


cases = [
    (
        "early_return",
        """
g = 0
def f(n):
    global g
    i = 0
    while i < n:
        g += 1
        if g == 2:
            return g
        i += 1
    return g
result = f(5)
""",
    ),
    (
        "break",
        """
g = 0
def f(n):
    global g
    i = 0
    while i < n:
        g += 1
        if g == 2:
            break
        i += 1
    return g
result = f(5)
""",
    ),
    (
        "normal_exit",
        """
g = 0
def f(n):
    global g
    i = 0
    while i < n:
        g += 1
        i += 1
    return g
result = f(5)
""",
    ),
    (
        "caught_exception",
        """
g = 0
def f(n):
    global g
    i = 0
    while i < n:
        g += 1
        if i == 1:
            raise ValueError("stop")
        i += 1
    return g
try:
    f(5)
except ValueError:
    result = "raised"
""",
    ),
    (
        "dict_tryget_loop",
        """
d = {0: 10, 1: 20}
def f():
    total = 0
    for i in range(2):
        if i in d:
            x = d[i]
            total += x
    return total
result = f()
g = None
""",
    ),
]

output = [run_case(name, source) for name, source in cases]
print(json.dumps(output, ensure_ascii=False, indent=2))

expected = {
    "early_return": (2, 2),
    "break": (2, 2),
    "normal_exit": (5, 5),
    "caught_exception": ("raised", 2),
    "dict_tryget_loop": (30, None),
}
for row in output:
    assert (row["result"], row["g"]) == expected[row["name"]], row
print("all expected CPython loop-exit semantics matched")
