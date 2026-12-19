class Q:
    def __init__(self) -> None:
        self.qs = []
    def push(self, v: int) -> None:
        self.qs.append(v)
    def first(self) -> int:
        return self.qs[0]
    def at(self, i: int) -> int:
        return self.qs[i]

q: Q = Q()
q.push(3)
q.push(4)
print(q.first())
print(q.at(1))
print(len(q.qs))
