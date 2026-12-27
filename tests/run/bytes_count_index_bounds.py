# bytes constructor negative length, optional range arguments for count/index and boundary semantics.
# Output is byte-comparable with CPython 3.13; exceptions only print type and message.

print(bytes(0))
print(bytes(3))

print(b"abcabc".count(b"a"))
print(b"abcabc".count(b"a", 1, 5))
print(b"abcabc".count(b"a", -5, -1))
print(b"abcabc".count(b"a", 0, 99))
print(b"abcabc".count(b"a", 5, 1))
print(b"abc".count(b""))
print(b"abc".count(b"", 1, 2))
print(b"abc".count(b"", 0, 0))
print(b"abc".count(b"", 2, 1))

print(b"abcabc".index(b"bc"))
print(b"abcabc".index(b"bc", 1, 5))
print(b"abcabc".index(b"bc", -5, -1))
print(b"abcabc".index(b"bc", 0, 99))
print(b"abc".index(b"", 0, 0))

try:
    b"abc".index(b"", 2, 1)
except ValueError as exc:
    print("index_empty_reversed", type(exc).__name__, str(exc))

try:
    bytes(-1)
except ValueError as exc:
    print("bytes_negative", type(exc).__name__, str(exc))

try:
    b"abcabc".index(b"bc", 2, 5)
except ValueError as exc:
    print("index_partial_miss", type(exc).__name__, str(exc))

try:
    b"abc".index(b"z")
except ValueError as exc:
    print("index_missing", type(exc).__name__, str(exc))

# --- expect ---
# b''
# b'\x00\x00\x00'
# 2
# 1
# 1
# 2
# 0
# 4
# 2
# 1
# 0
# 1
# 1
# 1
# 1
# 0
# index_empty_reversed ValueError subsection not found
# bytes_negative ValueError negative count
# index_partial_miss ValueError subsection not found
# index_missing ValueError subsection not found
