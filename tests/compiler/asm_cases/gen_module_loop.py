# module-level for-gen (loop target is a module global, function-table index semantics).


def gen(n: int) -> Generator[int, None, None]:
    yield n
    yield n * 2


for x in gen(3):
    print(x)
