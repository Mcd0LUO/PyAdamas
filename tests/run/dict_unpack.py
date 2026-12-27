# `{**a, **b}` dict unpacking.
#
# It used to report `'**' dict unpacking is not supported by the code generator yet`.
#
# Three fixes:
# 1. type checking: an unpack item takes the **unpacked dict's** key/value types (it used to treat the dict type itself
#    as the value type, yielding dict[unknown, dict[str,int]], so downstream .items() inferred unknown and
#    sorted() took the dynamic path reading a list as a dict -> segfault; ASan pointed at pa_dict_keys);
# 2. lowering: items without explicit keys merge with DictUpdate (same entry as `d1 | d2`, right overrides left);
# 3. lowering: the result type borrows from the unpack sources too.
a = {'x': 1, 'y': 2}
b = {'y': 3, 'z': 4}

print(sorted({**a, **b}.items()))
print(sorted({**b, **a}.items()))
print(sorted({**a}.items()))
print({**{}})

# Mixed with explicit keys, order follows the source
c = {'k': 9}
print(sorted({**a, 'w': 0, **c}.items()))

# Unpacking does not modify the original dict
print(sorted(a.items()), sorted(b.items()))

d = {**a}
print(d['x'])

# --- expect ---
# [('x', 1), ('y', 3), ('z', 4)]
# [('x', 1), ('y', 2), ('z', 4)]
# [('x', 1), ('y', 2)]
# {}
# [('k', 9), ('w', 0), ('x', 1), ('y', 2)]
# [('x', 1), ('y', 2)] [('y', 3), ('z', 4)]
# 1
