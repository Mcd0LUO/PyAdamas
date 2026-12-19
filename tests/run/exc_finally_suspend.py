# finally 内的裸 raise 跨 yield 保留原异常，但调用者仍看到自己的异常。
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
