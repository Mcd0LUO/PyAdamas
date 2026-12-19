class Words:
    def __init__(self, w: str) -> None:
        self.ws = [w]

    def add(self, w: str) -> None:
        self.ws.append(w)

    def count(self) -> int:
        return len(self.ws)

w: Words = Words('a')
w.add('bb')
w.add('ccc')
print(w.count())
print(w.ws[0])
print(w.ws[2])
