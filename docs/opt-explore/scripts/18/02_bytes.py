def sum_bytes(data: bytes) -> int:
    total: int = 0
    for c in data:
        total += c
    return total


def main() -> None:
    print(sum_bytes(b"abcdefghijklmnopqrstuvwxyz"))
