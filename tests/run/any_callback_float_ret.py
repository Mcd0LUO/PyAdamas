# C1 regression: unknown callee returning float / int assigned to a float target (list element / name slot)
# takes the 'direct double bit-pattern return' fast path; int results must coerce to float.
def apply_list(f: Any, xs: list[float]) -> None:
    for i in range(len(xs)):
        xs[i] = f(i)

def cbf(n: int) -> float:
    return float(n) * 1.5

def cbi(n: int) -> int:
    return n + 1

def to_name(f: Any) -> float:
    z: float = 0.0
    z = f(3)
    return z

xs: list[float] = [0.0] * 3
apply_list(cbf, xs)
print(xs[0], xs[1], xs[2])
apply_list(cbi, xs)
print(xs[0], xs[1], xs[2])
print(to_name(cbi))

# --- expect ---
# 0.0 1.5 3.0
# 1.0 2.0 3.0
# 4.0
