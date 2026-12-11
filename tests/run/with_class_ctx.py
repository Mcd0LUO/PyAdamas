class Guard:
    n: int
    def __init__(self) -> None:
        self.n = 0
    def __enter__(self) -> Guard:
        self.n = 1
        return self
    def __exit__(self, a: str, b: str, c: int) -> bool:
        self.n = 2
        return False

g = Guard()
with g as x:
    print(x.n)
print(g.n)

with Guard() as y:
    print(y.n)
print(y.n)

# --- expect ---
# 1
# 2
# 1
# 2
