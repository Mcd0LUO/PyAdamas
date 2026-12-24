# expect: declared type mismatch at list.append of 'items': str -> int
class C:
    items: list[int]
    def __init__(self) -> None:
        self.items = [1]
C().items.append("bad")
