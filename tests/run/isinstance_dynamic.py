# isinstance on dynamic values (0.528): when the static type is unknown/union it must check runtime type tags.
# Before the fix (type tags off by default) isinstance(x, int) was always False for dynamic values -- silent wrong value:
#   h(1) -> 0 (should be 1), g([1, "a", 2.0, 3]) -> 0 (should be 2).
# Tags are now enabled on demand (when isinstance appears in the source); the 12 benchmarks contain no isinstance and are unaffected.


def h(o: object) -> int:
    return 1 if isinstance(o, int) else 0


def g(xs: list) -> int:
    n = 0
    for x in xs:
        if isinstance(x, int):
            n = n + 1
    return n


def kind(o: object) -> str:
    if isinstance(o, str):
        return "str"
    if isinstance(o, int):
        return "int"
    if isinstance(o, float):
        return "float"
    if isinstance(o, list):
        return "list"
    return "other"


print(h(1), h("x"), h(None), h(0))
print(g([1, "a", 2.0, 3]))
print(kind(1), kind("s"), kind(1.5), kind(True), kind([1]), kind(None))

# --- expect ---
# 1 0 0 1
# 2
# int str float int list other
