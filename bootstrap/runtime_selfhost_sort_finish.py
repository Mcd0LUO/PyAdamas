def main() -> None:
    empty: list[int] = []
    single: list[int] = [7]
    nums: list[int] = [5, 1, 4, 2, 3, -9, 0, 5]
    print(sorted(empty))
    print(sorted(single))
    print(sorted(nums))
    print(nums)
    words: list[str] = ["pear", "apple", "fig", "banana"]
    print(sorted(words, key=len))
    print(sorted(words, key=len, reverse=True))
    print(words)
    print(sorted(single, key=lambda x: -x))
    print(sorted(empty, key=lambda x: -x))


main()
