# expect: unsupported: reversed() over iterator without __reversed__
# CPython raises TypeError for reversed() on an iterator with only __iter__/__next__
# (no __reversed__ or __len__/__getitem__); do not silently materialize a reversed list.
class It:
    def __init__(self) -> None:
        self.i = 0

    def __iter__(self):
        return self

    def __next__(self) -> int:
        if self.i >= 3:
            raise StopIteration()
        self.i = self.i + 1
        return self.i


print(list(reversed(It())))
