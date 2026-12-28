def echo(x: float | None = None) -> float | None:
    return x


def flip(x: bool | None) -> bool | None:
    if x is None:
        return None
    return not x


def update(rows: list[list[float | None]]) -> None:
    rows[0][0] = 2.5
