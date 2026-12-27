# User-class iterables passed into builtin constructors (docs/reference/compatibility.md gap).
#
# `for x in obj` was supported long ago (via __iter__), but list/tuple/set/sorted/sum/min/max
# constructors only accepted builtin containers. Now they all materialize via `user_iter_to_list` first, then take the original path.
class Box:
    def __init__(self, n: int) -> None:
        self.n = n

    def __iter__(self):
        for i in range(self.n):
            yield i * i


b = Box(4)
print(list(b))
print(tuple(b))
print(sorted(b))
print(sorted(b, reverse=True))
print(sum(b))
print(min(b), max(b))
print(set(b) == {0, 1, 4, 9})

# Empty iterator
e = Box(0)
print(list(e), tuple(e), sorted(e), sum(e))

# String elements + key
class Words:
    def __iter__(self):
        yield 'bb'
        yield 'a'


print(sorted(Words(), key=len))

# --- expect ---
# [0, 1, 4, 9]
# (0, 1, 4, 9)
# [0, 1, 4, 9]
# [9, 4, 1, 0]
# 14
# 0 9
# True
# [] () [] 0
# ['a', 'bb']
