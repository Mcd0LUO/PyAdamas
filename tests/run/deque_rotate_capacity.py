# deque 的显式 maxlen=0（零容量）与 rotate 最短路径回归。
#
# P0：deque(iterable, 0) 必须得到空 deque（CPython 语义），不能再被当成无界；
# 省略 maxlen 的无界约定见 docs/reference/compatibility.md（.maxlen 返回 -1，CPython 是 None）。
# P2：rotate 不再每次分配并整体搬两遍，按最短方向搬元素；覆盖非满环、满环、
#     负方向、超过长度、以及堆值（字符串）的引用计数路径。
from collections import deque

# ── 省略 maxlen：沿用 -1 表示无界 ──
d = deque([1, 2, 3])
print("default", list(d), d.maxlen is None or d.maxlen == -1)

# ── 显式 maxlen=0：恒空，两端/批量写入全部丢弃，插入报 IndexError ──
z = deque([1, 2, 3], 0)
print("zero-init", len(z), z.maxlen, list(z))
z.append(4)
z.appendleft(5)
z.extend([6, 7])
z.extendleft([8, 9])
print("zero-after", len(z), list(z), z.maxlen)
try:
    z.insert(0, 10)
except IndexError:
    print("zero-insert IndexError")
print("zero-final", len(z), list(z))

# 运行时变量取 0 也必须是零容量，而不是缺省。
k = 0
zk = deque([1, 2, 3], maxlen=k)
zk.append(4)
print("zero-kw", len(zk), zk.maxlen, list(zk))

# 显式负数仍按 CPython 抛 ValueError（与省略 maxlen 的内部哨兵区分）。
try:
    deque([], -1)
except ValueError:
    print("neg ValueError")

# ── 非零 maxlen：满后从对端丢最旧 ──
m = deque([1, 2, 3], maxlen=3)
m.append(4)
print("cap-append", list(m), m.maxlen)
m.appendleft(5)
print("cap-appendleft", list(m))
m.extend([6, 7, 8, 9])
print("cap-extend", list(m))
m.extendleft([10, 11, 12, 13])
print("cap-extendleft", list(m))

# ── rotate：满环（8 项正好等于内部容量）、非满环、负方向、超长 n ──
for n in (1, 2, 3, 7, 8, 9, 17, -1, -2, -7, -9, -17):
    full = deque([0, 1, 2, 3, 4, 5, 6, 7])
    full.rotate(n)
    print("rot-full", n, list(full))
    part = deque([0, 1, 2, 3, 4])
    part.rotate(n)
    print("rot-part", n, list(part))

# 连续旋转：满环在 head 非零时继续走 O(1) 快路。
f = deque([0, 1, 2, 3, 4, 5, 6, 7])
f.rotate(3)
print("rot-full-twice", list(f))
f.rotate(-2)
print("rot-full-twice", list(f))

# 非满环 + 已回绕（popleft 后 head 非零），正负方向都走搬元素路径。
w = deque([1, 2, 3, 4, 5, 6])
w.popleft()
w.popleft()
w.rotate(2)
print("rot-wrapped", list(w))
w.appendleft(0)
w.append(7)
w.rotate(-3)
print("rot-wrapped-neg", list(w))

# 有界 deque 的 rotate 不改变 maxlen / 长度。
r = deque([1, 2, 3, 4, 5], maxlen=5)
r.rotate(2)
print("rot-cap", list(r), len(r), r.maxlen)
r.rotate(-4)
print("rot-cap-neg", list(r), len(r), r.maxlen)

# 空 / 单元素。
e = deque()
e.rotate(3)
s = deque([9])
s.rotate(-2)
print("rot-edge", len(e), list(e), list(s))

# ── 堆值：字符串元素旋转后顺序、copy 独立性 ──
h = deque([str(i) + "x" for i in range(10)])
h.rotate(3)
print("rot-heap", list(h))
h.rotate(-6)
print("rot-heap-neg", list(h))
cp = h.copy()
cp.append("extra")
print("copy", list(h), list(cp), cp.maxlen is None or cp.maxlen == -1)
# --- expect ---
# default [1, 2, 3] True
# zero-init 0 0 []
# zero-after 0 [] 0
# zero-insert IndexError
# zero-final 0 []
# zero-kw 0 0 []
# neg ValueError
# cap-append [2, 3, 4] 3
# cap-appendleft [5, 2, 3]
# cap-extend [7, 8, 9]
# cap-extendleft [13, 12, 11]
# rot-full 1 [7, 0, 1, 2, 3, 4, 5, 6]
# rot-part 1 [4, 0, 1, 2, 3]
# rot-full 2 [6, 7, 0, 1, 2, 3, 4, 5]
# rot-part 2 [3, 4, 0, 1, 2]
# rot-full 3 [5, 6, 7, 0, 1, 2, 3, 4]
# rot-part 3 [2, 3, 4, 0, 1]
# rot-full 7 [1, 2, 3, 4, 5, 6, 7, 0]
# rot-part 7 [3, 4, 0, 1, 2]
# rot-full 8 [0, 1, 2, 3, 4, 5, 6, 7]
# rot-part 8 [2, 3, 4, 0, 1]
# rot-full 9 [7, 0, 1, 2, 3, 4, 5, 6]
# rot-part 9 [1, 2, 3, 4, 0]
# rot-full 17 [7, 0, 1, 2, 3, 4, 5, 6]
# rot-part 17 [3, 4, 0, 1, 2]
# rot-full -1 [1, 2, 3, 4, 5, 6, 7, 0]
# rot-part -1 [1, 2, 3, 4, 0]
# rot-full -2 [2, 3, 4, 5, 6, 7, 0, 1]
# rot-part -2 [2, 3, 4, 0, 1]
# rot-full -7 [7, 0, 1, 2, 3, 4, 5, 6]
# rot-part -7 [2, 3, 4, 0, 1]
# rot-full -9 [1, 2, 3, 4, 5, 6, 7, 0]
# rot-part -9 [4, 0, 1, 2, 3]
# rot-full -17 [1, 2, 3, 4, 5, 6, 7, 0]
# rot-part -17 [2, 3, 4, 0, 1]
# rot-full-twice [5, 6, 7, 0, 1, 2, 3, 4]
# rot-full-twice [7, 0, 1, 2, 3, 4, 5, 6]
# rot-wrapped [5, 6, 3, 4]
# rot-wrapped-neg [3, 4, 7, 0, 5, 6]
# rot-cap [4, 5, 1, 2, 3] 5 5
# rot-cap-neg [3, 4, 5, 1, 2] 5 5
# rot-edge 0 [] [9]
# rot-heap ['7x', '8x', '9x', '0x', '1x', '2x', '3x', '4x', '5x', '6x']
# rot-heap-neg ['3x', '4x', '5x', '6x', '7x', '8x', '9x', '0x', '1x', '2x']
# copy ['3x', '4x', '5x', '6x', '7x', '8x', '9x', '0x', '1x', '2x'] ['3x', '4x', '5x', '6x', '7x', '8x', '9x', '0x', '1x', '2x', 'extra'] True
