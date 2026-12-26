# Comprehensions iterate user-defined iterable classes.
#
# Uses the same helper as builtin constructors (list/sorted/sum/...): when __iter__ returns a generator,
# it is first materialized into a list and iterated as a normal list. Previously it reported
# "cannot iterate over 'Box' in a comprehension".
class Box:
    def __init__(self, n: int) -> None:
        self.n = n

    def __iter__(self):
        for i in range(self.n):
            yield i * i


b = Box(4)
print([x for x in b])
print([x * 2 for x in b if x > 1])
print({x for x in b})
print(sorted([x + 1 for x in b]))
print([y for x in [1, 2] for y in b])
print([x for x in Box(0)])

# --- expect ---
# [0, 1, 4, 9]
# [8, 18]
# {0, 1, 4, 9}
# [1, 2, 5, 10]
# [0, 1, 4, 9, 0, 1, 4, 9]
# []
