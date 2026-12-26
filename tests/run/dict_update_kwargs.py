# `dict.update(**kwargs)`.
#
# Previously reported `dict.update() does not take keyword arguments` (only took one positional arg).
# Now supports 0/1 positional arg + arbitrary keywords, both can be mixed (CPython semantics).
d = {'a': 1}
d.update(b=2, c=3)
print(sorted(d.items()))

# Positional arg + keyword mix
d.update({'e': 5}, f=6)
print(sorted(d.items()))

# Positional arg only (existing behavior)
d.update({'g': 7})
print(sorted(d.items()))

# Empty call
d.update()
print(sorted(d.items()))

# Heap values (covers refcount paths)
s = {}
s.update(k='v1', j='v2')
print(sorted(s.items()))
s.update(k='v3')
print(sorted(s.items()))

# --- expect ---
# [('a', 1), ('b', 2), ('c', 3)]
# [('a', 1), ('b', 2), ('c', 3), ('e', 5), ('f', 6)]
# [('a', 1), ('b', 2), ('c', 3), ('e', 5), ('f', 6), ('g', 7)]
# [('a', 1), ('b', 2), ('c', 3), ('e', 5), ('f', 6), ('g', 7)]
# [('j', 'v2'), ('k', 'v1')]
# [('j', 'v2'), ('k', 'v3')]
