# split(None, maxsplit)（0.953）：None 表示按空白分割，此前报 expects a string argument。
print("one two three".split(None, 1))
print("  a  b  ".split(None, 0))
print("  a  b  ".split(None, 1))
print("a b".split(None))
print("   ".split(None, 1))
print("".split(None, 2))

# --- expect ---
# ['one', 'two three']
# ['a  b  ']
# ['a', 'b  ']
# ['a', 'b']
# []
# []
