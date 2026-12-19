# rsplit(None, maxsplit)（0.953）：按空白从右往左分割，剩余段保留前导空白。
print("  a  b  ".rsplit(None, 1))
print("  a  b  ".rsplit(None, 0))
print("a b c".rsplit(None))
print("one two three".rsplit(None, 2))
print("   ".rsplit(None, 1))

# --- expect ---
# ['  a', 'b']
# ['  a  b']
# ['a', 'b', 'c']
# ['one', 'two', 'three']
# []
