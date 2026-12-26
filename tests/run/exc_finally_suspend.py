# A bare raise in finally across a yield preserves the original exception, but the caller still sees its own exception.
def gen() -> int:
    try:
        raise ValueError("first")
    finally:
        yield 1
        raise


g = gen()
try:
    raise TypeError("caller")
except TypeError:
    print(next(g))
    try:
        raise
    except TypeError:
        print("caller")
try:
    next(g)
except ValueError:
    print("original")
except RuntimeError:
    print("lost")

# --- expect ---
# 1
# caller
# original
