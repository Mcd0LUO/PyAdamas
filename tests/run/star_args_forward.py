# `f(*args)` 展开：把 `*args` 列表逐项填进被调方的固定位置参数（0.952）。
#
# 原来报 `'*' cannot be expanded before the fixed positional parameters are filled;
# pass the iterable after them or make the parameter count static` —— 于是
# 「转发实参」这个最常见的泛型包装写法完全不可用。
#
# 实现照 `aggregate.cpp` 的 `elem_at`：**先用列表的元素域读出来、再 coerce 到
# 形参域**。直接按形参域 `def` 是错的 —— `*args` 的元素域是 unknown，按标量处理后
# 堆指针会被当整数（第一版就是这么段错误的，ASan 定位在 wrap 的第一条语句）。
def add(a: int, b: int) -> int:
    return a + b


def call2(f, *args):
    return f(*args)


print(call2(add, 1, 2))
print(call2(add, 10, 20))


def triple(a: int, b: int, c: int) -> int:
    return a * 100 + b * 10 + c


def call3(f, *args):
    return f(*args)


print(call3(triple, 1, 2, 3))

# 显式实参 + *args 混用（剩余参数由列表补齐）


def call_mixed(f, x: int, *rest):
    return f(x, *rest)


print(call_mixed(add, 5, 7))

# --- expect ---
# 3
# 30
# 123
# 12
