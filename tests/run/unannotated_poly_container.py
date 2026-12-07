# 未标注形参在多态容器调用下的退化：必须保留容器外壳（list[unknown]），
# 不能退化成裸 unknown —— 否则降级层认不出它是容器，sorted()/for 都编译不过。
#
# 背景（docs/unknown-convergence.md §9.12）：call.cpp 的多态退化分支原来直接写
# p.ty = t_unknown()，把一个被 list[int] 和 list[str] 两个调用点推断出来的形参
# 退成裸 unknown。降级层于是报 "sorted() cannot iterate over 'unknown'"，
# 本来能编译的程序反而编译不过。修复保留容器外壳、只把元素退成 unknown。
#
# 但**外壳不一致时必须退回裸 unknown**：unknown 是动态通道，list[unknown] 是
# 容器 ABI，两者不能互换（tests/run/vt_isolate_runtime_guard.py 的
# spawn_it(values) + spawn_it(7) 在没有这条判据时直接段错误）。
#
# 对拍：python3 tests/run/unannotated_poly_container.py 逐字节一致。


def sort_any(items) -> list:
    return sorted(items)


nums: list[int] = [3, 1, 2]
words: list[str] = ['c', 'a', 'b']
print(sort_any(nums))
print(sort_any(words))


def total_of(items) -> int:
    total = 0
    for x in items:
        total = total + x
    return total


a: list[int] = [1, 2, 3]
b: list[int] = [4, 5]
print(total_of(a))
print(total_of(b))


# 外壳不一致（list 后接标量）必须仍然可编译、可运行 —— 退回裸 unknown。
def describe(v) -> str:
    if isinstance(v, list):
        return "list"
    return "scalar"


print(describe([1, 2]))
print(describe(7))

# --- expect ---
# [1, 2, 3]
# ['a', 'b', 'c']
# 6
# 9
# list
# scalar
