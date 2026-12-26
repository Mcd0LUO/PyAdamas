"""RC/GC benchmark: short-lived object cycles, reclaimable only by the cycle collector."""
class Node:
    def __init__(self, v: int) -> None:
        self.v = v
        self.next = None

i = 0
while i < 20000:
    a = Node(i)
    b = Node(i + 1)
    a.next = b
    b.next = a
    i += 1
print(i)
