# 富异常类（有自有字段/方法）：构造真实例抛/捕，字段与方法按类访问。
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