# unknown_int_precision.py —— unknown 域两个 int 的比较必须精确（R63 审计 149 `precision`）。
#
# 背景：pa_any_cmp / pa_any_cmp_t（tagged 与 desc/untagged 两个入口）原来把所有
# 数值先升成 double 再比，2^53 以上的低位会丢：9007199254740992 与
# 9007199254740993 被比成相等（`==` 为 True、`<` 为 False）。修复：两侧
# 都是 int 时按 int64 精确比较；int/float 混比仍按 docs/language.md §比较 的
# 「先提升再比」（转 double），所以 9007199254740993 == 9007199254740992.0 仍为 True。
#
# 覆盖：异构 list[unknown] 下标读出、Any 形参（跨函数调用）、算术结果进
# unknown 三处生产者；含负数与 int64 边界；混浮点语义回归。
from typing import Any


def cmp_any(a: Any, b: Any) -> None:
    print(a == b, a < b, a != b, a > b, a <= b, a >= b)


# 1) 审计原例：异构容器下标读出（tagged 路径两侧都是 PA_TAG_INT）
xs = [9007199254740992, 9007199254740993, "x"]
print(xs[0] == xs[1], xs[0] < xs[1], xs[0] != xs[1])
print(xs[1] > xs[0], xs[1] <= xs[0], xs[0] >= xs[1])

# 2) 跨函数 Any 形参（unknown 解码走 tag 与探针两条入口，结果必须一致）
cmp_any(xs[0], xs[1])
cmp_any(xs[1], xs[0])
cmp_any(xs[0], xs[0])

# 3) 负数与 int64 边界：double 转换同样会把这些相邻整数压成同一个值
neg = [-9007199254740993, -9007199254740992, "x"]
print(neg[0] < neg[1], neg[0] == neg[1], neg[0] > neg[1])
top = [9223372036854775807, 9223372036854775806, "x"]
print(top[0] > top[1], top[0] == top[1])
low = [-9223372036854775807, -9223372036854775806, "x"]
print(low[0] < low[1], low[0] == low[1])

# 4) 算术结果进 unknown：2 ** 53 与 2 ** 53 + 1
comp = [2 ** 53, 2 ** 53 + 1, "x"]
print(comp[0] == comp[1], comp[0] < comp[1])
cmp_any(2 ** 53, 2 ** 53 + 1)

# 5) 混浮点语义保持「先提升再比」：int/float 仍转 double，不引入精确混比
f = [1, 1.0, 2.5, 9007199254740992.0, "x"]
print(f[0] == f[1], f[0] < f[1], f[0] != f[1])
print(f[2] == 2.5, f[2] < 3, 3 > f[2])
print(xs[1] == f[3], xs[0] == f[3])
print(f[0] < f[2], f[2] > f[1], f[2] <= f[1])

# 6) bool 在 unknown 算术域就是 0/1（ANY_INT），不因新分支改变
b = [True, 1, 0, "x"]
print(b[0] == b[1], b[0] > b[2], b[1] != b[2])

# --- expect ---
# False True True
# True False False
# False True True False True False
# False False True True False True
# True False False False True True
# True False False
# True False
# True False
# False True
# False True True False True False
# True False False
# True True True
# True True
# True True False
# True True True
