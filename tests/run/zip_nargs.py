# `zip()` 3+ argument form.
#
# Previously only 2 were supported: `zip() supports exactly two iterables for now`.
# Now 3+ args use runtime `pa_zipn_list` (input is a list of materialized column lists,
# result length is the minimum column length); each row's tuple picks heap/scalar/mixed by column element kind.
print(list(zip([1, 2, 3], 'abc', [10, 20, 30])))
print(list(zip([1], [2], [3])))
print(list(zip([], [1], [2])))
print(list(zip([1, 2], ['a', 'b'], [True, False])))
print(list(zip([1, 2, 3], 'ab')))

# 4 columns
print(list(zip([1], [2], [3], [4])))

# Unpacking use
for a, b, c in zip([1, 2], [3, 4], [5, 6]):
    print(a + b + c)

# --- expect ---
# [(1, 'a', 10), (2, 'b', 20), (3, 'c', 30)]
# [(1, 2, 3)]
# []
# [(1, 'a', True), (2, 'b', False)]
# [(1, 'a'), (2, 'b')]
# [(1, 2, 3, 4)]
# 9
# 12
