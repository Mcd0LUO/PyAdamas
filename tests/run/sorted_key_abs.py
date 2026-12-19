# `sorted(key=abs)`（0.952）。
#
# 内建函数没有闭包对象，不能按用户函数那样调用；`len` 早就特判成取长度，
# `abs` 之前直接报 `sorted() 'key' does not support the builtin 'abs'`。
# 现在按同一模式特判：整数走 `AbsI64`、浮点走 `MathFabs`，键类型跟随元素类型。
print(sorted([-3, 1, -2]))
print(sorted([-3, 1, -2], key=abs))
print(sorted([-1.5, 0.5, -2.5], key=abs))
print(sorted(['bb', 'a', 'ccc'], key=len))
print(sorted([-3, 1, -2], key=abs, reverse=True))
print(sorted([-10, 2, -3, 4], key=abs))

# --- expect ---
# [-3, -2, 1]
# [1, -2, -3]
# [0.5, -1.5, -2.5]
# ['a', 'bb', 'ccc']
# [-3, -2, 1]
# [2, -3, 4, -10]
