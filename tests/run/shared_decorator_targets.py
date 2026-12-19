def deco(fn):
    def wrap(*args: int, **kwargs: int) -> int:
        print("wrap")
        return fn(*args, **kwargs)
    return wrap

@deco
def add(a: int, b: int = 2) -> int:
    return a + b

@deco
def mul(a: int, b: int = 3) -> int:
    return a * b

print(add(2), mul(4))

# --- expect ---
# wrap
# wrap
# 4 12
