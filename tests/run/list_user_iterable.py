# `list(obj)` supports user-class iterables (docs/reference/compatibility.md gap).
#
# `for x in obj` was already supported (via __iter__), but list()/sorted() only accepted builtin
# containers. This reuses the same iterator construction: call __iter__ to get a generator, collect elements into a new list.
class Box:
    def __init__(self, n: int) -> None:
        self.n = n

    def __iter__(self):
        for i in range(self.n):
            yield i * i


b = Box(4)
print(list(b))
print(list(Box(1)))
print(list(Box(0)))
print(len(list(b)))

# --- expect ---
# [0, 1, 4, 9]
# [0]
# []
# 4
