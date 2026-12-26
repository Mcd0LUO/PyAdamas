# build a list with append, then iterate
squares: list[int] = []
for i in range(1, 6):
    squares.append(i * i)
print(len(squares))
total: int = 0
for x in squares:
    total += x
print(total)
print(squares[0], squares[4])

def build(n: int) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < n:
        out.append(i * 3)
        i += 1
    return out

ys: list[int] = build(5)
print(len(ys))
print(ys[0], ys[2], ys[4])
