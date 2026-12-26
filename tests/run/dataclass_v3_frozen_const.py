# pyadamas: lang-gaps
# dataclass v3: frozen=True accepted (immutability is not statically enforced, see
# the documented boundaries), constant-expression defaults, bare container/Any fields.
# Output matches CPython 3.14 byte for byte.
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Event:
    pid: int
    seq: int = 1 << 62
    tags: list = field(default_factory=list)


@dataclass
class Report:
    events: list
    extra: int = 2 + 3 * 4
    offset: int = -7


e = Event(7)
print(e.pid, e.seq)
print(e.tags)
e.tags.append("x")
print(e.tags)
print(Event(7) == Event(7))
print(Event(7) == Event(8))
r = Report([])
print(r)
print(r.extra, r.offset)
print(e)

# --- expect ---
# 7 4611686018427387904
# []
# ['x']
# True
# False
# Report(events=[], extra=14, offset=-7)
# 14 -7
# Event(pid=7, seq=4611686018427387904, tags=['x'])
