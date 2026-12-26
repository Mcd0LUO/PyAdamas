class Parent:
    @staticmethod
    def adjust(x: int, scale: int = 3) -> int:
        return x + scale
    @classmethod
    def label(cls, x: int) -> int:
        return x * 2
