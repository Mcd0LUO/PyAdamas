# Neither an assertion nor a narrowed closure read may change physical storage.
def implicit(x: bool) -> float | None:
    if x:
        return 0.0


def outer(x: float | None) -> float:
    def inner() -> float:
        if x is None:
            return -1.0
        return x + 1.0
    return inner()


def match_opt(x: bool | None) -> int:
    match x:
        case None:
            return 1
        case False:
            return 2
        case _:
            return 3


print(implicit(False), implicit(False) is None, implicit(True))
print(outer(1.25), outer(None))
print(match_opt(None), match_opt(False), match_opt(True))


def bare() -> bool | None:
    return


print(bare() is None)
x: float | None = 0.0
assert x is not None
print(x, x + 1.0)
x = None
print(x, x is None)


def mutate(values: list[float | None]) -> None:
    values.insert(0, 0.0)
    values.append(None)
    values.extend([1.5, -0.0])
    values[1:3] = [4.25, 2.5]
    print(values.pop(), values)


mutate([1.0, 2.0])

# --- expect ---
# None True 0.0
# 2.25 -1.0
# 1 2 3
# True
# 0.0 1.0
# None True
# -0.0 [0.0, 4.25, 2.5, None, 1.5]
