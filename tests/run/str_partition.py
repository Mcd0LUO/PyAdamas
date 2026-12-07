# `str.partition()` / `str.rpartition()`（0.952）。
#
# 与 swapcase 同类：类型检查早就放行（`call_method_table` 里有），降级一直报
# `str method 'partition' is not supported by the code generator yet`。
#
# 返回 3 元组；找不到分隔符时 partition 给 `(s, '', '')`、rpartition 给
# `('', '', s)`（CPython 口径）。
print('a,b'.partition(','))
print('a,b'.rpartition(','))
print('a-b-c'.partition('-'))
print('a-b-c'.rpartition('-'))
print('abc'.partition(','))
print('abc'.rpartition(','))

# 解包使用
before, sep, after = 'key=value'.partition('=')
print(before, sep, after)

# 空分隔符是 ValueError
try:
    print('abc'.partition(''))
except ValueError as e:
    print('ValueError', e)

# --- expect ---
# ('a', ',', 'b')
# ('a', ',', 'b')
# ('a', '-', 'b-c')
# ('a-b', '-', 'c')
# ('abc', '', '')
# ('', '', 'abc')
# key = value
# ValueError empty separator
