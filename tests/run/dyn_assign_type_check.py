# OPEN_BUGS B1 回归：Any → 有标注类/列表赋值的运行期健全性检查（TypeError，而不是段错误）。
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
