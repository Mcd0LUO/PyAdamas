class C:
    items: dict[str, int]
    def __init__(self) -> None:
        self.items = {"x": "bad"}
print(C().items["x"])
