# A dictionary-held closure has no implicit self; float arguments need unboxing.
class Holder:
    pass


def operations() -> Any:
    base: int = 40
    factor: float = 2.0

    def add(k: int) -> int:
        return base + k

    def scale(v: float) -> float:
        return v * factor

    h = Holder()
    setattr(h, "add", add)
    setattr(h, "scale", scale)
    return h


def invoke(x: Any) -> None:
    print(x.add(2))
    print(x.scale(2.5))
    print(x.add(3))


invoke(operations())

# --- expect ---
# 42
# 5.0
# 43
