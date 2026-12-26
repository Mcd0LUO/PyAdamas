
class C:
    @staticmethod
    def get(x: int) -> int:
        return x
    @staticmethod
    def plus(x: float) -> float:
        return x + 1.0
    @staticmethod
    def mix(x: float, i: int, y: float, j: int, z: float) -> float:
        return x + y + z + float(i + j)
def invoke(c: object) -> None:
    print(c.get(42), c.plus(42.5), c.mix(1.5, 2, 3.5, 4, 5.5))
invoke(C())

# --- expect ---
# 42 43.5 16.5
