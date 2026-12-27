# 330_type_tags_pprint —— P2：stdlib/pprint.py（pformat/pprint/PrettyPrinter）
# pyadamas: type-tags
#
# pprint is a separate module: tags must cross module call boundaries (P2's pa_ptag_in/len side channel).
# When it fits on one line, use the repr form (byte-identical with CPython); otherwise CPython's
# line-break indentation/key-value alignment contract.
# Documented boundary: dict keys are sorted with sort_dicts=True (CPython default), and this case's literal
# key order happens to equal the sorted result; container elements have no per-element tag, so nested bool/None/tuple/set/
# bytes are out of scope (sort_dicts/indent/compact in stdlib_pprint_sortdicts.py).
import pprint

pprint.pprint({"a": [1, 2, 3], "b": {"c": 4}})
pprint.pprint((1, 2, 3))
pprint.pprint({1, 2, 3})
pprint.pprint(b"xy")
pprint.pprint(True)
pprint.pprint(None)
pprint.pprint(2.5)
pprint.pprint("s")
pprint.pprint(list(range(30)))
pprint.pprint({"k0": 0, "k1": 1, "k2": 2, "k3": 3, "k4": 4,
               "k5": 5, "k6": 6, "k7": 7, "k8": 8, "k9": 9})
pprint.pprint(["aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
               "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"])
print(pprint.pformat({"a": [1, 2]}))
pp = pprint.PrettyPrinter()
pp.pprint([1, 2, 3])
# --- expect ---
# {'a': [1, 2, 3], 'b': {'c': 4}}
# (1, 2, 3)
# {1, 2, 3}
# b'xy'
# True
# None
# 2.5
# 's'
# [0,
#  1,
#  2,
#  3,
#  4,
#  5,
#  6,
#  7,
#  8,
#  9,
#  10,
#  11,
#  12,
#  13,
#  14,
#  15,
#  16,
#  17,
#  18,
#  19,
#  20,
#  21,
#  22,
#  23,
#  24,
#  25,
#  26,
#  27,
#  28,
#  29]
# {'k0': 0,
#  'k1': 1,
#  'k2': 2,
#  'k3': 3,
#  'k4': 4,
#  'k5': 5,
#  'k6': 6,
#  'k7': 7,
#  'k8': 8,
#  'k9': 9}
# ['aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
#  'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb']
# {'a': [1, 2]}
# [1, 2, 3]
