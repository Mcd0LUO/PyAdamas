# `enumerate(xs, start)`.
#
# Previously accepted only one argument (`enumerate() supports exactly one argument (no start=)`).
# Implementation: added `RtFn::EnumerateListStart` + runtime `pa_enumerate_list_start`.
print(list(enumerate(['a', 'b'])))
print(list(enumerate(['a', 'b'], 1)))
print(list(enumerate([], 5)))
print(list(enumerate('xy', 10)))
print(list(enumerate(range(3), -1)))

# Unpacking usage
for i, v in enumerate(['p', 'q'], 100):
    print(i, v)

# --- expect ---
# [(0, 'a'), (1, 'b')]
# [(1, 'a'), (2, 'b')]
# []
# [(10, 'x'), (11, 'y')]
# [(-1, 0), (0, 1), (1, 2)]
# 100 p
# 101 q
