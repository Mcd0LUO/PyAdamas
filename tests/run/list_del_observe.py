# R63：list.clear() / del list[i] 的「先摘后释放」语义（审计 clear、observe）。
# __del__ 看到的是删除之后的状态；回调里追加的元素留在列表里，不被本轮清理吞掉。
# 期望输出由 CPython 3.14 验证（clear 的 __del__ 顺序与 CPython list_clear 一致，为倒序）。
class Item:
    def __init__(self, n: int) -> None:
        self.n = n

    def __del__(self) -> None:
        print("del", self.n, len(xs))


xs: list[Item] = [Item(1), Item(2), Item(3)]
del xs[0]
print("after del", len(xs))
xs.clear()
print("after clear", len(xs))


class Appender:
    def __init__(self, n: int) -> None:
        self.n = n

    def __del__(self) -> None:
        print("app del", self.n, len(zs))
        if self.n == 1:
            zs.append(Appender(2))


zs: list[Appender] = [Appender(1)]
zs.clear()
print("app after clear", len(zs))
zs.clear()
print("app final", len(zs))


class Grower:
    def __init__(self, n: int) -> None:
        self.n = n

    def __del__(self) -> None:
        print("grow del", self.n, len(ys))
        if self.n <= 3:
            ys.append(Grower(10 + self.n))


ys: list[Grower] = [Grower(1), Grower(2), Grower(3)]
ys.clear()
print("grow after clear", len(ys))
ys.clear()
print("grow final", len(ys))

# 普通标量列表（无回调、无堆元素）走零分配快路，行为不变。
ints: list[int] = [1, 2, 3]
ints.clear()
print("ints", len(ints), ints)
floats: list[float] = [1.5, 2.5]
floats.clear()
print("floats", len(floats), floats)
