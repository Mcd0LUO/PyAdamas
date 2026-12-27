# **Static** cases for `T | None` narrowing (0.498, check-only, not run):
# multi-member union int | str | None removes only None, leaving int | str; after an isinstance branch
# check against the narrowed union.
#
# Note: deliberately not run at runtime -- union + runtime isinstance has an existing bug on master
# (`isinstance(unknown_int, int)` is False and takes the wrong branch), out of scope and recorded separately.
# scope, recorded separately.

def multi(x: int | str | None) -> int:
    if x is None:
        return 0
    if isinstance(x, int):
        return x + 1
    return len(x)

def guard(b: bytes | None) -> int:
    if b is None:
        return -1
    return len(b)


# (PYADAMAS_NARROW_FALSY): in a falsy guard (`if not v:` / the else of `if v:`) assignment fixes the type.
# Inside the branch the type conservatively stays T|None (empty container uses unaffected); after assignment
# the slot switches to the assigned type and the exit merge yields a concrete type.
def falsy_assign(xs: list[int] | None) -> int:
    if not xs:
        xs = []
    xs.append(1)
    return len(xs)


def else_assign(xs: list[int] | None) -> int:
    if xs:
        return len(xs)
    else:
        xs = [0]
    return len(xs) + xs[0]


def falsy_str(s: str | None) -> str:
    if not s:
        s = ""
    return s + "!"
