# pyadamas: vt-isolate
# Different active tuple plans and keyed sorts must not share a comparator.
def pairs(ch) -> None:
    total = 0
    for r in range(40):
        values: list[tuple[int, int]] = []
        for j in range(257):
            k = (j * 101 + r) % 257
            values.append((k // 10, k % 10))
        values.sort()
        for i in range(257):
            if values[i][0] * 10 + values[i][1] == i:
                total += 1
    ch.send(total)


def triples(ch) -> None:
    total = 0
    for r in range(40):
        values: list[tuple[float, int, int]] = []
        for j in range(257):
            k = (j * 53 + r) % 257
            values.append((float(k // 100 - 2), k // 10 % 10, k % 10))
        values.sort()
        for i in range(257):
            row = values[i]
            if (int(row[0]) + 2) * 100 + row[1] * 10 + row[2] == i:
                total += 1
    ch.send(total)


def keyed(ch) -> None:
    total = 0
    for r in range(40):
        values: list[int] = []
        for j in range(257):
            values.append((j * 37 + r) % 257)
        values.sort(key=lambda v: -v, reverse=True)
        for i in range(257):
            if values[i] == i:
                total += 1
    ch.send(total)


def main() -> None:
    ch = make_chan(int, 3)
    first = go pairs(ch)
    second = go triples(ch)
    third = go keyed(ch)
    join(first)
    join(second)
    join(third)
    print(ch.recv(), ch.recv(), ch.recv())


main()

# --- expect ---
# 10280 10280 10280
