# Definition module for tests/strict cross-module rejection cases (not in the strict
# loop: it scans only top-level tests/strict/*.py, not subdirectories).


def make_str() -> str:
    return "x" + "y"


def make_int() -> int:
    return 7


Q: int = make_int()


class Base:
    s: str = make_str()


def f(x: int = Q) -> int:
    return x
