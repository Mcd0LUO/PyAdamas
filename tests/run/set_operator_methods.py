# set operator methods: desugar to existing set operators.
#
# Defect: s.union(t) / intersection / difference / symmetric_difference /
# issubset / issuperset / isdisjoint all errored with
# `set method '...' is not supported by the code generator yet`.
#
# while runtime pa_set_union/intersection/difference/symdiff **already existed**
# (used by `| & - ^` operators), typecheck allowed them too -- only method form was unwired.
#
# Fix: 4 set-returning methods call corresponding RtFn; 3 predicates use existing `SetEq`
# (no standalone len entry, each allocates only 1-2 temp sets, predicate calls not in hot loops):
#   a.issubset(b)   ⟺ (a | b) == b
#   a.issuperset(b) ⟺ (a | b) == a
#   a.isdisjoint(b) <=> (a & b) == (a - a)   <- (a - a) is the empty set

a = {1, 2, 3}
b = {3, 4}

print('union      ', sorted(a.union(b)))
print('intersect  ', sorted(a.intersection(b)))
print('difference ', sorted(a.difference(b)))
print('symdiff    ', sorted(a.symmetric_difference(b)))

# result element type correct (can still be used as set)
c = a.union(b)
c.add(9)
print('chained    ', sorted(c))

# predicates
print('issubset T ', {1, 2}.issubset(a))
print('issubset F ', {1, 9}.issubset(a))
print('issuperset ', a.issuperset({1, 2}))
print('disjoint T ', a.isdisjoint({9, 10}))
print('disjoint F ', a.isdisjoint(b))

# consistent with operator form
print('same as op ', sorted(a | b) == sorted(a.union(b)),
      sorted(a & b) == sorted(a.intersection(b)),
      sorted(a - b) == sorted(a.difference(b)))

# empty set boundaries
e = set()
print('empty      ', sorted(a.union(e)), sorted(a.intersection(e)), e.issubset(a), a.isdisjoint(e))

# --- expect ---
# union       [1, 2, 3, 4]
# intersect   [3]
# difference  [1, 2]
# symdiff     [1, 2, 4]
# chained     [1, 2, 3, 4, 9]
# issubset T  True
# issubset F  False
# issuperset  True
# disjoint T  True
# disjoint F  False
# same as op  True True True
# empty       [1, 2, 3] [] True True
