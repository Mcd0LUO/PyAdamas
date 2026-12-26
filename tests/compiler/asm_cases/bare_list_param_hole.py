# bare list annotation param/return holes filled from call-site evidence (stage0 fill_holes).
# single-type convergence -> list[int]; return hole typed by the body's return expression.
def total(xs: list) -> int:
    s = 0
    for x in xs:
        s = s + x
    return s

def ordered(xs: list) -> list:
    return sorted(xs)

def first_len(xs: list) -> int:
    return len(xs)

data: list[int] = [1, 2, 3, 4]
print(total(data))
zeros: list[int] = [0, 3, 1, 2]
print(ordered(zeros))
nums: list[int] = [1, 2]
words: list[str] = ["a", "b", "c"]
print(first_len(nums), first_len(words))
