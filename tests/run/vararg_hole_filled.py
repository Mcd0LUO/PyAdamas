# *args 位置裸容器标注的类型洞：调用点实参应当把它填成具体元素类型。
#
# 背景（docs/unknown-convergence.md §10.6）：`def f(*xs: list)` 的 vararg_ty 是
# `list[fresh_hole]`，但 call.cpp 的 vararg 分支原来只做 assignable、从不填洞，
# 于是 *args 形态永远停在 `func(*list[unknown])`。stdlib/heapq.py 的
# `def merge(*iterables: list)` 正是这个形状。
#
# 修法与普通形参同口径：填洞后若遇到异构实参，按 same_degradable_shell
# 保结构（list[int] + list[str] -> list[unknown]），外壳不一致才退裸 unknown。
#
# 对拍：python3 tests/run/vararg_hole_filled.py 逐字节一致。


def sum_all(*xs: list) -> int:
    total = 0
    for one in xs:
        for v in one:
            total = total + v
    return total


a: list[int] = [1, 2, 3]
b: list[int] = [4, 5]
print(sum_all(a, b))


# 多类型实参：填洞后退化必须保住容器外壳（list[unknown]），不能报错也不能退成裸 unknown。
def count_all(*xs: list) -> int:
    return len(xs)


nums: list[int] = [1, 2]
words: list[str] = ['x']
print(count_all(nums, words))


# 标量实参：unknown 是能同时容纳容器与标量的表示。
def count_any(*xs) -> int:
    return len(xs)


print(count_any(1, 2, 3))

# --- expect ---
# 15
# 2
# 3
