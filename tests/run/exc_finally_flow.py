# handler and else are in the outer cleanup region; inner catch does not cross that boundary.
def fail() -> None:
    raise TypeError("next")


def from_handler() -> None:
    try:
        raise ValueError("first")
    except ValueError:
        fail()
    finally:
        print("call cleanup")


def from_else() -> None:
    try:
        print("body")
    except ValueError:
        pass
    else:
        print(1 // 0)
    finally:
        print("else cleanup")


def caught_inside() -> None:
    try:
        raise ValueError("first")
    except ValueError:
        try:
            raise TypeError("inside")
        except TypeError:
            print("inner")
    finally:
        print("outer cleanup")


def returning() -> int:
    try:
        raise ValueError("first")
    except ValueError:
        return 42
    finally:
        try:
            raise
        except RuntimeError:
            print("none")
        except ValueError:
            print("first")


def mark(s: str) -> str:
    print(s)
    return s


def order() -> None:
    try:
        raise ValueError("before")
    except ValueError:
        raise RuntimeError(mark("value")) from TypeError(mark("cause"))
    finally:
        print("order cleanup")


try:
    from_handler()
except TypeError:
    print("caught call")
try:
    from_else()
except ZeroDivisionError:
    print("caught else")
caught_inside()
print(returning())
try:
    order()
except RuntimeError:
    print("caught order")

# --- expect ---
# call cleanup
# caught call
# body
# else cleanup
# caught else
# inner
# outer cleanup
# none
# 42
# value
# cause
# order cleanup
# caught order
