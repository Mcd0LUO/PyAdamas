# `dict(other_dict)` copy construction.
#
# Previously reported `dict() cannot iterate over 'dict[...]'` -- yet `dict(d)` is the standard
# dict copy idiom in CPython. The result is a **shallow copy** (matching CPython).
d = {'a': 1}
e = dict(d)
e['b'] = 2
print(sorted(d.items()), sorted(e.items()))

print(dict({}))

# Mutating the copy does not affect the original dict
src = {'k': 'v'}
dst = dict(src)
dst['k'] = 'changed'
print(src['k'], dst['k'])

# --- expect ---
# [('a', 1)] [('a', 1), ('b', 2)]
# {}
# v changed
