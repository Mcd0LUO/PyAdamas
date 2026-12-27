# `str.partition()` / `str.rpartition()` semantics.
#
# Same family as swapcase: type checking passed long ago (it is in `call_method_table`), lowering kept reporting
# `str method 'partition' is not supported by the code generator yet`。
#
# Returns a 3-tuple; when the separator is missing partition gives `(s, '', '')`, rpartition gives
# `('', '', s)` (CPython contract).
print('a,b'.partition(','))
print('a,b'.rpartition(','))
print('a-b-c'.partition('-'))
print('a-b-c'.rpartition('-'))
print('abc'.partition(','))
print('abc'.rpartition(','))

# Unpacking use
before, sep, after = 'key=value'.partition('=')
print(before, sep, after)

# Empty separator is a ValueError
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
