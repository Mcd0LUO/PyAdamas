# bare yield (produces None) + generator return (normal termination after suspend).


def twice() -> Generator[None, None, None]:
    yield
    yield


def first(n: int):
    yield
    if n > 0:
        return


def main() -> int:
    hits: int = 0
    for v in twice():
        hits = hits + 1
    for w in first(1):
        hits = hits + 1
    for z in first(0):
        hits = hits + 1
    print(hits)
    return 0


print(main())
