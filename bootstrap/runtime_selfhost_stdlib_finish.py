import collections
import itertools


def main() -> None:
    a: list[int] = [1, 2]
    b: list[int] = [3, 4, 5]
    print(list(itertools.chain(a, b)))
    print(list(itertools.repeat(7, 3)))
    print(list(itertools.zip_longest(a, b)))
    print(list(itertools.zip_longest(a, b, fillvalue=-1)))
    xs: list[int] = [2, 1, 2, 3, 2, 1]
    c = collections.Counter(xs)
    print(c.most_common(2))


main()
