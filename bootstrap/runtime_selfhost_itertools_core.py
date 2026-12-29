import itertools


def main() -> None:
    print(list(itertools.product([1, 2], [3, 4])))
    print(list(itertools.product([1, 2], repeat=3)))
    print(list(itertools.permutations([1, 2, 3, 4], 2)))
    print(list(itertools.permutations([1, 2, 3])))
    print(list(itertools.combinations([1, 2, 3, 4], 2)))
    print(list(itertools.combinations_with_replacement([1, 2, 3], 2)))
    print(list(itertools.combinations([1, 2], 5)))
    print(list(itertools.accumulate([1, 2, 3, 4, 5])))
    print(list(itertools.accumulate([1.5, 2.25, -0.5, 4.0])))


main()
