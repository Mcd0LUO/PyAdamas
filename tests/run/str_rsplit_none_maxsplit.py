# rsplit(None, maxsplit) : split on whitespace from the right; remaining part keeps leading whitespace.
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
