class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def get(self) -> int:
        return self.v
