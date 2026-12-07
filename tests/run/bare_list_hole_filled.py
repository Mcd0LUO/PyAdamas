# 裸容器标注（def f(xs: list)）的形参洞：调用点实参应当把它填成具体元素类型。
#
# 背景（docs/unknown-convergence.md §9）：0.871 起 `annotation_spells_any()` 把
# 「整条注解就是裸容器名」也算进 `Param::ann_unknown`（契约层为裸容器开豁免），
# 于是 call.cpp 的 `if (p.ann_unknown && !p.inferred) return;` 提前返回，
# 永远走不到 fill_holes_recursive —— 洞填不上，签名停在 func(list[unknown])。
# 结果「标注裸 list 比完全不标注还差」：不标注能靠调用点推出 list[int]。
#
# 0.951 的 same_degradable_shell 让多态退化保结构后，这个填洞可以安全接管：
# 单类型收敛、多类型退化成 list[unknown]（保住容器外壳）。
#
# 对拍：python3 tests/run/bare_list_hole_filled.py 逐字节一致。


def total(xs: list) -> int:
    s = 0
    for x in xs:
        s = s + x
    return s


data: list[int] = [1, 2, 3, 4]
print(total(data))


# 元素含 0 时也要正确：unknown 域里 0 与 None 同表示（docs/compatibility.md:75），
# 洞没填上时 sorted 会把 0 认成 None 而抛 TypeError。
def ordered(xs: list) -> list:
    return sorted(xs)


zeros: list[int] = [0, 3, 1, 2]
print(ordered(zeros))


# 多类型调用点：填洞后遇到异构实参，退化必须保住容器外壳（list[unknown]），
# 而不是退成裸 unknown（后者会让降级层认不出是容器）。
def first_len(xs: list) -> int:
    return len(xs)


nums: list[int] = [1, 2]
words: list[str] = ['a', 'b', 'c']
print(first_len(nums), first_len(words))

# --- expect ---
# 10
# [0, 1, 2, 3]
# 2 3
