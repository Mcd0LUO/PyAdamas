class Counter:
    def __init__(self):
        self.i = 0
    def __iter__(self):
        return self
    def __next__(self) -> int:
        if self.i == 2:
            raise ValueError("bad")
        self.i += 1
        return self.i

c = Counter()
print(next(c,7), next(c,7))
try:
    print(next(c,7))
except ValueError:
    print("value")

# --- expect ---
# 1 2
# value
