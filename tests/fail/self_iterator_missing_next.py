# expect: unsupported: list(BadIterator)
# When __iter__ returns self without __next__, list/tuple classic-iterator collection
# must not treat it as a generator or builtin container.
class BadIterator:
    def __iter__(self):
        return self


print(list(BadIterator()))
