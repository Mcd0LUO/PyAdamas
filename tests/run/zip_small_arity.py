# zip() and zip(x) (0/1 args) and strict expression evaluation order.
print(list(zip()))
print(list(zip([1, 2])))
print(list(zip("ab")))
print(list(zip([1, 2], strict=True)))
events: list[str] = []

def note(tag: str, value: bool) -> bool:
    events.append(tag)
    return value

def values() -> list[int]:
    events.append("args")
    return [1]

print(list(zip(values(), strict=note("strict", True))))
print(events)
print(list(zip(strict=note("zero", True))))
print(events)
print(list(zip([1], strict=False)))
for (n,) in zip([3, 4]):
    print(n)

# --- expect ---
# []
# [(1,), (2,)]
# [('a',), ('b',)]
# [(1,), (2,)]
# [(1,)]
# ['args', 'strict']
# []
# ['args', 'strict', 'zero']
# [(1,)]
# 3
# 4
