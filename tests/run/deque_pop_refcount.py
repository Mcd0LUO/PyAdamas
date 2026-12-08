# deque pop/popleft 的转移引用（0.952 修泄漏）：未标注 deque 也必须正确释放。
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
