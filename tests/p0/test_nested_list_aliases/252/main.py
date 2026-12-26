
def mutate(rows: list[list[object]]) -> None:
    rows[0].append(2.5)
    rows[0][0] = 3.5
row: list[int] = [1]
mutate([row])
