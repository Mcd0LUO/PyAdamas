# Original value and explicit cause both propagate by identity; omitting from, replacing, and clearing are three distinct operations.
def propagate() -> None:
    original = ValueError("left", "right")
    root = TypeError("root")
    other = RuntimeError()
    try:
        try:
            raise original from root
        except ValueError as first:
            print(first is original, first.__cause__ is root, len(first.args))
            try:
                raise
            except ValueError as inner:
                print(inner is first, inner.__cause__ is root)
            raise first
    except ValueError as again:
        print(again is original, again.__cause__ is root, again.args[1])
    try:
        raise original from other
    except ValueError as replaced:
        print(replaced is original, original.__cause__ is other)
        try:
            raise replaced from None
        except ValueError as cleared:
            print(cleared is original, original.__cause__ is None)
    try:
        raise original from original
    except ValueError as cycle:
        print(cycle.__cause__ is cycle)
    try:
        raise original from None
    except ValueError:
        print(original.__cause__ is None)


def throw_empty() -> None:
    raise ValueError()


class Problem(Exception):
    pass


def arguments() -> None:
    try:
        throw_empty()
    except ValueError as zero:
        print(len(zero.args))
    try:
        raise ValueError
    except ValueError as cls:
        print(len(cls.args))
    empty = ValueError("")
    try:
        raise empty
    except ValueError as one:
        print(one is empty, len(one.args), one.args[0] == "")
    custom = Problem("custom")
    try:
        raise custom
    except Problem as caught:
        print(caught is custom, caught.args[0])
    try:
        raise Problem from None
    except Problem as bare:
        print(len(bare.args), bare.__cause__ is None)


propagate()
arguments()

# --- expect ---
# True True 2
# True True
# True True right
# True True
# True True
# True
# True
# 0
# 0
# True 1 True
# True custom
# 0 True
