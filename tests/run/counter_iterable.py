# collections.Counter accepts str / tuple arguments.
#
# It only accepted list: `Counter('abc')` reported `expects a list, got 'str'`,
# while counting characters is very common in CPython (especially text processing).
#
# Fix: type checking allows Str (element type str) and Tuple (element type is the join of members);
# lowering converts str with `StrToList` into a character list before the runtime (`pa_coll_counter` only takes list).
import collections

print(sorted(collections.Counter('aab').items()))
print(sorted(collections.Counter([1, 2, 2]).items()))
print(collections.Counter('abc').most_common(1))

# tuple argument
print(sorted(collections.Counter((7, 7, 8)).items()))

# empty string / empty list
print(len(collections.Counter('')))
print(len(collections.Counter([])))

# --- expect ---
# [('a', 2), ('b', 1)]
# [(1, 1), (2, 2)]
# [('a', 1)]
# [(7, 2), (8, 1)]
# 0
# 0
