class Words:
    def __init__(self) -> None:
        self.ws = []
    def add(self, w: str) -> None:
        self.ws.append(w)
    def count(self) -> int:
        return len(self.ws)

w: Words = Words()
w.add('a')
w.add('bb')
print(w.count())
print(w.ws[1])
