# sys.getrecursionlimit / setrecursionlimit: pyadamas has no runtime recursion
# limit; these functions just store/query a value (default 1000, same as CPython), output matches
# CPython 3.14 byte-for-byte.
import sys

print(sys.getrecursionlimit())
sys.setrecursionlimit(5000)
print(sys.getrecursionlimit())
sys.setrecursionlimit(1000)
print(sys.getrecursionlimit())

# --- expect ---
# 1000
# 5000
# 1000
