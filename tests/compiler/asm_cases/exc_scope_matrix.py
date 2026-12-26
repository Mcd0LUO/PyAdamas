# module-level except body new local / multi-type except / raise in loop and with.
class Ctx:
    def __init__(self, swallow: int) -> None:
        self.swallow = swallow

    def __enter__(self):
        return self

    def __exit__(self, t, m, tb):
        return self.swallow == 1


def loop_raise(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        try:
            if i == 1:
                raise ValueError("loop")
            total += i
        except ValueError:
            total += 10
        i += 1
    return total


def with_raise(n: int) -> int:
    with Ctx(0):
        if n == 0:
            raise ValueError("with")
    return 1


def with_suppress(n: int) -> int:
    with Ctx(1):
        raise ValueError("suppressed")
    return 2


try:
    with_raise(0)
except ValueError as e:
    print("with caught", str(e))

try:
    raise TypeError("multi")
except (ValueError, TypeError) as e:
    msg = "caught:" + str(e)
    cnt = len(msg)
print(msg, cnt)

print(loop_raise(4), with_raise(1), with_suppress(0))
