# `len()` 收到标量时的 unknown 路径（0.952 P0 崩溃修复）。
#
# 原来是**进程段错误**：未标注形参的静态类型是 unknown，`len` 降级直接发 `IrOp::Len`，
# 那个指令把操作数当堆对象解引用 —— `h(7)` 读地址 0x7，rc=139（不可捕获）。
#
# 修法：接收者类型未知时走运行期 `pa_any_len`（先探堆标记，非堆/无 `__len__` 抛
# TypeError）。热路径的已知容器类型不受影响（仍用 `IrOp::Len`）。


def h(x):
    return len(x)


print(h([1, 2]))
print(h('abc'))
print(h({'a': 1}))

try:
    print(h(7))
except TypeError as e:
    print('TypeError:', e)


def g(x: object) -> int:
    return len(x)


print(g('abcd'))
print(g([1, 2, 3]))

# --- expect ---
# 2
# 3
# 1
# TypeError: object of type 'int' has no len()
# 4
# 3
