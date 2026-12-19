class Flags:
    bs: list[bool]

    def __init__(self) -> None:
        self.bs = [True, False]

    def get(self, i: int) -> bool:
        return self.bs[i]

f: Flags = Flags()
print(f.get(0))
print(f.get(1))
print(len(f.bs))
