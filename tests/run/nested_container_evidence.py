def width(rows: list[list]) -> int:
    return rows[0][0].bit_length()
print(width([[17]]))

def head(xs: list):
    return xs[0]
print(head([False]) is False, head([True]) is True, head([2.5]), head([0]))

def nested(xs: list[list]):
    return xs[0][0]
print(nested([[True]]) is True, nested([[0]]), nested([[2.5]]))

def first(d: dict[str, list]):
    return d["v"][0]
print(first({"v": [True]}), first({"v": [2.5]}), first({"v": [0]}))
print(head(xs=[False]) is False)

# --- expect ---
# 5
# True True 2.5 0
# True 0 2.5
# True 2.5 0
# True
