class Point:
    def __init__(self, x: int) -> None:
        self.start = x
        self.end = 10
    @property
    def width(self) -> int:
        return self.end - self.start
    def scale(self, by: int = 3) -> int:
        return self.width * by
