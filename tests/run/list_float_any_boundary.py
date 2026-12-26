# list[float] 经 Any 边界后按 double 打印：elem_kind=4 回归（OPEN_BUGS A1）。
# 覆盖：类字段里 list[float] 经 Any 返回（tolist）、直接 Any 返回、
#       Any 元素取用（下标读要装箱）、嵌套 list[float]、静态拷贝/切片/
#       排序/推导式、混入 int 降级 kind2、空表 append。


class Arr:
    xs: list[float]

    def __init__(self, xs: list[float]) -> None:
        self.xs = xs

    def tolist(self) -> list[float]:
        return self.xs


def make_arr(size: Any = None) -> Any:
    d: list[float] = [0.1, 0.2, 0.3]
    return Arr(d)


def make_list() -> Any:
    d: list[float] = [0.1, 0.2, 0.3]
    return d


# 1) 类字段里的 list[float] 经 Any 方法返回边界后仍按 double 打印
a = make_arr(3)
print(a.tolist())

# 2) 直接经 Any 返回 list[float]：print/repr/str 三条动态路径
x = make_list()
print(x)
print(repr(x))
print(str(x))

# 3) Any 元素取用：下标读出的裸 double 进 unknown 域必须装箱
print(x[1])
print(x[-1])
print(x[1] + 1)
print(str(x[1]))
print(repr(x[1]))

# 4) 静态 list[float] 的拷贝/切片/排序/推导式仍带 float 标签
d: list[float] = [0.3, 0.1, 0.2]
print(d)
print(sorted(d))
print(d[1:])
print(list(d))
print(d[::-1])
print([v * 2.0 for v in d])

# 5) 嵌套 list[float]：外层全堆（kind1），内层全 float（kind4）
nest: list[list[float]] = [[0.1, 0.2], [0.3]]


def make_nest() -> Any:
    return nest


y = make_nest()
print(y)
print(y[0])

# 6) 混入 int：**kind4 保持 kind4，int 值按 double 存**（0.951 改）。
#
#    原来是「Any 下标写把 kind4 降级为 2」：元素全被覆盖时看着没问题，
#    但**只覆盖一部分**就出事 —— 剩下的裸 double 在 kind2 里被当机器字/指针，
#    实测 `[1.5,2.5]` 只写下标 0 后下标 1 打印成 4612811918334230528。
#
#    现在与**静态路径完全一致**：`xs: list[float] = [1.5,2.5]; xs[0] = 9`
#    的静态元素类型是 float，9 被 coerce 成 9.0（实测 `[9.0, 2.5]`），
#    unknown 接收者也走同一口径。所以这里打印 `[1.0, 2.0, 3.0]` 而不是
# CPython 的 `[1, 2, 3]` —— 与 docs/reference/compatibility.md 的「静态槽类型决定
#    显示类型」（`x: float = 1; print(x)` → `1.0`）同一条规则。


def make_mixed() -> Any:
    d: list[float] = [0.1, 0.2, 0.3]
    return d


z = make_mixed()
z[0] = 1
z[1] = 2
z[2] = 3
print(z)
print(len(z))
print(z[1])

# 7) 空 list[float] 经 Any：打印 []，append 后仍是 float 列表


def make_empty() -> Any:
    d: list[float] = []
    d.append(1.5)
    d.append(2.5)
    return d


print(make_empty())

# --- expect ---
# [0.1, 0.2, 0.3]
# [0.1, 0.2, 0.3]
# [0.1, 0.2, 0.3]
# [0.1, 0.2, 0.3]
# 0.2
# 0.3
# 1.2
# 0.2
# 0.2
# [0.3, 0.1, 0.2]
# [0.1, 0.2, 0.3]
# [0.1, 0.2]
# [0.3, 0.1, 0.2]
# [0.2, 0.1, 0.3]
# [0.6, 0.2, 0.4]
# [[0.1, 0.2], [0.3]]
# [0.1, 0.2]
# [1.0, 2.0, 3.0]
# 3
# 2.0
# [1.5, 2.5]
