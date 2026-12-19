# P0：未标注形参先收 None、随后又被单态回填成具体类型时，`p is None`
# 不能被降级成常量 false（None 与 0 同形；数值槽收不下 None）。
# 覆盖：显式 None / 关键字 None / 方法形参 / None 默认值 / Optional 标注 /
# 容器元素 / 递归自调用 / 函数值别名间接调用，以及「先 int 后 None」的
# 反向顺序（既有退化路径不能回退）。
# 输出与 CPython 3.14 逐字节一致；-O0..-O3 同结果。
# 注：动态通道里 None 与 0 同形是既有表示限制（见 cpp-final:src/lower/compare_ops.cpp 0.952
# 注释与 nanbox 分期），本用例是「is None 常量折叠」回归，特意不把 int 0 送进
# 动态形参（否则会被判成 None，与本缺陷无关）。


def three_way(p):
    if p is None:
        return "none"
    elif p > 0:
        return "pos"
    else:
        return "neg"


def is_not_none(p):
    if p is not None:
        return p * 10
    return -1


class Holder:
    def pick(self, p):
        if p is None:
            return "none"
        return p + 100


def with_default(p=None):
    if p is None:
        return "none"
    return p + 1


def keyword_call(p):
    if p is None:
        return "none"
    return p + 2


def none_then_int(p):
    if p is None:
        return "N"
    return "I"


def annotated(p: int | None):
    if p is None:
        return "none"
    return p + 3


def container(xs: list[int | None]):
    out = []
    for x in xs:
        if x is None:
            out.append("N")
        else:
            out.append(str(x))
    return out


def inferred_container(xs):
    out = []
    for x in xs:
        if x is None:
            out.append("N")
        else:
            out.append(str(x))
    return out


def first_is_none(xs):
    if xs[0] is None:
        return "N"
    return "V"


def count_none(xs):
    n = 0
    for x in xs:
        if x is None:
            n += 1
    return n


def classify(p):
    if p is None:
        return "none"
    elif p > 0:
        return "pos"
    else:
        return "neg"


def rec(n):
    if n is None:
        return 100
    if n <= 1:
        return 1
    return n * rec(n - 1)


def h1(p):
    if p is None:
        return "none"
    return p + 1


def h2(p):
    if p is None:
        return "none"
    return p + 2


# None 先、int 后（selfhost12 的触发形态）
print(three_way(None))
print(three_way(7))
print(three_way(-3))
# 反向顺序：int 先、None 后（既有 p.inferred 退化路径，不能回退）
print(three_way(5))
print(three_way(None))
print(is_not_none(None))
print(is_not_none(4))
print(Holder().pick(None))
print(Holder().pick(8))
print(with_default())
print(with_default(9))
print(keyword_call(p=None))
print(keyword_call(6))
# 只有 None 在前、后续全是 int 的最短触发形态（没有后面的 None 把它救回动态）
print(none_then_int(None))
print(none_then_int(7))
print(annotated(None))
print(annotated(11))
print(",".join(container([None, 1, 2])))
print(",".join(inferred_container([None, 3])))
print(",".join(inferred_container([4, 5])))
# 容器元素：先由 [1,2] 单态成 list[int]，再传元素类型未知的 [None]
# （list[unknown]）——元素上的 `is None` 不能被折成常量 false。
print(first_is_none([1, 2]))
print(first_is_none([None]))
print(count_none([1, 2]))
print(count_none([None]))
# 反向顺序：未知元素容器先到，函数体保持动态元素类型
print(first_is_none([None]))
print(first_is_none([3, 4]))
# selfhost12 原形：三路 if/elif/else，None 先到、后续只有 int——
# 基线把 `p is None` 折成常量 false，None 恒走 else。
print(classify(None))
print(classify(7))
print(classify(-3))
# 递归自调用：先 None 后 int 把形参单态成 int 时同样会把 is None 折成 false
print(rec(None))
print(rec(5))
# 函数值合流（sig_aliases）：间接调用实参里的 None 也要镜像到候选签名
fs = [h1, h2]
print(fs[0](None))
print(fs[0](3))
print(fs[1](None))
print(fs[1](4))

# --- expect ---
# none
# pos
# neg
# pos
# none
# -1
# 40
# none
# 108
# none
# 10
# none
# 8
# N
# I
# none
# 14
# N,1,2
# N,3
# 4,5
# V
# N
# 0
# 1
# N
# V
# none
# pos
# neg
# 100
# 120
# none
# 4
# none
# 6
