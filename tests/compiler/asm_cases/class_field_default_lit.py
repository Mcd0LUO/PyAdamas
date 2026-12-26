# class-body field defaults (literals): stored once at class-body evaluation, literals
# re-emitted at construction/ctor (stage0 semantics); both with and without __init__.
class Plain:
    x: int = 5
    y: int = 6
    label: str = "p"
    ratio: float = 0.5

class WithInit:
    a: int = 7
    b: str = "hi"

    def __init__(self, k: int) -> None:
        self.k = k

p: Plain = Plain()
w: WithInit = WithInit(3)
print(p.x, p.y, p.label, p.ratio)
print(w.k, w.a, w.b)
