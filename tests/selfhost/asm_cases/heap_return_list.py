def build(n: int) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < n:
        out.append(i * 2)
        i += 1
    return out

print(len(build(4)))
print(build(3)[2])
