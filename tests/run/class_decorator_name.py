# 类装饰器在类定义点拿到真类对象并继续可用（R72 P0 清单 #1，139 同族）。
#
# 历史形态：自举前端把类装饰器返回值降级成 None，`Box.__name__` 打印 None
# （C++ 打印 Box）。这里只打印 __name__ / 实例属性这类稳定文本，不打印
# 类 repr（pyadamas 与 CPython 的类 repr 格式不同）。输出与 CPython 3.14
# 逐字节一致。

calls = 0


def register(cls: object) -> object:
    global calls
    calls = calls + 1
    return cls


def twice(cls: object) -> object:
    global calls
    calls = calls + 1
    return cls


@register
@twice
class Box:
    n: int = 3


print(calls)
print(Box.__name__)
print(Box().n)

# --- expect ---
# 2
# Box
# 3
