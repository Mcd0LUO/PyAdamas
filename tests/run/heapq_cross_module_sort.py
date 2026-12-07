# heapq 跨模块排序：stdlib/heapq.py 的 nlargest/nsmallest 形参是裸 list，
# 洞在分别编译时冻结，永远是 list[unknown] —— 走 unknown 域的排序族判定。
#
# 这正是 docs/unknown-convergence.md §10.8 的 kind 3（宽松）路径：0 记数值族。
# 修复前任何含 0 的输入都会抛
#   TypeError: '<' not supported between instances of 'int' and 'object'
# （CPython 正常排序）。
#
# 对拍：python3 tests/run/heapq_cross_module_sort.py 逐字节一致。


import heapq


# 元素含 0，且由循环构造（不是字面量，静态推不出具体类型）。
values: list[int] = []
for i in range(6):
    values.append((i * 37) % 1000)
print(heapq.nlargest(3, values))
print(heapq.nsmallest(2, values))


zero_first: list[int] = [0, 3, 1, 2]
print(heapq.nlargest(2, zero_first))
print(heapq.nsmallest(2, zero_first))


words: list[str] = ['pear', 'apple', 'fig']
print(heapq.nlargest(2, words))


# heapq.merge 是 vararg + 跨模块（最难的一档），值正确即可（CPython 返回生成器）。
def merged_ok() -> list:
    from heapq import merge
    a: list[int] = [1, 3, 5]
    b: list[int] = [2, 4, 6]
    return merge(a, b)


print(merged_ok())

# --- expect ---
# [185, 148, 111]
# [0, 37]
# [3, 2]
# [0, 1]
# ['pear', 'fig']
# [1, 2, 3, 4, 5, 6]
