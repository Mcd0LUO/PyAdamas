# 枚举成员的 str / print（0.952）：CPython 口径是 `ClassName.member`。
#
# 原来一律走默认的 `<ClassName object>` —— 实测 `print(Color.RED)` 打印
# `<Color object>`，`str(Color.RED)` 也一样，属于**静默错值**。
#
# 修法：枚举成员对象是编译器生成的实例，带 `name` / `value` 字段
# （lower/class.cpp 的 EnumMember 构造）。`class_default_str` 对 `is_enum` 的类
# 运行期读 `name` 字段，与类名 `StrConcat` 拼接（StrConcat 是纯函数，不接管
# 实参所有权，所以借用引用可以直接用）。print 的两条默认路径（stdout / file）
# 也改走 `class_default_str`。
from enum import Enum


class Color(Enum):
    RED = 1
    GREEN = 2


print(Color.RED)
print(str(Color.GREEN))
print('{}'.format(Color.RED))
print(Color.RED.name, Color.RED.value)


class Plain:
    pass


# 非枚举类仍走默认描述（两边都非空即可，具体格式两边不同：CPython 是
# `<__main__.Plain object>`，PyAdamas 是 `<Plain object>`）
print(len(str(Plain())) > 0)

# repr（0.952 后半）：CPython 是 `<ClassName.member: value>`。
# value 只处理 int / float（枚举值绝大多数是这两种）；其它类型退回默认描述。
print(repr(Color.RED))
print('{!r}'.format(Color.GREEN))
print('{!r:>18}'.format(Color.RED))

# --- expect ---
# Color.RED
# Color.GREEN
# Color.RED
# RED 1
# True
# <Color.RED: 1>
# <Color.GREEN: 2>
#     <Color.RED: 1>
