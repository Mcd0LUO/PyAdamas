# raise ... from / from None: cause chain (stage0 RaiseValueFrom).
def inner(n: int) -> int:
    if n == 0:
        raise ValueError("inner")
    return n


def wrap(n: int) -> int:
    try:
        return inner(n)
    except ValueError as e:
        raise RuntimeError("wrap") from e


def chain() -> int:
    count = 0
    try:
        wrap(0)
    except RuntimeError as e:
        count += 1
        if e.__cause__ is not None:
            count += 10
        print("wrapped", str(e), len(e.args))
    try:
        raise KeyError("k") from None
    except KeyError as e2:
        if e2.__cause__ is None:
            count += 100
    return count


print(chain(), wrap(3))