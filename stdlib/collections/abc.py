"""collections.abc subset for pyadamas: empty ABCs shipped with the compiler.

The classes exist so imports and annotations resolve; there are no runtime
protocol checks, so `isinstance([1], Iterable)` returns False and must not be
treated as meaningful. In annotations, names such as Iterable, Sequence and
Mapping are special-cased by the resolver into permissive types.
"""


class Container:
    pass


class Hashable:
    pass


class Sized:
    pass


class Iterable:
    pass


class Iterator:
    pass


class Reversible:
    pass


class Generator:
    pass


class Collection:
    pass


class Sequence:
    pass


class MutableSequence:
    pass


class ByteString:
    pass


class Set:
    pass


class MutableSet:
    pass


class Mapping:
    pass


class MutableMapping:
    pass


class MappingView:
    pass


class KeysView:
    pass


class ItemsView:
    pass


class ValuesView:
    pass


class Awaitable:
    pass


class Coroutine:
    pass


class AsyncIterable:
    pass


class AsyncIterator:
    pass


class AsyncGenerator:
    pass


class Callable:
    pass


class Buffer:
    pass
