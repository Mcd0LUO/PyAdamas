# list / tuple 拼接（0.952）：`[1, 2] + [3]` 与 `(1,) + (2,)`。
#
# 原来报 `operator '+' on 'list[int]' is not supported by the code generator yet`
# —— 而这是最常见的列表操作之一。
#
# 实现照 dict 的 `|`（PEP 584）的做法：`ListCopy(左)` 再 `ListExtend(右)`，
# 返回**新**序列（CPython 语义，原序列不变）。tuple 与 list 的运行期表示相同，
# 走同一套，只是结果类型是 tuple。
a = [1, 2]
b = [3]
c = a + b
print(c, a, b)

# 链式 + 与空列表
print((a + b) + [4])
empty: list[int] = []
print(empty + a + b)

# += 是原地 extend（原来是支持的）
a += [9]
print(a)

# tuple 拼接
print((1, 2) + (3,))
print((1,) + (2, 3))
print((1, 2) + ())

# 元素类型不同的字符串列表
print(['x'] + ['y', 'z'])

# --- expect ---
# [1, 2, 3] [1, 2] [3]
# [1, 2, 3, 4]
# [1, 2, 3]
# [1, 2, 9]
# (1, 2, 3)
# (1, 2, 3)
# (1, 2)
# ['x', 'y', 'z']
