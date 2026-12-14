class C:
    v: int
    def __init__(self) -> None:
        self.v = 3

def pick(c: "C") -> int:
    return c.v

print(pick(C()))
