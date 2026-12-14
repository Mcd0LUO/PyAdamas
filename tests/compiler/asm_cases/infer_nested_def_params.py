def outer() -> None:
    def shout(s) -> str:
        return s.upper()

    def head(xs) -> int:
        return xs[0] + len(xs)

    word: str = "abc"
    nums: list[int] = [10, 20]
    print(shout(word))
    print(head(nums))

outer()

