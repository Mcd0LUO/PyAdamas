# zip(strict=True): raises ValueError on length mismatch, and the strict expression is evaluated after all positional args.
print(list(zip([1, 2], "ab", strict=True)))
print(list(zip([1, 2], [3, 4], strict=False)))
try:
    print(list(zip([1, 2], [3], strict=True)))
except ValueError as e:
    print(str(e))
try:
    print(list(zip([1], [2, 3], [4, 5, 6], strict=True)))
except ValueError as e:
    print(str(e))
try:
    print(list(zip([1], [2, 3], strict=True)))
except ValueError as e:
    print(str(e))

def strict_zip(first: list[int], second: list[int], on: bool) -> None:
    try:
        print(list(zip(first, second, strict=on)))
    except ValueError as e:
        print(str(e))

strict_zip([1, 2], [3, 4], True)
strict_zip([1], [3, 4], True)
events: list[str] = []

def note(tag: str, value: bool) -> bool:
    events.append(tag)
    return value

def values() -> list[int]:
    events.append("args")
    return [1]

print(list(zip(values(), values(), strict=note("strict", True))))
print(events)

# --- expect ---
# [(1, 'a'), (2, 'b')]
# [(1, 3), (2, 4)]
# zip() argument 2 is shorter than argument 1
# zip() argument 2 is longer than argument 1
# zip() argument 2 is longer than argument 1
# [(1, 3), (2, 4)]
# zip() argument 2 is longer than argument 1
# [(1, 1)]
# ['args', 'args', 'strict']
