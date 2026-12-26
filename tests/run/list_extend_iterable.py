# list.extend(iterable): generator expression / tuple / str / bytes / range / dict(keys) / set.
# CPython semantics: list.extend accepts any iterable.
# Typecheck already allowed it via iter_elem, but lowering only accepted list/tuple and build reported
# "list.extend() expects a list"; it now reuses list()'s materialization path and then extends.
def squares(n: int):
    for i in range(n):
        yield i * i


ints = [0]
ints.extend(i for i in range(3))     # generator expression
ints.extend((3, 4))                  # tuple
ints.extend(range(8, 10))            # range
ints.extend({7: 'x', 8: 'y'})        # dict -> keys
ints.extend({5, 6})                  # set
print(sorted(ints))

ys = []
ys.extend(squares(3))                # user generator function
ys.extend(x + 1 for x in range(2))   # followed by a generator expression
print(ys)

chars = []
chars.extend('ab')
print(chars)

nums = []
nums.extend(b'cd')                   # bytes -> byte values
print(nums)

# --- expect ---
# [0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 8, 9]
# [0, 1, 4, 1, 2]
# ['a', 'b']
# [99, 100]
