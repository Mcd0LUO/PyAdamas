class C:
    items: list[int]
    def __init__(self) -> None:
        self.items = [1]
C().items.append("bad")
