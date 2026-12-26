# In readonly index-maintenance mode, untracked leaves (kind0 small tuples) must be recognized by the unknown probe.
# Regression point: module has no container globals -> compiler decides "can skip index maintenance" -> leaves not indexed ->
# pa_unknown_is_heap is always false -> tuple equality takes the wrong branch (silent wrong value).
print([(1, 2)] == [(1, 2)])
print(list(enumerate([(1, 2), (3,)]))[0][1] == (1, 2))
print(list(enumerate([(1, 2), (3,)]))[1][1] == (9, 9))
print(list(enumerate([(1, 2)]))[0][1] == (1, 3))

# --- expect ---
# True
# True
# False
# False
