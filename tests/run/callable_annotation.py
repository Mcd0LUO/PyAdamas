# Callable[[T], R] annotation: function values passed across modules/variables call through the static signature (M4 basic).
def apply(f: Callable[[int], int], n: int) -> int:
    acc = 0
    for i in range(n):
        acc += f(i)
    return acc

def cb(x: int) -> int:
    return x + 1

g: Callable[[int], int] = cb
print(apply(cb, 5))
print(g(3))

# --- expect ---
# 15
# 4
