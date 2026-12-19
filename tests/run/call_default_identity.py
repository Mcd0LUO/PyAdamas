base = 3
def use_base(a: int = base) -> None:
    print(a)

base = 9
use_base()


def make() -> list[int]:
    print("once")
    return [3]

def collect(a: list[int] = make()) -> None:
    a.append(1)
    print(a)

collect()
collect()


def add(xs: list[int] = []) -> list[int]:
    xs.append(1)
    return xs

a = add()
b = add()
print(a is b, a)


class A:
    def add(self, xs: list[int] = []) -> None:
        xs.append(1)
        print(xs)

instance = A()
instance.add()
A().add()


def by_keyword(*, xs: list[int] = []) -> None:
    xs.append(2)
    print(xs)

by_keyword()
by_keyword()

# --- expect ---
# 3
# once
# [3, 1]
# [3, 1, 1]
# True [1, 1]
# [1]
# [1, 1]
# [2]
# [2, 2]
