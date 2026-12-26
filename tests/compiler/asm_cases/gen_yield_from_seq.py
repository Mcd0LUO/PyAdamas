# yield from sequence form (range/bytes/list/tuple normalization + index loop)
def g():
    yield from range(3)
    yield from b"ab"
    yield from [7, 8]
    yield from (9,)

print(list(g()))
