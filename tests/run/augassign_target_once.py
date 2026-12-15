def key() -> int:
    print("key")
    return 0

def rhs() -> int:
    print("rhs")
    return 3

numbers = [4]
numbers[key()] += rhs()
print(numbers)


def take(rows: list[list[int]]) -> list[int]:
    print("base")
    return rows[0]

def update_base() -> None:
    rows = [[1]]
    take(rows)[0] += 4
    print(rows)

update_base()


class Box:
    def __init__(self, n: int):
        self.n = n

def getbox(box: Box) -> Box:
    print("receiver")
    return box

box = Box(4)
getbox(box).n += 5
print(box.n)


items = [2, 7]
i = 0

def flip() -> int:
    global i
    i = 1
    return 3

items[i] += flip()
print(items)


def dict_key() -> str:
    print("key")
    return "a"

d = {"a": 3}
d[dict_key()] *= 2
print(d["a"])


def replace_row(xs: list[list[int]]) -> int:
    xs[0] = [8]
    return 2

nested = [[1]]
old = nested[0]
nested[0][0] += replace_row(nested)
print(nested, old)


def idx() -> int:
    print("idx")
    return 0

def fail() -> int:
    print("failed")
    raise ValueError("stop")

unchanged = [7]
try:
    unchanged[idx()] += fail()
except ValueError:
    print(unchanged)


def tick(n: int) -> int:
    print(n)
    return n

sliced = [1, 2, 3, 4]
sliced[tick(1):tick(3)] *= 2
print(sliced)


def replace_list(matrix: list[list[int]]) -> list[int]:
    matrix[0] = [99]
    return [3]

matrix = [[1, 2]]
saved = matrix[0]
matrix[0] += replace_list(matrix)
print(matrix, saved, matrix[0] is saved)


def replace_text(strings: list[str]) -> str:
    strings[0] = "new"
    return "!"

strings = ["before" + str(42)]
strings[0] += replace_text(strings)
print(strings)


chunks = [b"abc"]
chunks[0] += b"!"
print(chunks[0])


def outer() -> str:
    message = "x"
    def add() -> None:
        nonlocal message
        message += "y"
    add()
    return message

print(outer())

# --- expect ---
# key
# rhs
# [7]
# base
# [[5]]
# receiver
# 9
# [5, 7]
# key
# 6
# [[8]] [3]
# idx
# failed
# [7]
# 1
# 3
# [1, 2, 3, 2, 3, 4]
# [[1, 2, 3]] [1, 2, 3] True
# ['before42!']
# b'abc!'
# xy
