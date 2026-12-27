# Explicit maxlen=0 (zero capacity) on deque and the rotate shortest-path regression.
#
# P0: deque(iterable, 0) must yield an empty deque (CPython semantics) and no longer be treated as unbounded;
# the unbounded convention for omitted maxlen is in docs/reference/compatibility.md (.maxlen returns -1, CPython uses None).
# P2: rotate no longer allocates and copies everything twice; it moves elements in the shorter direction; covers non-full ring, full ring,
#     negative direction, more than the length, and the refcount path for heap values (strings).
from collections import deque

# -- omitted maxlen: still -1 for unbounded --
d = deque([1, 2, 3])
print("default", list(d), d.maxlen is None or d.maxlen == -1)

# -- explicit maxlen=0: always empty, both-end/batch writes all dropped, insert raises IndexError --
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

# A runtime variable holding 0 must also mean zero capacity, not the default.
k = 0
zk = deque([1, 2, 3], maxlen=k)
zk.append(4)
print("zero-kw", len(zk), zk.maxlen, list(zk))

# Explicit negative values still raise ValueError per CPython (distinguished from the omitted-maxlen sentinel).
try:
    deque([], -1)
except ValueError:
    print("neg ValueError")

# -- non-zero maxlen: once full, drop the oldest from the other end --
m = deque([1, 2, 3], maxlen=3)
m.append(4)
print("cap-append", list(m), m.maxlen)
m.appendleft(5)
print("cap-appendleft", list(m))
m.extend([6, 7, 8, 9])
print("cap-extend", list(m))
m.extendleft([10, 11, 12, 13])
print("cap-extendleft", list(m))

# -- rotate: full ring (8 items exactly the internal capacity), non-full ring, negative direction, over-long n --
for n in (1, 2, 3, 7, 8, 9, 17, -1, -2, -7, -9, -17):
    full = deque([0, 1, 2, 3, 4, 5, 6, 7])
    full.rotate(n)
    print("rot-full", n, list(full))
    part = deque([0, 1, 2, 3, 4])
    part.rotate(n)
    print("rot-part", n, list(part))

# Repeated rotation: full ring with non-zero head keeps taking the O(1) fast path.
f = deque([0, 1, 2, 3, 4, 5, 6, 7])
f.rotate(3)
print("rot-full-twice", list(f))
f.rotate(-2)
print("rot-full-twice", list(f))

# Non-full ring + already wrapped (non-zero head after popleft): both directions move elements.
w = deque([1, 2, 3, 4, 5, 6])
w.popleft()
w.popleft()
w.rotate(2)
print("rot-wrapped", list(w))
w.appendleft(0)
w.append(7)
w.rotate(-3)
print("rot-wrapped-neg", list(w))

# Rotating a bounded deque does not change maxlen / length.
r = deque([1, 2, 3, 4, 5], maxlen=5)
r.rotate(2)
print("rot-cap", list(r), len(r), r.maxlen)
r.rotate(-4)
print("rot-cap-neg", list(r), len(r), r.maxlen)

# Empty / single element.
e = deque()
e.rotate(3)
s = deque([9])
s.rotate(-2)
print("rot-edge", len(e), list(e), list(s))

# -- Heap values: order of rotated string elements, copy independence --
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
