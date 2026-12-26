class Box:
    s: str
    def __init__(self, s: str) -> None:
        self.s = s
    def value(self) -> str:
        return self.s + "!"
