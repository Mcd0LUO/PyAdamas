# pyadamas: lang-gaps
# P4 块4：跨模块 dataclass——合成方法进导出接口，导入方构造/eq/repr 全链路。
# R11 bootstrap：追加 field(default_factory=...) 的跨模块默认参（Optional[T]=None）。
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
