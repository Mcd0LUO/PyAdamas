# Incremental marking correctness: deep destructor cascade (30000-deep chain dropped at once) + churn forcing major.
class Link:
    def __init__(self, v: int) -> None:
        self.v = v
        self.next = None

head = None
i: int = 0
while i < 30000:
    n = Link(i)
    n.next = head
    head = n
    i += 1
s: int = 0
cur = head
while cur is not None:
    s += cur.v
    cur = cur.next
print(s)
head = None
j: int = 0
while j < 60000:
    junk = Link(j)
    j += 1
print(j)
# --- expect ---
# 449985000
# 60000
