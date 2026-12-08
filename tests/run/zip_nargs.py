# `zip()` 3+ 参数形式（0.952）。
#
# 原来只支持 2 个：`zip() supports exactly two iterables for now`。
# 现在 3+ 参走运行期 `pa_zipn_list`（入参是各列物化后的 list 组成的 list，
# 结果长度取各列最小值），每行的元组按列的元素种类选 heap/scalar/mixed。
print(list(zip([1, 2, 3], 'abc', [10, 20, 30])))
print(list(zip([1], [2], [3])))
print(list(zip([], [1], [2])))
print(list(zip([1, 2], ['a', 'b'], [True, False])))
print(list(zip([1, 2, 3], 'ab')))

# 4 列
print(list(zip([1], [2], [3], [4])))

# 解包使用
for a, b, c in zip([1, 2], [3, 4], [5, 6]):
    print(a + b + c)

# --- expect ---
# [(1, 'a', 10), (2, 'b', 20), (3, 'c', 30)]
# [(1, 2, 3)]
# []
# [(1, 'a', True), (2, 'b', False)]
# [(1, 'a'), (2, 'b')]
# [(1, 2, 3, 4)]
# 9
# 12
