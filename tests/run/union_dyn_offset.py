# 0.875（M3）：两个成员都有 m、字段布局不同——动态分派按实际类型选实现，
# 不能按第一个成员的布局静态读（旧实现直接拒绝；现在运行期正确分派）。
class C:
    def __init__(self) -> None:
        self.v = 5

    def m(self) -> int:
        return self.v


class D:
    def __init__(self) -> None:
        self.pad = 1
        self.w = 7

    def m(self) -> int:
        return self.w


def f(x: C | D) -> int:
    return x.m()


print(f(C()))
print(f(D()))

# --- expect ---
# 5
# 7
