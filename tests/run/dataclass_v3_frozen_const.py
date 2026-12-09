# pyadamas: lang-gaps
# R14 dataclass v3：frozen=True 接受（不可变语义不做静态强制，见
# docs/lang-gaps-landing.md 块4 边界）、常量表达式默认值、裸容器/Any 字段。
# 输出与 CPython 3.14 逐字节一致。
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
