class CM:
    def __enter__(self) -> int:
        return 1
    def __exit__(self, t: object, v: object, tb: object) -> bool:
        raise RuntimeError("exit")

try:
    with CM():
        raise ValueError("origin")
except RuntimeError as e:
    print(str(e), str(e.__context__), str(e.__cause__))

try:
    try:
        raise ValueError("first")
    finally:
        raise TypeError("second")
except TypeError as x:
    print(str(x), str(x.__context__))

def fail() -> None:
    try:
        raise ValueError("source")
    except ValueError as first:
        try:
            raise TypeError("middle") from first
        except TypeError:
            try:
                raise
            finally:
                raise RuntimeError("last") from None

try:
    fail()
except RuntimeError as last:
    mid = last.__context__
    print(mid, last.__cause__, last.__suppress_context__)
    if mid is not None:
        print(mid.__cause__, mid.__context__, mid.__suppress_context__)

class Replacer:
    def __enter__(self) -> int:
        return 1
    def __exit__(self, t: object, v: object, tb: object) -> bool:
        raise RuntimeError("exit") from None

def nested() -> None:
    try:
        raise LookupError("older")
    except LookupError:
        with Replacer():
            raise ValueError("body")

try:
    nested()
except RuntimeError as e:
    inner = e.__context__
    print(inner, e.__cause__, e.__suppress_context__)
    if inner is not None:
        print(inner.__context__)

# --- expect ---
# exit origin None
# second first
# middle None True
# source source True
# body None True
# older
