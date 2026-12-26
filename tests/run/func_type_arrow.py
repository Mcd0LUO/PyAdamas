# func(P...) -> R arrow syntax (equivalent to Callable[[P...], R]) + more lambda expected-type contexts.
def apply(f: func(int) -> int, n: int) -> int:
    acc = 0
    for i in range(n):
        acc += f(i)
    return acc

def apply_f(f: func(float) -> float, xs: list[float]) -> None:
    for i in range(len(xs)):
        xs[i] = f(xs[i])

def make_inc() -> func(int) -> int:
    return lambda x: x + 1

fs: list[func(int) -> int] = [lambda x: x + 10, lambda x: x * 2]
q: tuple[func(int) -> int, int] = (lambda x: x - 3, 7)

print(apply(lambda x: x * 2, 5))
print(apply(lambda x: x + 1, 3))

xs: list[float] = [1.0, 2.0]
apply_f(lambda x: x + 0.5, xs)
print(xs[0], xs[1])

inc = make_inc()
print(inc(4))
print(fs[0](5), fs[1](5))
print(q[0](10), q[1])

# --- expect ---
# 20
# 6
# 1.5 2.5
# 5
# 15 10
# 7 7
