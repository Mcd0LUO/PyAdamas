import sys


class MyErr(Exception):
    pass


class Box:
    def __init__(self, v: int) -> None:
        self.v = v

    def get(self) -> int:
        return self.v

    def bump(self) -> int:
        self.v = self.v + 1
        return self.v


print(issubclass(ValueError, Exception), issubclass(ValueError, ValueError),
      issubclass(ValueError, TypeError), issubclass(KeyError, LookupError))
print(issubclass(MyErr, Exception), issubclass(MyErr, ValueError))
try:
    raise ValueError("bad")
except ValueError as e:
    info = sys.exc_info()
    print(info[0].__name__, str(info[1]), info[2] is not None)
print(sys.exc_info()[0] is None)
try:
    raise MyErr("custom")
except MyErr as e:
    print(type(e).__name__, str(e))
b: object = Box(4)
print(b.get(), b.bump(), b.get())
