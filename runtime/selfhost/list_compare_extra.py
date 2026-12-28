# Pure read-only word-array kernels for integer list equality and membership.
def rt_eq_words(a: ptr[int], b: ptr[int], n: int) -> int:
    if n < 0:
        return 0
    i = 0
    while i < n:
        if a[i] != b[i]:
            return 0
        i += 1
    return 1


def rt_contains_words(data: ptr[int], n: int, value: int) -> int:
    i = 0
    while i < n:
        if data[i] == value:
            return 1
        i += 1
    return 0
