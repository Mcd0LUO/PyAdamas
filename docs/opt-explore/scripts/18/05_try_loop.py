def parse_sum(xs: list[str]) -> int:
    total: int = 0
    for x in xs:
        try:
            total += int(x)
        except ValueError:
            pass
    return total


def main() -> None:
    print(parse_sum(["1", "2", "bad", "3"]))
