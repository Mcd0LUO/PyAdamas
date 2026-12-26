# copy.copy / deepcopy specialize the return type from the argument's static type.
#
# Bug: `copy.copy` returned `Any`, so
#     b = copy.copy([1, 2, 3])
#     b.append(4)
# -> `TypeError: dynamic method call: receiver is not an instance`.
#
# Root cause is runtime dynamic method dispatch: `pa_dyn_resolve_site` (runtime/rt_dyn.c) only recognizes
# `PYADAMAS_RC_INSTANCE` (user class instances); built-in containers had no lane, and that lane
# is **not sound today**: tuple/list, set/dict, bytes/str share the same RC kind at runtime,
# so ambiguity would silently turn tuple append into a mutation (violating "no silent wrong values").
# See next-round-plan section 2.7 for details.
#
# But copy is dispatch-by-type: list -> `xs[:]` (element type unchanged),
# dict -> `d.copy()`, set -> `set(s)`, others return the value. When the argument static type is known, runtime
# necessarily takes that branch, so return type = argument type is correct. Only value-semantics containers/scalars are specialized;
# Class/Struct/Unknown still return Any (copy on class instances is `return x`, unlike CPython,
# so keeping Any is more honest).

import copy

# list: mutating the copy does not affect the original
a = [1, 2, 3]
b = copy.copy(a)
b.append(4)
print('list:', b, a)

# dict
d = {'a': 1}
e = copy.copy(d)
e['b'] = 2
print('dict:', e, d)

# set
s = {1, 2}
t = copy.copy(s)
t.add(3)
print('set:', sorted(t), sorted(s))

# Immutable value semantics
print('str:', copy.copy('ab').upper())
print('int:', copy.copy(5) + 1)

# deepcopy recursive copy
n = [[1], [2]]
m = copy.deepcopy(n)
m[0].append(9)
print('deep:', m, n)

# Any argument keeps the old path (returns Any, no crash)
def via_any(x):
    return copy.copy(x)

print('any:', via_any([1]) == [1])

# --- expect ---
# list: [1, 2, 3, 4] [1, 2, 3]
# dict: {'a': 1, 'b': 2} {'a': 1}
# set: [1, 2, 3] [1, 2]
# str: AB
# int: 6
# deep: [[1, 9], [2]] [[1], [2]]
# any: True
