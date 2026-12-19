def change(first: list[str]) -> int:
    first[0] = "changed"
    return 5

def positional(a: str, n: int) -> None:
    print(a, n)

first = ["before" + str(42)]
positional(*first, change(first))


def change_keyword(second: list[str]) -> int:
    second[0] = "changed"
    return 5

def keyword_only(a: str, *, n: int) -> None:
    print(a, n)

second = ["before" + str(42)]
keyword_only(*second, n=change_keyword(second))


def one(a: int) -> None:
    print(a)

for xs in [[3], [], [1, 2]]:
    try:
        one(*xs)
    except TypeError:
        print("arity")


def kw(**values: int) -> None:
    values["a"] = 9
    print(values["a"])

d = {"a": 1}
kw(**d)
print(d["a"])


def f(a: int, b: int = 3) -> None:
    print(a, b)

args = [1]
f(*args)
args.append(4)
f(*args)


def consume(s: str) -> None:
    words.clear()
    print(s)

words = ["abc" + str(42)]
consume(*words)


class Calc:
    def run(self, a: int, b: int = 9) -> None:
        print(a + b)

data = [1]
c = Calc()
c.run(*data)
data.append(5)
c.run(*data)

# --- expect ---
# before42 5
# changed 5
# 3
# arity
# arity
# 9
# 1
# 1 3
# 1 4
# abc42
# 10
# 6
