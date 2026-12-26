# pyadamas: lang-gaps
# P4 block 4: cross-module dataclass -- synthesized methods in the export interface, full ctor/eq/repr.
# bootstrap: adds cross-module default arg for field(default_factory=...) (Optional[T]=None).
from lib import Item, make

i = Item("a")
print(i)
j = make("b")
print(j)
print(i == Item("a"))
print(i == j)
print(i.name, i.qty)
k = Item("k")
k.tags.append("t")
print(k.tags, Item("m").tags)

# --- expect ---
# Item(name='a', qty=1, tags=[])
# Item(name='b', qty=5, tags=[])
# True
# False
# a 1
# ['t'] []
