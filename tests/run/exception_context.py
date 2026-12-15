# Implicit links and explicit causes have separate lifetimes and identities.

try:
    try:
        raise ValueError("old")
    except ValueError as e:
        first = e
        raise RuntimeError("new")
except RuntimeError as e:
    print(e.__context__ is first, e.__cause__ is None, e.__suppress_context__)


try:
    try:
        raise ValueError("old")
    except ValueError as e:
        first = e
        raise RuntimeError("new") from None
except RuntimeError as e:
    print(e.__context__ is first, e.__cause__ is None, e.__suppress_context__)


origin = ValueError("old")
explicit = TypeError("cause")
try:
    try:
        raise origin
    except ValueError:
        raise RuntimeError("new") from explicit
except RuntimeError as caught:
    print(caught.__context__ is origin, caught.__cause__ is explicit, caught.__suppress_context__)


a = ValueError("a")
b = RuntimeError("b")
try:
    try:
        try:
            raise a
        except ValueError:
            raise b
    except RuntimeError:
        raise a
except ValueError as got:
    print(got is a, a.__context__ is b, b.__context__ is None)


prior = ValueError("old")
try:
    raise RuntimeError("x") from prior.__cause__
except RuntimeError as sub:
    print(sub.__cause__ is None, sub.__suppress_context__)


a = TypeError("root")
b = RuntimeError("later")
try:
    raise b from a
except RuntimeError:
    pass
try:
    raise KeyError("new") from b.__cause__
except KeyError as err:
    print(err.__cause__ is a, err.__suppress_context__)


a = ValueError("x")
b = RuntimeError("y")
try:
    raise a from b
except ValueError:
    pass
try:
    raise a
except ValueError as err:
    print(err.__cause__ is b, err.__suppress_context__)
try:
    raise a from None
except ValueError as err:
    print(err.__cause__ is None, err.__suppress_context__)


try:
    try:
        print([1][7])
    except IndexError as e:
        err = e
        raise ValueError("nested")
except ValueError as v:
    print(v.__context__ is err)


def reroute() -> None:
    try:
        raise ValueError("first")
    except ValueError:
        try:
            raise RuntimeError("second")
        finally:
            raise TypeError("third")

try:
    reroute()
except TypeError as e:
    parent = e.__context__
    if parent is not None:
        print(parent, parent.__context__)


class Original(Exception):
    pass

try:
    raise RuntimeError("wrapper") from Original
except RuntimeError as exc:
    why = exc.__cause__
    if why is not None:
        print(type(why).__name__, len(why.args))


def test(cause: object) -> None:
    try:
        raise RuntimeError("x") from cause
    except TypeError:
        print("invalid cause")

test(42)


class Replacing:
    def __enter__(self) -> int:
        return 0
    def __exit__(self, t, v, tb) -> bool:
        raise TypeError("replacement")

first = ValueError("body")
try:
    with Replacing():
        raise first
except TypeError as e:
    print(e.__context__ is first, e.__cause__ is None)


# The old context is the sole owner of the proposed explicit cause.
target = RuntimeError("target")
try:
    try:
        raise ValueError("root")
    except ValueError:
        raise target
except RuntimeError:
    pass
try:
    try:
        raise TypeError("latest")
    except TypeError:
        raise target from target.__context__
except RuntimeError as err:
    print(err.__cause__, err.__context__, err.__suppress_context__)

# --- expect ---
# True True False
# True True True
# True True True
# True True True
# True True
# True True
# True True
# True True
# True
# second first
# Original 0
# invalid cause
# True True
# root latest True
