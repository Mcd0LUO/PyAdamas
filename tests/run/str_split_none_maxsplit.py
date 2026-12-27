# split(None, maxsplit) : None means split on whitespace; previously reported expects a string argument.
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
