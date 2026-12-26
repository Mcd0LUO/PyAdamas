# deque iteration / list() materialization / bounded maxlen behavior.
from collections import deque

d = deque([1, 2, 3])
total = 0
for x in d:
    total += x
print(total)
acc = []
for x in d:
    acc.append(x * 2)
print(len(acc), acc[0], acc[2])
m = deque(maxlen=2)
m.append(1)
m.append(2)
m.append(3)
print(len(m))
m.appendleft(0)
print(len(m))
e = deque()
e.append("a")
e.append("b")
print(list(e))

# --- expect ---
# 6
# 3 2 6
# 2
# 2
# ['a', 'b']
