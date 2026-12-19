class Res:
    v: int
    def __init__(self, x: int) -> None:
        self.v = x
    def __enter__(self) -> Res:
        return self
    def __exit__(self, a: str, b: str, c: int) -> bool:
        return False

with Res(1) as a, Res(2) as b:
    print(a.v, b.v)

with Res(3) as c:
    with Res(4) as d:
        print(c.v + d.v)

# --- expect ---
# 1 2
# 7
