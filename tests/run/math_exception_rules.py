import math


def powmath(x: float, y: float) -> None:
    try:
        print(math.pow(x, y))
    except ValueError:
        print("caught")

powmath(-2.0, 0.5)


def expo(x: float) -> None:
    try:
        print(math.exp(x))
    except OverflowError:
        print("caught")

expo(1000.0)


def fmod(x: float, y: float) -> None:
    try:
        print(math.fmod(x, y))
    except ValueError:
        print("caught")

fmod(float("inf"), 3.0)


def sin(x: float) -> None:
    try:
        print(math.sin(x))
    except ValueError:
        print("caught")

sin(float("inf"))


def ldexp(x: float, y: int) -> None:
    try:
        print(math.ldexp(x, y))
    except OverflowError:
        print("caught")

ldexp(1.0, 4294967296)


def isclose(x: float, y: float) -> None:
    try:
        print(math.isclose(x, y, rel_tol=-1.0))
    except ValueError:
        print("caught")

isclose(1.0, 1.0)


def fpowover(x: float, y: float) -> None:
    try:
        print(x ** y)
    except OverflowError:
        print("caught")

fpowover(1e200, 2.0)


def fmodinf(x: float, y: float) -> None:
    try:
        print(math.remainder(x, y))
    except ValueError:
        print("caught")

fmodinf(float("inf"), 3.0)


for n in [0.0, 1.0, -1.0]:
    try:
        print(math.pow(n,-1.0))
    except ValueError:
        print("domain")

# --- expect ---
# caught
# caught
# caught
# caught
# caught
# caught
# caught
# caught
# domain
# 1.0
# -1.0
