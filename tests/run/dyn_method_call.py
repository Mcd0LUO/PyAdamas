# 0.875 (M3): dynamic method calls on unknown/union receivers (runtime name resolution + 2-way polymorphic cache).
class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def get(self) -> int:
        return self.v


class DBox(Box):
    def twice(self) -> int:
        return self.v * 2


def call_get(x: Any) -> int:
    return x.get()


def call_twice(x: Any) -> int:
    return x.twice()


# Same call site sees Box then DBox: cache coverage path.
print(call_get(Box(5)))
print(call_get(DBox(7)))
print(call_twice(DBox(3)))


# A third class at the same call site: with the 2-way cache full, slot 2 is overwritten; semantics stay correct.
class EBox(Box):
    def get(self) -> int:
        return self.v + 100


print(call_get(EBox(1)))
print(call_get(Box(2)))
print(call_get(DBox(3)))
print(call_get(EBox(4)))

# Union receiver: dispatch by actual runtime type.
def call_union(x: Box | DBox) -> int:
    return x.get()


print(call_union(Box(11)))
print(call_union(DBox(13)))

# Non-instance receiver -> TypeError.
try:
    call_get(3)
except TypeError:
    print("type-error")

# --- expect ---
# 5
# 7
# 6
# 101
# 2
# 3
# 104
# 11
# 13
# type-error
