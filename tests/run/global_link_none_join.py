class Link:
    def __init__(self, v: int) -> None:
        self.v = v
        self.next = None

head = None
i = 0
while i < 1000:
    n = Link(i)
    n.next = head
    head = n
    i += 1
print("link built")
head = None
print("link dropped")

# --- expect ---
# link built
# link dropped
