def inc_buffer(n: int) -> int:
    b = buffer_i32(n)
    i: int = 0
    while i < n:
        b[i] = b[i] + 1
        i += 1
    return b[n - 1]


def main() -> None:
    print(inc_buffer(16))
