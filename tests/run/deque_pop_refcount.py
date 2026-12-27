# Transferred references for deque pop/popleft (transfer semantics): unannotated deques must also release correctly.
from collections import deque

q = deque()
for i in range(100000):
    q.append("x" * 50)
    if len(q) > 100:
        q.popleft()
print(len(q))

d = deque()
d.append(1)
d.append("s")
print(d.pop(), d.popleft())
print(len(d))

# --- expect ---
# 100
# s 1
# 0
