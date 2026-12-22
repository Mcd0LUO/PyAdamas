# Tagged unary, binary and optional conversions use a caller-owned result on Win64.
def show(a: object, b: object) -> None:
    print(a + b, -a, ~b, a << b, a < b)


class Mixed:
    @staticmethod
    def combine(x: float, i: int, y: float, j: int, z: float) -> float:
        return x + y + z + float(i + j)


def call(value: object) -> None:
    print(value.combine(1.5, 2, 3.5, 4, 5.5))


n: big = 9
show(n, 2)
call(Mixed())

# --- expect ---
# 11 -9 -3 36 False
# 16.5
