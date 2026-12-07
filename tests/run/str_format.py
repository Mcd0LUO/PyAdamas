# str.format()（0.952）—— 编译期字面量格式串 + 位置字段。
#
# 原来直接报 `str method 'format' is not supported by the code generator yet`。
# 实现：格式串必须是编译期字面量，编译期拆成「字面量片段 + 位置字段」，实参按
# 源码顺序各求值一次，每字段按静态类型走 f-string 同款的 Fmt*（空 spec，总是
# 返回新分配的字符串），最后 StrConcat 拼接。零运行期新代码。
#
# 支持：`{}` 自动编号、`{0}` 显式下标、`{{`/`}}` 转义。
# 不支持（报清晰错误并引导 f-string）：格式说明符、`{!r}` 转换、关键字字段、
# 属性/下标字段、非字面量格式串。

print('{} {}'.format(1, 2))
print('{0}-{1}'.format('a', 'b'))
print('{1} {0}'.format('x', 'y'))
print('{0} {0}'.format('rep'))
print('{{}}'.format())
print('{{{}}}'.format(7))
print('no fields'.format())
print('a{}b{}c'.format(1, 2))

# 多余的位置实参被静默忽略（CPython 口径）
print('{}'.format(1, 2, 3))

# 各类型的 str 化（走 Fmt*，与 f-string 同一套引擎）
print('{}'.format(None))
print('{}'.format(True))
print('{}'.format(1.5))
print('{}'.format(-0.0))
print('{}'.format('s'))

# 同一实参只求值一次
count = 0

def f() -> str:
    global count
    count += 1
    return 'v'

print('{0} {0}'.format(f()), count)

# 格式说明符（静态 spec，原样交给运行期的 fmt_parse —— 与 f-string 同一条路径）
print('[{:>5}]'.format(42))
print('[{:<5}]'.format(42))
print('[{:^6}]'.format(42))
print('[{:d}]'.format(42))
print('[{:05d}]'.format(42))
print('[{:x}]'.format(255))
print('[{:#x}]'.format(255))
print('[{:,}]'.format(1234567))
print('[{:.2f}]'.format(3.14159))
print('[{:8.3f}]'.format(2.5))
print('[{:>8}]'.format('ab'))
print('[{:.3}]'.format('abcdef'))
print('[{:e}]'.format(1234.5))
print('[{:%}]'.format(0.25))
print('[{:+d}]'.format(7))

# 转换 `!s` / `!r`（0.952 后半）：CPython 字段文法顺序是 `{name!conv:spec}`。
# `!r` 只对 str 和数值类型支持 —— `pa_repr_any` 返回裸 char*，对容器直接用会
# 打印指针（f-string 的 `{x!r}` 对 list 就是这个既有缺陷），宁可不支持。
print('{!r}'.format('hi'))
print('{!s}'.format(42))
print('{!r:>8}'.format('hi'))
print('{!r}'.format(42))
print('{!s:^6}'.format('ab'))

# --- expect ---
# 1 2
# a-b
# y x
# rep rep
# {}
# {7}
# no fields
# a1b2c
# 1
# None
# True
# 1.5
# -0.0
# s
# v v 1
# [   42]
# [42   ]
# [  42  ]
# [42]
# [00042]
# [ff]
# [0xff]
# [1,234,567]
# [3.14]
# [   2.500]
# [      ab]
# [abc]
# [1.234500e+03]
# [25.000000%]
# [+7]
# 'hi'
# 42
#     'hi'
# 42
#   ab  
