def conv(x: object) -> None:
    try:
        print(int(x))
    except OverflowError:
        print("overflow")
    except ValueError:
        print("nan")

conv(2.75)
conv(float("inf"))
conv(float("nan"))


def f(x: object) -> None:
    print(min(x, 3.5, 2.5), max(x, 2.5, 7.5))

f(5.0)
f(1.0)


def mark() -> int:
    print("mark")
    return 2

def order(a: object,b: object) -> None:
    try:
        print(min(a,b,mark()))
    except TypeError:
        print("caught")

order("a",3)


def strings(a: object,b: object) -> None:
    print(min(a,b), max(a,b))

strings("two","one")

# --- expect ---
# 2
# overflow
# nan
# 2.5 7.5
# 1.0 7.5
# mark
# caught
# one two
