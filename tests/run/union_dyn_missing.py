# 0.875（M3）：联合接收者动态分派——成员缺方法时运行期 AttributeError（不再静默）。
class C:
    def __init__(self) -> None:
        self.v = 5

    def m(self) -> int:
        return self.v


class D:
    def __init__(self) -> None:
        self.w = 7

    def n(self) -> int:
        return self.w


def f(x: C | D) -> int:
    return x.m()


try:
    print(f(D()))
except AttributeError:
    print("attr-error")

# --- expect ---
# attr-error
