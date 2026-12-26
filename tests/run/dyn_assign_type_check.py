# OPEN_BUGS B1 regression: runtime sanity check (TypeError instead of segfault) for Any -> annotated class/list assignment.
class Box:
    v: int
    def __init__(self, v: int) -> None:
        self.v = v
    def get(self) -> int:
        return self.v

def take(xs: Any) -> int:
    ys: list[Box] = xs
    return ys[0].get()

ok: list[Box] = [Box(7)]
print(take(ok))

bad: list[float] = [1.0, 2.0]
try:
    print(take(bad))
except TypeError:
    print("TypeError ok")

# --- expect ---
# 7
# TypeError ok
