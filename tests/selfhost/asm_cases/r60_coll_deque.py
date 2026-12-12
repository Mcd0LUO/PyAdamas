# R60 T-COV B04：collections.deque 方法面（stage0 import_stdlib_coll.cpp 构造 +
# method_native.cpp 的 TyKind::Deque 分支）。canonical 判据：IR+asm 逐字节。
from collections import deque

d = deque()
d.append(1)
d.append(2)
d.appendleft(0)
print(len(d))
print(d[0], d[1], d[2])
print(d.pop())
print(d.popleft())
print(len(d))

e = deque()
e.append("a")
e.append("b")
e.appendleft("z")
print(len(e), e[0], e[1], e[2])
e.rotate(1)
print(e[0], e[1], e[2])
e.reverse()
print(e[0], e[1], e[2])
e.extend(["q"])
e.extendleft(["w"])
print(len(e))
e.insert(0, "first")
print(len(e), e[0])
e.remove("first")
print(len(e))
print(e.count("z"), e.index("a"))
c = e.copy()
c.clear()
print(len(c), len(e))
print(list(e))

# --- expect ---
# 3 5 4
# 3 0 2
# 3 0 2
# 3 1
# 2 s
# 5 z a b
# 5 3
# 3 a b z
# 7
# 8 first
# 7
# 1 0
# 0 7
# ['z', 'a', 'b', 'w', 'q', 's', 'a']
