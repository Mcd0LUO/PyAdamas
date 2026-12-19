def alter(xs: list[str]) -> str:
    xs[0] = "other"
    return "!"

def checks(n: int) -> None:
    keys = ["before" + str(n)]
    print(keys[0] + alter(keys))
    keys = ["before" + str(n)]
    d = {"before42": "yes"}
    print(d.get(keys[0], alter(keys)))
    keys = ["before" + str(n)]
    print(d.setdefault(keys[0], alter(keys)), len(d))
    keys = ["before" + str(n)]
    print(d.pop(keys[0], alter(keys)), len(d))


checks(42)


xs = [1, 2, 3]
xs[1:2] = xs
print(xs)
xs.extend(xs)
print(xs)
xs[::-1] = xs
print(xs)


def run() -> None:
    xs: list[object] = [1.5, "first", 2.25]
    xs.extend(xs)
    xs[0] = xs[2]
    xs[1:3] = xs[:2]
    print(xs)

run()


def dynpop() -> None:
    d: dict[int, object] = {1: "abc"}
    print(d.pop(1, 1.25))
    print(d.pop(1, 2.5))

dynpop()


import weakref
class A:
    def __init__(self, x: int):
        self.x = x

def weak_alias() -> None:
    xs = [A(1)]
    ref = weakref.ref(xs[0])
    xs[0] = xs[0]
    print(ref() is xs[0])
    xs.clear()
    print(ref() is None)

weak_alias()

# --- expect ---
# before42!
# yes
# yes 1
# yes 0
# [1, 1, 2, 3, 3]
# [1, 1, 2, 3, 3, 1, 1, 2, 3, 3]
# [3, 3, 2, 1, 1, 3, 3, 2, 1, 1]
# [2.25, 2.25, 'first', 1.5, 'first', 2.25]
# abc
# 2.5
# True
# True
