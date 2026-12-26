# expect: unsupported: itertools.chain
# The native chain runtime reads elements via the list header; non-list args such as
# generators must fail closed at compile time, not treat a generator frame as a list.
import itertools


def source():
    yield 1


print(list(itertools.chain(source(), [2])))
