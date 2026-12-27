# bytes methods and search boundaries (new P0 at -O2: isascii/rindex family,
# historical design notes §5）。
#
# History: pa -O2 folded b"\xff".isascii() to True (silent wrong value) and mishandled rindex boundary
# arguments. Covers isascii high bytes, rindex start/end subranges, ValueError for missing substrings,
# and find's -1 semantics. Output matches CPython 3.14 byte-for-byte.

print(b"ab".isascii())
print(b"\xff".isascii())
print(b"abcabc".rindex(b"b"))
print(b"abc".rindex(b"b", 0, 2))
try:
    b"abc".rindex(b"z")
except ValueError as e:
    print("ValueError:", e)
print(b"abc".find(b"c"), b"abc".find(b"z"))

# --- expect ---
# True
# False
# 4
# 1
# ValueError: subsection not found
# 2 -1
