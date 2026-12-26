
def mutate(rows: list[list[object]]) -> None:
    rows[0].append(2.5)
    rows[0][0] = 3.5
rows: list[list[int]] = [[1]]
mutate(rows)
