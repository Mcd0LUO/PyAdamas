# str.expandtabs（0.952）：列号按码点推进；tabsize<=0 时删除制表符。
print(repr("a\tb".expandtabs()))
print(repr("a\tb".expandtabs(4)))
print(repr("ab\tc".expandtabs(4)))
print(repr("\t".expandtabs(0)))
print(repr("a\tb\tc".expandtabs(2)))
print(repr("中文\tx".expandtabs(4)))

# --- expect ---
# 'a       b'
# 'a   b'
# 'ab  c'
# ''
# 'a b c'
# '中文  x'
