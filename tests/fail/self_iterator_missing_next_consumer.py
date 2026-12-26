# expect: unsupported: iterable type NoNextSum
# A class with __iter__ but no __next__ is not a classic iterator; consumers such as
# sum/set/sorted must keep failing closed at compile time.
class NoNextSum:
    def __init__(self) -> None:
        self.items = [1, 2]

    def __iter__(self):
        return self


print(sum(NoNextSum()))
