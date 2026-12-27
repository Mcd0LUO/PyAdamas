# Dynamic attribute protocol on object receivers: property read/write, getattr/setattr/hasattr and bound methods.
class Box:
    def __init__(self, v: int) -> None:
        self.v = v

    @property
    def doubled(self) -> int:
        return self.v * 2

    @doubled.setter
    def doubled(self, value: int) -> None:
        self.v = value

    @property
    def half(self) -> float:
        return self.v / 2

    @property
    def active(self) -> bool:
        return self.v > 0

    def add(self, n: int) -> int:
        return self.v + n

    def positive(self) -> bool:
        return self.v > 0

box = Box(3)
obj: object = box
print(obj.doubled, obj.half, obj.active)
obj.doubled = 10
setattr(obj, "doubled", 12)
print(box.v, getattr(obj, "doubled"))
key = "doubled"
print(getattr(obj, key))
obj.extra = 7
setattr(obj, "other", "ok")
print(obj.extra, obj.other, getattr(obj, "extra"), getattr(obj, "other"))
print(hasattr(obj, "doubled"), hasattr(obj, "missing"))
print(getattr(obj, "missing", 99))
print(getattr(obj, "add")(5))
print(getattr(obj, "positive")())

# --- expect ---
# 6 1.5 True
# 12 24
# 24
# 7 ok 7 ok
# True False
# 99
# 17
# True
