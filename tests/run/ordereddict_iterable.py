# OrderedDict(iterable): PyAdamas dict preserves order, so OrderedDict is dict.
from collections import OrderedDict
print(OrderedDict())
print(OrderedDict([("a", 1), ("b", 2)]))
d = {"x": 9}
print(OrderedDict(d))
print(OrderedDict([]))
o = OrderedDict([("k", 1)])
print(o["k"], len(o))

# --- expect ---
# {}
# {'a': 1, 'b': 2}
# {'x': 9}
# {}
# 1 1
