# rich exception class (own fields/methods): construct real instance, raise/catch, field/method access.
class Rich(Exception):
    code: int

    def __init__(self, code: int) -> None:
        self.code = code

    def text(self) -> str:
        return "rich:" + str(self.code)


def make(n: int) -> int:
    if n == 0:
        raise Rich(7)
    return n


def run() -> int:
    c = 0
    try:
        make(0)
    except Rich as e:
        print(e.text(), e.code)
        c += e.code
    try:
        make(1)
    except Exception:
        c += 1000
    return c


print(run(), make(5))