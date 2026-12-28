def nest(value: int, depth: int) -> list:
    result: list[object] = [value]
    for i in range(depth):
        parent: list[object] = [result]
        result = parent
    return result

a = nest(1, 128)
b = nest(1, 128)
c = nest(2, 128)
items: list[object] = [b]
print(a == b, a == c, a in items, c in items)
print([a, a] == [b, b], [a, a] == [b, c])

# --- expect ---
# True False True False
# True False
