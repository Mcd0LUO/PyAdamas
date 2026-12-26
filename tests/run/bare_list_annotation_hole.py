# 裸容器标注的类型洞：§9 的**永远绿**回归锚点（当前行为不改，只钉住已经正确的语义）。
#
# 背景（完整推导见旧文档（已移除） §9）：`def f(xs：list)` 的裸 `list`
# 解析成 `list[fresh_hole]`（cpp-final:src/typecheck/annotation.cpp 的裸容器分支），但
# cpp-final:src/typecheck/typecheck_sig.cpp:184-186 把「整条注解就是裸容器名」也算进了
# `Param::ann_unknown`（← cpp-final:src/typecheck/contract.cpp:113-119 的
#   annotation_spells_any / :76-80 bare_container_name）；
# 于是 cpp-final:src/typecheck/call.cpp:198 的 `if (p.ann_unknown && !p.inferred) return;`
# 提前返回，永远走不到 call.cpp:259-265 的 fill_holes_recursive —— 洞填不上，
# 签名停在 `func(list[unknown])`。
#
# 后果：`def g(xs)`（不标注）能靠调用点实参推出 `list[int]`，
#       `def g(xs: list)`（裸 list）反而停在 `list[unknown]` —— 标注比不标注还差。
# 一旦函数体对元素做「需要元素静态类型」的操作，unknown 元素比较会撞上
# docs/reference/compatibility.md:75 声明的「None 与 0 同一个表示」，把 0 认成 None，
# 抛 TypeError。最小判据（当前红，修复后应变绿）见 §9「验收判据」。
#
# 因此本文件**只断言当前已正确、且第 1 层修完也不会变的语义**：
#   1) 不标注形参能推出具体元素类型，运行期正确；
#   2) 裸 list 标注在「不需要元素静态类型」的用法上运行期正确（len / 下标算术）；
#   3) 裸 list 标注 + 函数体 append 具体类型字面量 —— 唯一能让洞靠体后回填
# （cpp-final:src/typecheck/func.cpp:309-320）收敛的形态，今天就能到 list[int]；
#   4) **嵌套**裸容器（dict[str, list]）的洞今天就能被调用点填上 —— 证明
#      fill_holes_recursive 这条链本身是好的，坏的是 ann_unknown 早退把
#      「整条注解就是裸容器」挡在了门外；
#   5) 不含 0 的 list[int] 经裸 list 形参排序今天正确（含 0 的那组是已知缺口，
#      故意不写断言：写死「当前抛异常」会在修复后变红）。
#
# ⚠️ 刻意**不用**同一个裸 list 函数同时接收 list[int] 和 list[str]（多态调用点）：
# 那条路走 call.cpp:307-315 的多态退化，第 1 层修复过程中会变动 —— A2 的中间版本
# 实测把它从 `func(list[unknown])` 退化成 `func(unknown)`，codegen 直接报
# `sorted() cannot iterate over 'unknown'`。这条缺陷本身是**既有缺陷、非本任务引入**，
# 独立记录在 旧文档（已移除） §3.5，并已立项为 task-6（多态退化保结构）。
# 把多态写进回归锚点，等于把「修不修都要绿」的文件绑到一条正在动的健全性缺陷上。
#
# 修复后应在此文件**追加**（现在写必然红，等第 1 层修复 / A3 跨模块）：
#   def fixed(xs: list) -> list:
#       return sorted(xs)
#   print(fixed([0, 1, 2]))     # 现在 TypeError；修复后应为 [0, 1, 2]
#   def fixed2(xs: list) -> int:
#       return xs[0].bit_length()
#   print(fixed2([1, 2, 3]))    # 现在 TypeError；修复后应为 1
#
# 对拍：python3 tests/run/bare_list_annotation_hole.py（CPython 3.14）逐字节一致。


def unannotated_arith(xs) -> int:
    return xs[0] + xs[-1]


def bare_arith(xs: list) -> int:
    return xs[0] + xs[-1]


def explicit_arith(xs: list[int]) -> int:
    return xs[0] + xs[-1]


data: list[int] = [1, 2, 3]
print(unannotated_arith(data), bare_arith(data), explicit_arith(data))


def unannotated_len(xs) -> int:
    return len(xs)


def bare_len(xs: list) -> int:
    return len(xs)


print(unannotated_len(data), bare_len(data))


# 3) 体后回填能收敛的形态：函数体 append 了具体类型字面量。
def bare_append(xs: list) -> int:
    xs.append(64)
    return xs[0] + xs[-1]


print(bare_append([1, 2, 3]))


# 4) 嵌套裸容器的洞今天就能填上：调用点 dict[str, list[int]] 把内层 list 的洞填成 int。
def nested_container(d: dict[str, list]) -> int:
    total = 0
    for x in d['k']:
        total = total + x
    return total


nested: dict[str, list[int]] = {'k': [1, 2, 3]}
print(nested_container(nested))


# 5) 不含 0 的元素不会撞上「0 与 None 同表示」，裸 list 形参排序今天正确。
#    两个函数分开写（各自单态），避免依赖「多态退化」这条会变动的路径。
def bare_sorted_ints(xs: list) -> list:
    return sorted(xs)


def bare_sorted_strs(xs: list) -> list:
    return sorted(xs)


nonzero: list[int] = [5, 1, 8, 3, 8, 2]
print(bare_sorted_ints(nonzero))

strings: list[str] = ['pear', 'apple', 'fig']
print(bare_sorted_strs(strings))

# --- expect ---
# 4 4 4
# 3 3
# 65
# 6
# [1, 2, 3, 5, 8, 8]
# ['apple', 'fig', 'pear']
