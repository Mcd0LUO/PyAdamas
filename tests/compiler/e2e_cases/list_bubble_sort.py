# bubble sort: list index read/write + nested while + swap
def bubble(xs: list[int]) -> int:
    n: int = len(xs)
    i: int = 0
    while i < n:
        j: int = 0
        while j < n - 1 - i:
            if xs[j] > xs[j + 1]:
                t: int = xs[j]
                xs[j] = xs[j + 1]
                xs[j + 1] = t
            j += 1
        i += 1
    return n

def show(xs: list[int]) -> None:
    for x in xs:
        print(x)

xs: list[int] = [5, 2, 9, 1, 7, 3]
print(bubble(xs))
show(xs)

empty: list[int] = []
print(bubble(empty))
print(len(empty))
