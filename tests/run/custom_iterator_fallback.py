class Counter:
    def __init__(self):
        self.i = 0
    def __iter__(self):
        return self
    def __next__(self) -> int:
        if self.i == 2:
            raise StopIteration
        self.i += 1
        return self.i

def fallback() -> int:
    print("default")
    return 8

c = Counter()
print(next(c,fallback()))


c = Counter()
print(next(c,9),next(c,9),next(c,9),next(c,8))


class Words:
    def __init__(self):
        self.i = 0
    def __iter__(self):
        return self
    def __next__(self) -> str:
        if self.i == 2:
            raise StopIteration
        self.i += 1
        return str(self.i)

words = Words()
print(next(words,"end"),next(words,"end"),next(words,"end"),next(words,"done"))

# --- expect ---
# default
# 1
# 1 2 9 8
# 1 2 end done
