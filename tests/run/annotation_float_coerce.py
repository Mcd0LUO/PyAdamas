# The annotation decides storage type: an int value in a float location must convert to double.
# This path used to be missing -- `x: float = 1` read the integer bit pattern as a double (5e-324).

def scale(x: float, k: float) -> float:
    return x * k

def half(n: int) -> float:
    return n / 2

def main() -> None:
    a: float = 1
    print(a)

    b: float = 2
    b = 3
    print(b)

    print(scale(2, 1.5))
    print(half(5))

    xs: list[float] = [1, 2, 3]
    print(xs[0], xs[2])
    xs[1] = 7
    print(xs[1])

    print(f"{a} {b}")

main()

# --- expect ---
# 1.0
# 3.0
# 3.0
# 2.5
# 1.0 3.0
# 7.0
# 1.0 3.0
