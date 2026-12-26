# pyadamas: lang-gaps
# dataclass field(default=...) / field(default_factory=...).
#
# CPython 3.14 parity: default factories produce an independent value per instance (no shared mutable defaults),
# field(default=X) is equivalent to a literal default. expect generated from actual CPython output.
from dataclasses import dataclass, field


def new_tags() -> list[str]:
    return ["base"]


@dataclass
class Node:
    name: str
    qty: int = field(default=2)
    tags: list[str] = field(default_factory=list)
    meta: dict[str, int] = field(default_factory=dict)
    seen: set[str] = field(default_factory=set)
    label: str = field(default_factory=str)
    blob: bytes = field(default_factory=bytes)


a = Node("a")
b = Node("b")
a.tags.append("x")
a.meta["k"] = 1
a.seen.add("s")
print(a)
print(b)
print(a == Node("a"), a == b, b == Node("b"))
print(a.tags, b.tags, len(b.meta), len(b.seen), repr(b.label), repr(b.blob))
c = Node("c", 7, ["y"], {"m": 2}, {"t"}, "L", b"B")
print(c)
d = Node("d", tags=new_tags())
print(d.tags)
e = Node("e", qty=5, meta={"z": 9})
print(e.qty, e.meta)


# --- expect ---
# Node(name='a', qty=2, tags=['x'], meta={'k': 1}, seen={'s'}, label='', blob=b'')
# Node(name='b', qty=2, tags=[], meta={}, seen=set(), label='', blob=b'')
# False False True
# ['x'] [] 0 0 '' b''
# Node(name='c', qty=7, tags=['y'], meta={'m': 2}, seen={'t'}, label='L', blob=b'B')
# ['base']
# 5 {'z': 9}
