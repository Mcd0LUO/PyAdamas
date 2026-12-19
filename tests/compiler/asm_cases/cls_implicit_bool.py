class Flag:
    def __init__(self) -> None:
        self.on = False

    def set(self, v: bool) -> None:
        self.on = v

    def value(self) -> bool:
        return self.on

f: Flag = Flag()
print(f.value())
f.set(True)
print(f.value())
f.set(False)
print(f.value())
