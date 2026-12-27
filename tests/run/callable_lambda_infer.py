# M4: Callable[[P...], R] annotation + lambdas infer parameters from the expected type.
def apply_f(f: Callable[[float], float], xs: list[float]) -> None:
    for i in range(len(xs)):
        xs[i] = f(xs[i])

def apply_i(f: Callable[[int], int], n: int) -> int:
    acc = 0
    for i in range(n):
        acc += f(i)
    return acc

def dbl(x: float) -> float:
    return x * 2.0

g: Callable[[int], int] = lambda x: x + 1
print(g(3))

xs: list[float] = [1.0, 2.0, 3.0]
apply_f(dbl, xs)
print(xs[0], xs[1], xs[2])
print(apply_i(lambda x: x * 2, 5))

# --- expect ---
# 4
# 2.0 4.0 6.0
# 20
